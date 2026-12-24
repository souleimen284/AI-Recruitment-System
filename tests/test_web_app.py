"""Endpoints used by the React web app: the app itself, sample data and the candidate breakdown."""

import itertools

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
        "title": f"{sample['title']} {next(_titles)}", "description": sample["description"],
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


_titles = itertools.count(1)


def _interviewed_candidate(client, recommendation: str) -> int:
    """A screened candidate whose interview is finished with the given AI suggestion."""
    from src.api.db import Candidate, InterviewSession, SessionLocal

    sample = load_sample_jobs()[0]
    job = client.post("/jobs", json={"title": f"Decision test {next(_titles)}", "description": sample["description"], "pass_threshold": 60}).json()
    filename = sample["expected"]["strong"][0]
    client.post(f"/jobs/{job['job_id']}/samples/{filename}")
    candidate_id = client.get(f"/jobs/{job['job_id']}/candidates").json()[0]["candidate_id"]
    with SessionLocal() as db:
        candidate = db.get(Candidate, candidate_id)
        candidate.interview_score, candidate.recommendation = 72.0, recommendation
        db.add(InterviewSession(id=f"s-{candidate_id}", candidate_id=candidate_id, state_json="{}", is_complete=True,
                                final_report_json='{"recommendation": "%s", "interview_score": 72}' % recommendation))
        db.commit()
    return candidate_id


def test_recruiter_confirms_or_overrides_the_ai(client):
    cid = _interviewed_candidate(client, "hold")
    candidates = lambda: {c["candidate_id"]: c for c in client.get(f"/jobs/{_job(cid)}/candidates").json()}
    assert candidates()[cid]["awaiting_decision"] and candidates()[cid]["human_decision"] is None

    # Confirming the AI's suggestion needs no reason.
    confirmed = client.post(f"/candidates/{cid}/decision", json={"decision": "hold"}).json()
    assert confirmed["human_decision"] == "hold" and not confirmed["ai_overridden"] and not confirmed["awaiting_decision"]
    assert confirmed["decided_at"]

    # Changing it needs a reason, and both the AI's suggestion and the human decision are kept.
    refused = client.post(f"/candidates/{cid}/decision", json={"decision": "advance", "reason": " "})
    assert refused.status_code == 422 and "reason" in refused.json()["detail"]
    overridden = client.post(f"/candidates/{cid}/decision", json={"decision": "advance", "reason": "Strong project the AI missed"}).json()
    assert overridden["human_decision"] == "advance" and overridden["recommendation"] == "hold" and overridden["ai_overridden"]
    assert overridden["human_reason"] == "Strong project the AI missed"

    # Undo: the candidate waits for a decision again.
    reopened = client.delete(f"/candidates/{cid}/decision").json()
    assert reopened["human_decision"] is None and reopened["awaiting_decision"]
    assert client.post("/candidates/999999/decision", json={"decision": "hold"}).status_code == 404
    assert client.post(f"/candidates/{cid}/decision", json={"decision": "maybe"}).status_code == 422


def test_no_decision_before_the_interview_ends(client):
    sample = load_sample_jobs()[0]
    job = client.post("/jobs", json={"title": f"Early {next(_titles)}", "description": sample["description"], "pass_threshold": 60}).json()
    client.post(f"/jobs/{job['job_id']}/samples/{sample['expected']['strong'][0]}")
    candidate = client.get(f"/jobs/{job['job_id']}/candidates").json()[0]
    assert not candidate["awaiting_decision"]
    response = client.post(f"/candidates/{candidate['candidate_id']}/decision", json={"decision": "advance", "reason": "Looks great"})
    assert response.status_code == 409


def _job(candidate_id: int) -> int:
    from src.api.db import Candidate, SessionLocal

    with SessionLocal() as db:
        return db.get(Candidate, candidate_id).job_id


def test_decisions_page_lists_every_job(client):
    waiting = _interviewed_candidate(client, "advance")
    decided = _interviewed_candidate(client, "reject")
    client.post(f"/candidates/{decided}/decision", json={"decision": "hold", "reason": "Good answers, weak CV"})
    rows = {r["candidate_id"]: r for r in client.get("/decisions").json()}
    assert rows[waiting]["decision"] is None and rows[waiting]["ai_suggestion"] == "advance"
    assert rows[decided]["decision"] == "hold" and rows[decided]["ai_overridden"] and rows[decided]["reason"] == "Good answers, weak CV"
    assert rows[decided]["job_title"].startswith("Decision test") and rows[decided]["job_id"] != rows[waiting]["job_id"]
    order = [r["candidate_id"] for r in client.get("/decisions").json()]
    assert order.index(waiting) < order.index(decided)  # candidates still waiting come first


def test_all_candidates_across_jobs(client):
    first = _interviewed_candidate(client, "advance")
    second = _interviewed_candidate(client, "hold")
    everyone = {c["candidate_id"]: c for c in client.get("/candidates").json()}
    assert {first, second} <= set(everyone)
    assert everyone[first]["job_id"] != everyone[second]["job_id"] and everyone[first]["job_title"].startswith("Decision test")
    one = client.get(f"/candidates/{first}").json()
    assert one["candidate_id"] == first and one["recommendation"] == "advance"
    assert client.get("/candidates/999999").status_code == 404



