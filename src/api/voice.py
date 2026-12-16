"""Invitations, simulated mailbox, candidate interview page and the WebSocket voice interview.

Flow
1. A CV passes the filter -> `ensure_invitation` creates an invitation with a secret link
   (the "e-mail" is stored and shown in the Mailbox page instead of being sent).
2. The candidate opens  {PUBLIC_BASE_URL}/interview/<token>  (served through nginx).
3. The page opens a WebSocket to /ws/interview/<token>. Each spoken answer is sent as one
   binary audio frame, transcribed by Whisper (Groq), and fed to the LangGraph interview agent;
   the agent's next message comes back on the same socket.

WebSocket protocol (JSON text frames, plus binary frames for audio):
  server -> client  {"type": "welcome", "candidate", "job", "language"}
                    {"type": "status", "stage": "preparing" | "transcribing" | "thinking"}
                    {"type": "question", "text", "kind", "language", "progress"}
                    {"type": "transcript", "text"}
                    {"type": "complete", "text", "language"}
                    {"type": "error", "message"}
  client -> server  <binary audio>                     one answer (WebM / Ogg / MP4 / WAV)
                    {"type": "text", "text": "..."}    a typed answer (used by tests and tools)
"""

import asyncio
import json
import logging
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from src.api.common import _apply_interview_result, _job_payload, _json_dumps, _json_loads, _restore_bot
from src.api.db import Candidate, InterviewSession, Invitation, SessionLocal, get_db
from src.chatbot.interview_bot import InterviewBot
from src.config import MAX_AUDIO_MB, PUBLIC_BASE_URL
from src.llm import groq_client
from src import speech

logger = logging.getLogger(__name__)
router = APIRouter()

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
MAX_AUDIO_BYTES = int(MAX_AUDIO_MB * 1024 * 1024)
SPEECH_LANG = {"en": "en-US", "fr": "fr-FR", "ar": "ar-SA"}
# One live connection per invitation, so two tabs cannot answer the same interview.
_active_tokens: set[str] = set()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)  # stored naive, in UTC


# --- invitations ------------------------------------------------------------------------


def interview_link(token: str) -> str:
    return f"{PUBLIC_BASE_URL.rstrip('/')}/interview/{token}"


def ensure_invitation(db: Session, candidate: Candidate) -> Invitation | None:
    """Create the invitation for a candidate who passed the CV filter (once per candidate)."""
    if not candidate.passed_filter:
        return None
    existing = db.query(Invitation).filter(Invitation.candidate_id == candidate.id).first()
    if existing:
        return existing
    cv = _json_loads(candidate.parsed_cv_json, {})
    token = secrets.token_urlsafe(24)
    job_title = candidate.job.title
    name = candidate.name or "candidate"
    link = interview_link(token)
    invitation = Invitation(
        candidate_id=candidate.id,
        token=token,
        email_to=str(cv.get("email") or f"candidate-{candidate.id}@example.com"),
        subject=f"Interview invitation: {job_title}",
        body=(
            f"Hello {name},\n\n"
            f"Thank you for applying for the {job_title} position. Your profile has been shortlisted, "
            "and we would like to invite you to a short voice interview with our AI interviewer.\n\n"
            f"Start your interview here: {link}\n\n"
            "What to expect:\n"
            "- About 5 to 8 questions, 10 to 15 minutes in total.\n"
            "- Each question is read aloud; you answer by speaking (allow microphone access).\n"
            "- You can stop at any time by saying you want to end the interview.\n\n"
            "Please use a quiet place and a recent version of Chrome, Edge or Firefox.\n\n"
            "Best regards,\nThe recruiting team"
        ),
        status="sent",
    )
    db.add(invitation)
    db.flush()
    logger.info("Invitation created for candidate %s (%s)", candidate.id, invitation.email_to)
    return invitation


def ensure_invitations_for_job(db: Session, job_id: int) -> int:
    candidates = (
        db.query(Candidate).filter(Candidate.job_id == job_id, Candidate.passed_filter.is_(True)).all()
    )
    before = db.query(Invitation).count()
    for candidate in candidates:
        ensure_invitation(db, candidate)
    db.flush()
    return db.query(Invitation).count() - before


def backfill_invitations() -> int:
    """At startup: invite candidates who passed before this feature existed."""
    with SessionLocal() as db:
        created = 0
        for candidate in db.query(Candidate).filter(Candidate.passed_filter.is_(True)).all():
            had = db.query(Invitation).filter(Invitation.candidate_id == candidate.id).first()
            if not had:
                ensure_invitation(db, candidate)
                created += 1
        db.commit()
        return created


def invitation_view(invitation: Invitation) -> dict[str, Any]:
    candidate = invitation.candidate
    return {
        "invitation_id": invitation.id,
        "candidate_id": candidate.id,
        "candidate_name": candidate.name,
        "job_id": candidate.job_id,
        "job_title": candidate.job.title,
        "to": invitation.email_to,
        "subject": invitation.subject,
        "body": invitation.body,
        "link": interview_link(invitation.token),
        "status": invitation.status,
        "created_at": invitation.created_at.isoformat() if invitation.created_at else None,
        "opened_at": invitation.opened_at.isoformat() if invitation.opened_at else None,
        "completed_at": invitation.completed_at.isoformat() if invitation.completed_at else None,
        "interview_score": candidate.interview_score,
        "recommendation": candidate.recommendation,
    }


