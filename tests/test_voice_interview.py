"""Invitations, simulated mailbox and the WebSocket voice interview (fake LLM + fake Whisper)."""

import json

import pytest

from fastapi.testclient import TestClient  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

from src import speech  # noqa: E402
from src.api import voice  # noqa: E402
from src.api.db import Base, Candidate, Invitation, Job, SessionLocal, engine  # noqa: E402
from src.api.main import app  # noqa: E402
from tests.test_interview_agent import FakeLLM  # noqa: E402

Base.metadata.create_all(bind=engine)
AUDIO = b"\x1a\x45\xdf\xa3" + b"\x00" * 2000  # looks like a WebM file


@pytest.fixture()
def client(monkeypatch):
    llm = FakeLLM()
    monkeypatch.setattr(voice, "groq_client", llm)
    import src.api.common as common
    monkeypatch.setattr(common, "groq_client", llm)
    with TestClient(app) as test_client:
        yield test_client


def make_candidate(score: float, passed: bool, email: str | None = "cand@example.com") -> int:
    with SessionLocal() as db:
        job = Job(title="Python Developer", description="FastAPI and SQL", requirements_json="{}")
        db.add(job)
        db.flush()
        cv = {"full_name": "Test Candidate", "email": email, "skills": ["Python"], "raw_text": "Python developer with FastAPI."}
        candidate = Candidate(
            job_id=job.id, name="Test Candidate", filename="cv.pdf", parsed_cv_json=json.dumps(cv),
            weighted_score=score, passed_filter=passed,
        )
        db.add(candidate)
        db.commit()
        return candidate.id


def invite(candidate_id: int) -> Invitation:
    with SessionLocal() as db:
        candidate = db.get(Candidate, candidate_id)
        invitation = voice.ensure_invitation(db, candidate)
        db.commit()
        if invitation is None:
            return None
        db.refresh(invitation)
        db.expunge(invitation)
        return invitation


def test_only_passing_candidates_get_one_invitation():
    passed = make_candidate(75, True)
    failed = make_candidate(30, False)
    first = invite(passed)
    second = invite(passed)
    assert first.token == second.token  # idempotent
    assert invite(failed) is None
    assert first.email_to == "cand@example.com"
    assert "http://localhost:8080/interview/" + first.token in first.body


def test_missing_email_gets_placeholder():
    cid = make_candidate(80, True, email=None)
    assert invite(cid).email_to == f"candidate-{cid}@example.com"


def test_lowering_threshold_sends_new_invitations(client):
    cid = make_candidate(55, False)
    with SessionLocal() as db:
        job_id = db.get(Candidate, cid).job_id
    assert client.get("/mailbox", params={"job_id": job_id}).json() == []
    result = client.patch(f"/jobs/{job_id}/threshold", json={"pass_threshold": 50}).json()
    assert result["passed"] == 1
    mails = client.get("/mailbox", params={"job_id": job_id}).json()
    assert len(mails) == 1 and mails[0]["status"] == "sent" and mails[0]["link"].startswith("http://localhost:8080/interview/")


def test_candidate_page_and_invitation_info(client):
    inv = invite(make_candidate(70, True))
    page = client.get(f"/interview/{inv.token}")
    assert page.status_code == 200 and "/ws/interview/" in page.text
    assert client.get(f"/invitations/{inv.token}").json()["job_title"] == "Python Developer"
    assert client.get("/invitations/not-a-token").status_code == 404
    assert client.get("/interview/graph").json()["nodes"]  # the graph endpoint is not shadowed