def test_job_names_are_unique(client):
    first = client.post("/jobs", json={"title": "Unique Role Tester", "description": "x", "pass_threshold": 60})
    assert first.status_code == 200
    for clash in ("Unique Role Tester", "  unique   role tester ", "UNIQUE ROLE TÉSTER"):
        again = client.post("/jobs", json={"title": clash, "description": "y", "pass_threshold": 60})
        assert again.status_code == 409 and "already exists" in again.json()["detail"]
    assert client.post("/jobs", json={"title": "Unique Role Tester (Sfax)", "description": "z", "pass_threshold": 60}).status_code == 200
    assert client.post("/jobs", json={"title": "   ", "description": "z", "pass_threshold": 60}).status_code == 422


def test_same_person_cannot_apply_twice_to_one_job(client, monkeypatch, tmp_path):
    """A second CV file from the same person (same e-mail, or same name) is refused for that job."""
    people = {
        "a.pdf": {"full_name": "Sami Ferchichi", "email": "Sami@Example.com"},
        "b.pdf": {"full_name": "S. Ferchichi", "email": "sami@example.com "},  # new CV version, same e-mail
        "c.pdf": {"full_name": "Sâmi  FERCHICHI", "email": None},  # same name, no e-mail
        "d.pdf": {"full_name": "Ines Mabrouk", "email": "ines@example.com"},
    }
    monkeypatch.setattr(main, "parse_cv_file", lambda path, client: {**people[path.name.split("_", 1)[1]], "skills": ["Python"]})
    job = client.post("/jobs", json={"title": f"Apply once {next(_titles)}", "description": "Python", "pass_threshold": 60}).json()

    def upload(name: str, text: str):
        return client.post(f"/jobs/{job['job_id']}/candidates/upload", files={"files": (name, text.encode(), "application/pdf")}).json()[0]

    assert not upload("a.pdf", "first version")["duplicate"]
    by_email = upload("b.pdf", "second version")
    assert by_email["duplicate"] and "same e-mail" in by_email["duplicate_reason"]
    by_name = upload("c.pdf", "third version")
    assert by_name["duplicate"] and "already applied" in by_name["duplicate_reason"]
    same_file = upload("a.pdf", "first version")
    assert same_file["duplicate"] and "exact file" in same_file["duplicate_reason"]
    assert not upload("d.pdf", "someone else")["duplicate"]
    assert len(client.get(f"/jobs/{job['job_id']}/candidates").json()) == 2

    # Applying to another job is still allowed.
    other = client.post("/jobs", json={"title": f"Apply once {next(_titles)}", "description": "Python", "pass_threshold": 60}).json()
    again = client.post(f"/jobs/{other['job_id']}/candidates/upload", files={"files": ("a.pdf", b"first version", "application/pdf")}).json()[0]
    assert not again["duplicate"]


def test_rate_limit_messages_say_which_limit_and_how_long():
    from src.llm import rate_limit_message

    daily = Exception("Rate limit reached for model `openai/gpt-oss-120b` in organization `org_1` service tier "
                      "`on_demand` on requests per day (RPD): Limit 100, Used 100, Requested 1. Please try again in 14m24.5s.")
    text = rate_limit_message(daily)
    assert "daily request limit (100) for openai/gpt-oss-120b" in text and "14 min" in text and "GROQ_MODEL" in text
    assert "org_1" not in text
    minute = Exception("Rate limit reached for model `m` on tokens per minute (TPM): Limit 8000. Please try again in 6.2s.")
    assert "per-minute token limit" in rate_limit_message(minute) and "6 s" in rate_limit_message(minute)


def test_original_cv_file_can_be_viewed_and_downloaded(client):
    import hashlib
    import json as _json

    from src.api.db import Candidate, Job, SessionLocal
    from src.config import UPLOAD_DIR

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    pdf = b"%PDF-1.4 fake cv for the viewer test"
    other = b"%PDF-1.4 another person, same file name"
    (UPLOAD_DIR / "aaaa_cv.pdf").write_bytes(other)
    (UPLOAD_DIR / "bbbb_cv.pdf").write_bytes(pdf)
    with SessionLocal() as db:
        job = Job(title=f"CV viewer job {next(_titles)}", description="x", requirements_json="{}")
        db.add(job)
        db.flush()
        c = Candidate(job_id=job.id, name="Viewer Test", filename="cv.pdf", file_hash=hashlib.sha256(pdf).hexdigest(),
                      parsed_cv_json=_json.dumps({"raw_text": "Viewer Test, Python developer"}))
        gone = Candidate(job_id=job.id, name="Gone", filename="missing.docx", file_hash="0" * 64, parsed_cv_json="{}")
        db.add_all([c, gone])
        db.commit()
        cid, gone_id = c.id, gone.id

    info = client.get(f"/candidates/{cid}/cv/info").json()
    assert info == {"filename": "cv.pdf", "file_available": True, "kind": "pdf", "text": "Viewer Test, Python developer"}
    shown = client.get(f"/candidates/{cid}/cv")
    assert shown.status_code == 200 and shown.content == pdf  # the right file, not the other cv.pdf
    assert shown.headers["content-type"] == "application/pdf" and shown.headers["content-disposition"].startswith("inline")
    assert client.get(f"/candidates/{cid}/cv?download=true").headers["content-disposition"].startswith("attachment")
    assert client.get(f"/candidates/{gone_id}/cv/info").json()["file_available"] is False
    assert client.get(f"/candidates/{gone_id}/cv").status_code == 404
