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


def open_interview(client, token, consent=True):
    """Connect, check the welcome, give consent; returns (ws, first agent message)."""
    ws = client.websocket_connect(f"/ws/interview/{token}").__enter__()
    welcome = ws.receive_json()
    assert welcome["type"] == "welcome"
    if welcome["consent_required"]:
        assert consent
        ws.send_text(json.dumps({"type": "start", "consent": True}))
    message = ws.receive_json()
    while message["type"] == "status":
        message = ws.receive_json()
    return ws, message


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
    # The React call screen (built into src/web/dist) with the voice-detection scripts it needs.
    assert page.status_code == 200 and 'id="root"' in page.text and "/vendor/vad/bundle.min.js" in page.text
    assert client.get(f"/invitations/{inv.token}").json()["job_title"] == "Python Developer"
    assert client.get("/invitations/not-a-token").status_code == 404
    assert client.get("/interview/graph").json()["nodes"]  # the graph endpoint is not shadowed


def test_voice_interview_end_to_end(client, monkeypatch):
    heard = []
    monkeypatch.setattr(speech, "transcribe_audio", lambda audio, prompt=None: heard.append(prompt) or "GOOD answer with a concrete example")
    cid = make_candidate(72, True)
    inv = invite(cid)
    ws, question = open_interview(client, inv.token)
    assert question["type"] == "question" and question["text"] == "Planned question 1?" and question["language"] == "en-US"
    assert question["audio_url"] is None  # TTS_ENGINE=browser in tests
    for _ in range(6):
        ws.send_bytes(AUDIO)
        assert ws.receive_json() == {"type": "status", "stage": "transcribing"}
        assert ws.receive_json()["text"] == "GOOD answer with a concrete example"
        assert ws.receive_json() == {"type": "status", "stage": "thinking"}
        message = ws.receive_json()
    assert message["type"] == "complete"
    ws.__exit__(None, None, None)
    assert heard[0] == "Planned question 1?"  # the question is given to Whisper as context
    mails = client.get("/mailbox").json()
    mail = next(m for m in mails if m["candidate_id"] == cid)
    assert mail["status"] == "completed" and mail["recommendation"] == "advance" and mail["interview_score"] == 85
    detail = next(c for c in client.get(f"/jobs/{mail['job_id']}/candidates").json() if c["candidate_id"] == cid)
    assert detail["interview_via_invitation"] and detail["interview_complete"] and detail["invitation_status"] == "completed"
    assert "integrity" in detail["interview_report"]


def test_nothing_starts_without_consent(client):
    inv = invite(make_candidate(72, True))
    with client.websocket_connect(f"/ws/interview/{inv.token}") as ws:
        assert ws.receive_json()["consent_required"] is True
        ws.send_text(json.dumps({"type": "start", "consent": False}))
        ws.send_text(json.dumps({"type": "text", "text": "GOOD"}))
    with SessionLocal() as db:
        stored = db.get(Invitation, inv.id)
        assert stored.consent_at is None and stored.session_id is None  # no interview was started
    assert client.post(f"/interview/{inv.token}/recording?part=1&seq=0", content=b"x").status_code == 403


def test_reconnect_resumes_and_completed_link_is_closed(client):
    inv = invite(make_candidate(72, True))
    ws, first = open_interview(client, inv.token)
    ws.send_text(json.dumps({"type": "text", "text": "GOOD first answer"}))
    ws.receive_json()  # thinking
    assert ws.receive_json()["text"] == "Planned question 2?"
    ws.__exit__(None, None, None)
    with client.websocket_connect(f"/ws/interview/{inv.token}") as ws:
        welcome = ws.receive_json()
        assert welcome["type"] == "welcome" and welcome["consent_required"] is False  # consent remembered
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
    first, _ = open_interview(client, inv.token)
    with client.websocket_connect(f"/ws/interview/{inv.token}") as second:
        assert "another window" in second.receive_json()["message"]
    first.__exit__(None, None, None)