@router.get("/mailbox")
def mailbox(job_id: int | None = Query(default=None), db: Session = Depends(get_db)) -> list[dict[str, Any]]:
    """Simulated outbox: every invitation 'e-mail' that would have been sent, newest first."""
    query = db.query(Invitation).join(Candidate)
    if job_id is not None:
        query = query.filter(Candidate.job_id == job_id)
    return [invitation_view(inv) for inv in query.order_by(Invitation.id.desc()).all()]


@router.get("/invitations/{token}")
def invitation_info(token: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    invitation = db.query(Invitation).filter(Invitation.token == token).first()
    if not invitation:
        raise HTTPException(status_code=404, detail="Invitation not found")
    return {
        "candidate_name": invitation.candidate.name,
        "job_title": invitation.candidate.job.title,
        "status": invitation.status,
    }


@router.get("/interview/{token}", response_class=HTMLResponse, include_in_schema=False)
def candidate_page(token: str) -> HTMLResponse:
    """The page the candidate opens from the invitation link."""
    return HTMLResponse((WEB_DIR / "interview.html").read_text(encoding="utf-8"))


# --- WebSocket voice interview ----------------------------------------------------------


def _agent_message(bot: InterviewBot) -> dict[str, Any]:
    snapshot = bot.snapshot()
    language = (bot.state or {}).get("language") or "en"
    if snapshot["complete"]:
        return {"type": "complete", "text": snapshot["message"], "language": SPEECH_LANG.get(language, "en-US")}
    return {
        "type": "question",
        "text": snapshot["message"],
        "kind": snapshot["message_type"],
        "language": SPEECH_LANG.get(language, "en-US"),
        "progress": snapshot["progress"],
    }


@router.websocket("/ws/interview/{token}")
async def voice_interview(websocket: WebSocket, token: str) -> None:
    await websocket.accept()
    if token in _active_tokens:
        await websocket.send_json({"type": "error", "message": "This interview is already open in another window."})
        await websocket.close(code=4409)
        return
    _active_tokens.add(token)
    try:
        await _run_interview(websocket, token)
    except WebSocketDisconnect:
        logger.info("Candidate disconnected from interview %s", token[:6])
    finally:
        _active_tokens.discard(token)


async def _run_interview(websocket: WebSocket, token: str) -> None:
    with SessionLocal() as db:
        invitation = db.query(Invitation).filter(Invitation.token == token).first()
        if invitation is None:
            await websocket.send_json({"type": "error", "message": "This interview link is not valid."})
            await websocket.close(code=4404)
            return
        candidate = invitation.candidate
        if invitation.status == "completed":
            await websocket.send_json(
                {"type": "complete", "text": "This interview is already complete. Thank you!", "language": "en-US"}
            )
            await websocket.close()
            return

        now = _utcnow()
        invitation.opened_at = invitation.opened_at or now
        await websocket.send_json(
            {"type": "welcome", "candidate": candidate.name, "job": candidate.job.title}
        )

        session = db.get(InterviewSession, invitation.session_id) if invitation.session_id else None
        if session is None:
            await websocket.send_json({"type": "status", "stage": "preparing"})
            bot = InterviewBot(client=groq_client)
            await asyncio.to_thread(
                bot.start_session, _json_loads(candidate.parsed_cv_json, {}), _job_payload(candidate.job), candidate.id
            )
            session = InterviewSession(
                id=uuid4().hex,
                candidate_id=candidate.id,
                state_json=_json_dumps(bot.to_dict()),
                is_complete=False,
            )
            db.add(session)
            invitation.session_id = session.id
        else:
            bot = _restore_bot(session, candidate)  # resume after a reconnect
        invitation.status = "in_progress"
        db.commit()
        await websocket.send_json(_agent_message(bot))

        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                return
            answer = await _read_answer(websocket, message, bot)
            if answer is None:
                continue

            await websocket.send_json({"type": "status", "stage": "thinking"})
            result = await asyncio.to_thread(bot.answer, answer)
            session.state_json = _json_dumps(bot.to_dict())
            session.is_complete = bool(result["complete"])
            if session.is_complete and result.get("report"):
                session.final_report_json = _json_dumps(result["report"])
                _apply_interview_result(candidate, result["report"])
                invitation.status = "completed"
                invitation.completed_at = _utcnow()
            db.commit()

            await websocket.send_json(_agent_message(bot))
            if session.is_complete:
                await websocket.close()
                return


async def _read_answer(websocket: WebSocket, message: dict[str, Any], bot: InterviewBot) -> str | None:
    """Turn one incoming frame into answer text, or None if there is nothing to answer with."""
    if message.get("bytes") is not None:
        audio = message["bytes"]
        if len(audio) > MAX_AUDIO_BYTES:
            await websocket.send_json({"type": "error", "message": "That recording is too long. Please answer in under 3 minutes."})
            return None
        await websocket.send_json({"type": "status", "stage": "transcribing"})
        question = ((bot.state or {}).get("last_message") or {}).get("content")
        try:
            text = await asyncio.to_thread(speech.transcribe_audio, audio, question)
        except speech.TranscriptionError as exc:
            await websocket.send_json({"type": "error", "message": f"We could not process your recording: {exc}"})
            return None
        if not text:
            await websocket.send_json({"type": "error", "message": "We could not hear anything. Please try again."})
            return None
        await websocket.send_json({"type": "transcript", "text": text})
        return text

    try:
        payload = json.loads(message.get("text") or "{}")
    except json.JSONDecodeError:
        payload = {}
    if payload.get("type") == "text" and str(payload.get("text") or "").strip():
        return str(payload["text"]).strip()
    if payload.get("type") == "ping":
        await websocket.send_json({"type": "pong"})
    return None