def test_voice_interview_end_to_end(client, monkeypatch):
    heard = []
    monkeypatch.setattr(speech, "transcribe_audio", lambda audio, prompt=None: heard.append(prompt) or "GOOD answer with a concrete example")
    cid = make_candidate(72, True)
    inv = invite(cid)
    with client.websocket_connect(f"/ws/interview/{inv.token}") as ws:
        assert ws.receive_json()["type"] == "welcome"
        assert ws.receive_json() == {"type": "status", "stage": "preparing"}
        question = ws.receive_json()
        assert question["type"] == "question" and question["text"] == "Planned question 1?" and question["language"] == "en-US"
        for _ in range(6):
            ws.send_bytes(AUDIO)
            assert ws.receive_json() == {"type": "status", "stage": "transcribing"}
            assert ws.receive_json()["text"] == "GOOD answer with a concrete example"
            assert ws.receive_json() == {"type": "status", "stage": "thinking"}
            message = ws.receive_json()
        assert message["type"] == "complete"
    assert heard[0] == "Planned question 1?"  # the question is given to Whisper as context
    mails = client.get("/mailbox").json()
    mail = next(m for m in mails if m["candidate_id"] == cid)
    assert mail["status"] == "completed" and mail["recommendation"] == "advance" and mail["interview_score"] == 85
    detail = next(c for c in client.get(f"/jobs/{mail['job_id']}/candidates").json() if c["candidate_id"] == cid)
    assert detail["interview_via_invitation"] and detail["interview_complete"] and detail["invitation_status"] == "completed"


def test_reconnect_resumes_and_completed_link_is_closed(client):
    inv = invite(make_candidate(72, True))
    with client.websocket_connect(f"/ws/interview/{inv.token}") as ws:
        [ws.receive_json() for _ in range(3)]
        ws.send_text(json.dumps({"type": "text", "text": "GOOD first answer"}))
        ws.receive_json()  # thinking
        assert ws.receive_json()["text"] == "Planned question 2?"
    with client.websocket_connect(f"/ws/interview/{inv.token}") as ws:
        assert ws.receive_json()["type"] == "welcome"
        resumed = ws.receive_json()
        assert resumed["text"] == "Planned question 2?"  # no new session, no repeated question
        for _ in range(5):
            ws.send_text(json.dumps({"type": "text", "text": "GOOD"}))
            ws.receive_json()
            last = ws.receive_json()
        assert last["type"] == "complete"
    with client.websocket_connect(f"/ws/interview/{inv.token}") as ws:
        assert ws.receive_json()["type"] == "complete"


def test_second_window_is_refused(client):
    inv = invite(make_candidate(72, True))
    with client.websocket_connect(f"/ws/interview/{inv.token}") as first:
        [first.receive_json() for _ in range(3)]
        with client.websocket_connect(f"/ws/interview/{inv.token}") as second:
            assert "another window" in second.receive_json()["message"]


def test_bad_token_and_failed_transcription(client, monkeypatch):
    with client.websocket_connect("/ws/interview/nope") as ws:
        assert ws.receive_json()["type"] == "error"
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()

    def broken(audio, prompt=None):
        raise speech.TranscriptionError("Rate limit or quota reached (HTTP 429).")

    monkeypatch.setattr(speech, "transcribe_audio", broken)
    inv = invite(make_candidate(72, True))
    with client.websocket_connect(f"/ws/interview/{inv.token}") as ws:
        [ws.receive_json() for _ in range(3)]
        ws.send_bytes(AUDIO)
        ws.receive_json()  # transcribing
        error = ws.receive_json()
        assert error["type"] == "error" and "429" in error["message"]
        ws.send_text(json.dumps({"type": "text", "text": "GOOD"}))  # the interview is still usable
        ws.receive_json()
        assert ws.receive_json()["text"] == "Planned question 2?"


@pytest.mark.parametrize("head,name", [
    (b"\x1a\x45\xdf\xa3", "answer.webm"), (b"OggS", "answer.ogg"), (b"RIFF\x00\x00\x00\x00WAVE", "answer.wav"),
    (b"\x00\x00\x00\x20ftypM4A ", "answer.m4a"), (b"ID3", "answer.mp3"),
])
def test_audio_format_detection(head, name):
    assert speech.guess_audio_filename(head + b"\x00" * 20) == name


def test_transcription_without_key(monkeypatch):
    class NoKey:
        primary = None
    monkeypatch.setattr(speech, "groq_client", NoKey())
    with pytest.raises(speech.TranscriptionError):
        speech.transcribe_audio(AUDIO)