def test_silence_nudge_then_no_answer(client):
    inv = invite(make_candidate(72, True))
    ws, question = open_interview(client, inv.token)
    ws.send_text(json.dumps({"type": "silence", "stage": 1}))
    nudge = ws.receive_json()
    assert nudge["type"] == "say" and nudge["kind"] == "nudge" and "Take your time" in nudge["text"]
    ws.send_text(json.dumps({"type": "silence", "stage": 2}))
    ws.receive_json()  # thinking
    after = ws.receive_json()
    assert after["type"] == "question" and after["kind"] == "clarification"  # agent asks the question again
    ws.__exit__(None, None, None)
    with SessionLocal() as db:
        state = json.loads(db.get(Invitation, inv.id).candidate.interview_sessions[-1].state_json)
    assert state["turns"][-1]["intent"] == "non_answer"
    assert [m["kind"] for m in state["transcript"]][:3] == ["question", "nudge", "answer"]


def test_proctoring_events_and_recording(client):
    cid = make_candidate(72, True)
    inv = invite(cid)
    ws, _ = open_interview(client, inv.token)
    for event in ["tab_hidden", "tab_hidden", "multiple_faces", "not_a_real_event"]:
        ws.send_text(json.dumps({"type": "proctor", "event": event, "detail": "test"}))
    ws.send_text(json.dumps({"type": "proctor", "event": "no_face", "detail": "3 s"}))
    ws.send_text(json.dumps({"type": "text", "text": "GOOD"}))  # events are processed in order before this
    warning = ws.receive_json()  # leaving the tab warns the candidate
    assert warning["type"] == "warning" and warning["count"] == 1 and warning["max"] == 3
    ws.receive_json(); ws.receive_json()
    ws.__exit__(None, None, None)
    assert client.post(f"/interview/{inv.token}/recording?part=7&seq=0", content=b"\x1a\x45\xdf\xa3" + b"A" * 100).json()["ok"]
    assert client.post(f"/interview/{inv.token}/recording?part=7&seq=1", content=b"B" * 50).json()["bytes"] == 154
    report = client.get(f"/candidates/{cid}/proctoring").json()
    assert report["counts"] == {"tab_hidden": 1, "leave_warning": 1, "multiple_faces": 1, "no_face": 1}  # burst de-duplicated, unknown ignored
    assert len(report["flags"]) == 3 and report["consent_at"]
    assert report["page_leaves"] == 1 and not report["cheating_suspected"]
    assert report["recordings"][0]["bytes"] == 154
    video = client.get(report["recordings"][0]["url"])
    assert video.status_code == 200 and video.headers["content-type"] == "video/webm" and len(video.content) == 154
    mail = next(m for m in client.get("/mailbox").json() if m["candidate_id"] == cid)
    assert mail["integrity_flags"] == 3
    folder = voice.RECORDINGS_DIR / f"invitation-{inv.id}"
    (folder / "part-7.seekable.webm").write_bytes(b"copy")  # repaired copies are not listed as parts
    assert [r["part"] for r in client.get(f"/candidates/{cid}/proctoring").json()["recordings"]] == [7]


def test_leaving_the_page_warns_then_stops_as_suspected_cheating(client, monkeypatch):
    monkeypatch.setattr(voice, "LEAVE_GROUP_SECONDS", 0)  # each event below is a separate leave
    monkeypatch.setattr(voice, "EVENT_BURST_SECONDS", 0)
    cid = make_candidate(80, True)
    inv = invite(cid)
    ws, first = open_interview(client, inv.token)
    assert first["type"] == "question"

    ws.send_text(json.dumps({"type": "proctor", "event": "tab_hidden"}))
    assert ws.receive_json() == {"type": "warning", "count": 1, "max": 3, "text": voice.WARNING_MESSAGES["en"].format(max=3)}
    ws.send_text(json.dumps({"type": "proctor", "event": "fullscreen_exit"}))  # not leaving the page
    ws.send_text(json.dumps({"type": "proctor", "event": "leave_warning"}))  # the page cannot forge these
    ws.send_text(json.dumps({"type": "proctor", "event": "window_blur"}))
    assert ws.receive_json()["count"] == 2
    ws.__exit__(None, None, None)

    # Reconnecting does not reset the count: the third leave stops the interview.
    ws, _ = open_interview(client, inv.token)
    ws.send_text(json.dumps({"type": "proctor", "event": "tab_hidden"}))
    end = ws.receive_json()
    assert end["type"] == "complete" and end["kind"] == "terminated" and "3 times" in end["text"]
    ws.__exit__(None, None, None)

    candidate = next(c for c in client.get(f"/jobs/{_job_of(cid)}/candidates").json() if c["candidate_id"] == cid)
    report = candidate["interview_report"]
    assert report["cheating_suspected"] and report["recommendation"] == "reject" and report["end_reason"] == "integrity_violation"
    assert candidate["interview_score"] == 0 and candidate["recommendation"] == "reject" and candidate["interview_complete"]
    proctoring = client.get(f"/candidates/{cid}/proctoring").json()
    assert proctoring["cheating_suspected"] and proctoring["page_leaves"] == 3
    assert proctoring["flags"][0].startswith("Suspected cheating")
    mail = next(m for m in client.get("/mailbox").json() if m["candidate_id"] == cid)
    assert mail["status"] == "completed" and mail["cheating_suspected"]
    with client.websocket_connect(f"/ws/interview/{inv.token}") as closed:  # the link is closed now
        assert closed.receive_json()["type"] == "complete"


