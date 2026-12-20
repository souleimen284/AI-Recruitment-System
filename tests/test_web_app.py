"""Endpoints used by the React web app: the app itself, sample data and the candidate breakdown."""

import pytest
from fastapi.testclient import TestClient

import src.api.main as main
from src.api.db import Base, engine
from src.samples import list_sample_cvs, load_sample_jobs

Base.metadata.create_all(bind=engine)


@pytest.fixture()
def client(monkeypatch):
    # Scoring needs the embedding model and an LLM; the web endpoints only need a score back.
    monkeypatch.setattr(
        main,
        "score_candidate",
        lambda cv, job, client, threshold: {
            "similarity_score": 70.0, "llm_score": 80.0, "weighted_score": 76.0,
            "passed": 76.0 >= threshold, "justification": ["Strong Python and FastAPI experience."],
        },
    )
    with TestClient(main.app) as test_client:
        yield test_client


def test_recruiter_app_is_served(client):
    page = client.get("/")
    assert page.status_code == 200 and 'id="root"' in page.text
    asset = next(part.split('"')[0] for part in page.text.split('src="/assets/')[1:])
    assert client.get(f"/assets/{asset}").status_code == 200


def test_samples_listed(client):
    data = client.get("/samples").json()
    assert len(data["jobs"]) == len(load_sample_jobs()) > 0
    assert {cv["file"] for cv in data["cvs"]} == {path.name for path in list_sample_cvs()}


def test_sample_cv_upload_scores_invites_and_dedupes(client):
    sample = load_sample_jobs()[0]
    job = client.post("/jobs", json={
        "title": sample["title"], "description": sample["description"],
        "requirements": {"required_skills": sample["required_skills"]}, "pass_threshold": 60,
    }).json()
    filename = sample["expected"]["strong"][0]
    first = client.post(f"/jobs/{job['job_id']}/samples/{filename}")
    assert first.status_code == 200 and first.json()["passed_filter"] and not first.json()["duplicate"]
    assert client.post(f"/jobs/{job['job_id']}/samples/{filename}").json()["duplicate"]
    assert client.post(f"/jobs/{job['job_id']}/samples/not-a-sample.pdf").status_code == 404

    candidates = client.get(f"/jobs/{job['job_id']}/candidates").json()
    assert len(candidates) == 1 and candidates[0]["invitation_status"] == "sent"
    profile = candidates[0]["profile"]
    assert set(profile) >= {"email", "skills", "experience"}

    breakdown = client.get(f"/candidates/{candidates[0]['candidate_id']}/breakdown").json()
    assert len(breakdown["dimensions"]) == 5
    assert all(0 <= value <= 10 for value in breakdown["dimensions"].values())
    assert client.get("/candidates/999999/breakdown").status_code == 404