def _job_of(candidate_id: int) -> int:
    with SessionLocal() as db:
        return db.get(Candidate, candidate_id).job_id


def test_server_voice_and_acknowledgements(client, monkeypatch):
    from src import tts
    spoken = []
    monkeypatch.setattr(tts, "server_tts_enabled", lambda: True)
    monkeypatch.setattr(tts, "synthesize", lambda text, language="en": spoken.append((text, language)) or b"RIFF-fake-wav")
    inv = invite(make_candidate(72, True))
    ws, question = open_interview(client, inv.token)
    assert question["audio_url"] == f"/interview/{inv.token}/speech/0"
    ws.send_text(json.dumps({"type": "silence", "stage": 1}))
    assert ws.receive_json()["audio_url"] == f"/interview/{inv.token}/speech/1"
    ws.__exit__(None, None, None)
    audio = client.get(question["audio_url"])
    assert audio.status_code == 200 and audio.headers["content-type"] == "audio/wav"
    assert spoken[-1] == ("Planned question 1?", "en")
    assert client.get(f"/interview/{inv.token}/speech/1").status_code == 200 and "Take your time" in spoken[-1][0]
    assert client.get(f"/interview/{inv.token}/speech/9").status_code == 404
    assert client.get(f"/interview/{inv.token}/ack/2").status_code == 200 and spoken[-1][0] == "Alright."

    def unavailable(text, language="en"):
        raise tts.TTSUnavailable("no voice")

    monkeypatch.setattr(tts, "synthesize", unavailable)
    assert client.get(question["audio_url"]).status_code == 503  # the page then uses the browser voice


def test_bad_token_and_failed_transcription(client, monkeypatch):
    with client.websocket_connect("/ws/interview/nope") as ws:
        assert ws.receive_json()["type"] == "error"
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()

    def broken(audio, prompt=None):
        raise speech.TranscriptionError("Rate limit or quota reached (HTTP 429).")

    monkeypatch.setattr(speech, "transcribe_audio", broken)
    inv = invite(make_candidate(72, True))
    ws, _ = open_interview(client, inv.token)
    ws.send_bytes(AUDIO)
    ws.receive_json()  # transcribing
    error = ws.receive_json()
    assert error["type"] == "error" and "429" in error["message"]
    ws.send_text(json.dumps({"type": "text", "text": "GOOD"}))  # the interview is still usable
    ws.receive_json()
    assert ws.receive_json()["text"] == "Planned question 2?"
    ws.__exit__(None, None, None)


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


def test_tts_text_splitting_and_wav_joining():
    import io
    import wave
    from src import tts

    text = "A" * 150 + ". " + "word " * 60 + ". Short."
    chunks = tts._split_for_tts(text, 200)
    assert all(len(c) <= 200 for c in chunks) and " ".join(chunks).split() == text.split()

    def tone(frames):
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b"\x00\x01" * frames)
        return buffer.getvalue()

    joined = tts.join_wavs([tone(16000), tone(8000)])
    assert abs(tts.wav_duration_seconds(joined) - 1.5) < 1e-6


def test_tts_disabled_engine():
    from src import tts
    assert tts.server_tts_enabled() is False  # TTS_ENGINE=browser in tests
    with pytest.raises(tts.TTSUnavailable):
        tts.synthesize("Hello", "en")
