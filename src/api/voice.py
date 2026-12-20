"""Invitations, simulated mailbox, candidate interview page and the WebSocket voice interview.

Flow
1. A CV passes the filter -> `ensure_invitation` creates an invitation with a secret link
   (the "e-mail" is stored and shown in the Mailbox page instead of being sent).
2. The candidate opens  {PUBLIC_BASE_URL}/interview/<token>  (served through nginx).
3. The page opens a WebSocket to /ws/interview/<token>. Each spoken answer is sent as one
   binary audio frame, transcribed by Whisper (Groq), and fed to the LangGraph interview agent;
   the agent's next message comes back on the same socket.

The interviewer's questions are spoken by a server-side voice (Piper, see src/tts.py) served
at /interview/<token>/speech/<n>; the page detects when the candidate stops talking (Silero VAD)
and sends that turn automatically. The whole interview is recorded (webcam + both voices) in
chunks to /interview/<token>/recording, and integrity events are logged for human review.

WebSocket protocol (JSON text frames, plus binary frames for audio):
  server -> client  {"type": "welcome", "candidate", "job", "consent_required", "settings"}
                    {"type": "status", "stage": "preparing" | "transcribing" | "thinking"}
                    {"type": "question", "text", "kind", "language", "progress", "audio_url"}
                    {"type": "say", "text", "kind", "language", "audio_url"}   (nudge after silence)
                    {"type": "transcript", "text"}
                    {"type": "complete", "text", "language", "audio_url", "kind"?}  kind "terminated"
                                         when the interview was stopped for leaving the page
                    {"type": "warning", "count", "max", "text"}  the candidate left the page
                    {"type": "error", "message"}
  client -> server  {"type": "start", "consent": true}   once, before the first question
                    <binary audio>                       one spoken turn (WAV / WebM / Ogg / MP4)
                    {"type": "text", "text": "..."}      a typed answer (used by tests and tools)
                    {"type": "silence", "stage": 1 | 2}  1 = nudge the candidate, 2 = no answer
                    {"type": "proctor", "event", "detail"}  integrity event (tab hidden, no face...)
"""

import asyncio
import json
import logging
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse
from sqlalchemy.orm import Session

from src import speech, tts
from src.api.common import _apply_interview_result, _job_payload, _json_dumps, _json_loads, _restore_bot
from src.api.db import Candidate, InterviewSession, Invitation, ProctorEvent, SessionLocal, get_db
from src.chatbot.interview_bot import InterviewBot
from src.chatbot.prompts import ACKNOWLEDGEMENTS, MESSAGES
from src.config import (
    MAX_AUDIO_MB,
    MAX_PAGE_LEAVES,
    MAX_RECORDING_MB,
    NO_ANSWER_AFTER_SECONDS,
    NUDGE_AFTER_SECONDS,
    PUBLIC_BASE_URL,
    RECORDINGS_DIR,
    TURN_END_SILENCE_MS,
    VENDOR_DIR,
)
from src.llm import groq_client

logger = logging.getLogger(__name__)
router = APIRouter()

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
MAX_AUDIO_BYTES = int(MAX_AUDIO_MB * 1024 * 1024)
SPEECH_LANG = {"en": "en-US", "fr": "fr-FR", "ar": "ar-SA"}
MAX_RECORDING_BYTES = int(MAX_RECORDING_MB * 1024 * 1024)
PROCTOR_EVENTS = {
    "tab_hidden": "Left the interview tab",
    "window_blur": "Switched to another window",
    "fullscreen_exit": "Left full screen",
    "no_face": "No face visible on camera",
    "multiple_faces": "More than one face on camera",
    "camera_off": "Camera stopped",
    "face_check_unavailable": "Face check could not run in this browser",
    "tab_visible": "Came back to the interview",
    "leave_warning": "Warned for leaving the interview page",
    "terminated_for_leaving": "Interview ended: left the page too many times",
}
# Leaving the page (another tab, window or app). A tab switch fires both events, so events
# closer together than LEAVE_GROUP_SECONDS count as one leave.
LEAVE_EVENTS = {"tab_hidden", "window_blur"}
LEAVE_GROUP_SECONDS = 3.0
EVENT_BURST_SECONDS = 2.0  # repeats of one event closer than this are stored once
TERMINATED_MESSAGES = {
    "en": "The interview has ended because you left the interview page {n} times. The recruiting team will review the recording.",
    "fr": "L'entretien est terminé car vous avez quitté la page de l'entretien {n} fois. L'équipe de recrutement examinera l'enregistrement.",
    "ar": "انتهت المقابلة لأنك غادرت صفحة المقابلة {n} مرات. سيراجع فريق التوظيف التسجيل.",
}
WARNING_MESSAGES = {
    "en": "You left the interview page. Please stay on this page until the interview ends. If you leave {max} times, the interview stops and is reported as possible cheating.",
    "fr": "Vous avez quitté la page de l'entretien. Restez sur cette page jusqu'à la fin. Si vous la quittez {max} fois, l'entretien s'arrête et est signalé comme une possible fraude.",
    "ar": "لقد غادرت صفحة المقابلة. يرجى البقاء في هذه الصفحة حتى نهاية المقابلة. إذا غادرتها {max} مرات، تتوقف المقابلة ويتم الإبلاغ عنها كغش محتمل.",
}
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


def invitation_view(invitation: Invitation, integrity_flags: int = 0) -> dict[str, Any]:
    candidate = invitation.candidate
    return {
        "integrity_flags": integrity_flags,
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
    benign = {"face_check_unavailable", "tab_visible", "leave_warning", "terminated_for_leaving"}
    flags: dict[int, int] = {}
    cheating: set[int] = set()
    for event in db.query(ProctorEvent).all():
        if event.event == "terminated_for_leaving":
            cheating.add(event.invitation_id)
        if event.event not in benign:
            flags[event.invitation_id] = flags.get(event.invitation_id, 0) + 1
    return [
        {**invitation_view(inv, flags.get(inv.id, 0)), "cheating_suspected": inv.id in cheating}
        for inv in query.order_by(Invitation.id.desc()).all()
    ]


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
    """The page the candidate opens from the invitation link (built React app, see frontend/)."""
    page = WEB_DIR / "dist" / "interview.html"
    if not page.exists():
        return HTMLResponse("<p>The interview page is not built. Run npm run build in frontend/.</p>", status_code=503)
    return HTMLResponse(page.read_text(encoding="utf-8"))


def _invitation_or_404(db: Session, token: str) -> Invitation:
    invitation = db.query(Invitation).filter(Invitation.token == token).first()
    if not invitation:
        raise HTTPException(status_code=404, detail="Invitation not found")
    return invitation


def _session_state(db: Session, invitation: Invitation) -> dict[str, Any]:
    session = db.get(InterviewSession, invitation.session_id) if invitation.session_id else None
    return _json_loads(session.state_json, {}) if session else {}


def _wav_response(text: str, language: str) -> Response:
    try:
        audio = tts.synthesize(text, language)
    except tts.TTSUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(audio, media_type="audio/wav", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/interview/{token}/speech/{index}", include_in_schema=False)
def interviewer_speech(token: str, index: int, db: Session = Depends(get_db)) -> Response:
    """The interviewer's n-th message, spoken by the server voice (WAV)."""
    invitation = _invitation_or_404(db, token)
    state = _session_state(db, invitation)
    said = [m["content"] for m in state.get("transcript", []) if m["role"] == "assistant"]
    if not 0 <= index < len(said):
        raise HTTPException(status_code=404, detail="No such message")
    return _wav_response(said[index], state.get("language") or "en")


@router.get("/interview/{token}/ack/{index}", include_in_schema=False)
def acknowledgement_speech(token: str, index: int, db: Session = Depends(get_db)) -> Response:
    """A short "okay" / "d'accord" played while the agent thinks about the answer."""
    invitation = _invitation_or_404(db, token)
    language = _session_state(db, invitation).get("language") or "en"
    phrases = ACKNOWLEDGEMENTS.get(language, ACKNOWLEDGEMENTS["en"])
    return _wav_response(phrases[index % len(phrases)], language)


@router.post("/interview/{token}/recording", include_in_schema=False)
async def upload_recording_chunk(
    token: str,
    request: Request,
    part: int = Query(ge=0),
    seq: int = Query(ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Append one chunk of the candidate's webcam recording (chunks arrive in order)."""
    invitation = _invitation_or_404(db, token)
    if invitation.consent_at is None:
        raise HTTPException(status_code=403, detail="The candidate has not agreed to be recorded")
    chunk = await request.body()
    folder = RECORDINGS_DIR / f"invitation-{invitation.id}"
    folder.mkdir(parents=True, exist_ok=True)
    used = sum(f.stat().st_size for _, f in _part_files(folder))
    if used + len(chunk) > MAX_RECORDING_BYTES:
        raise HTTPException(status_code=413, detail="Recording size limit reached")
    path = folder / f"part-{part}.webm"
    with open(path, "wb" if seq == 0 else "ab") as handle:
        handle.write(chunk)
    return {"ok": True, "bytes": path.stat().st_size}


_PART_NAME = re.compile(r"^part-(\d+)\.webm$")


def _part_files(folder: Path) -> list[tuple[int, Path]]:
    """Original recording parts only (not the .seekable.webm copies)."""
    if not folder.exists():
        return []
    parts = [(int(m.group(1)), f) for f in folder.iterdir() if (m := _PART_NAME.match(f.name))]
    return sorted(parts)


def recording_parts(invitation: Invitation) -> list[dict[str, Any]]:
    return [
        {"part": number, "bytes": f.stat().st_size, "url": f"/recordings/{invitation.id}/{number}"}
        for number, f in _part_files(RECORDINGS_DIR / f"invitation-{invitation.id}")
        if f.stat().st_size > 0
    ]


def proctoring_summary(db: Session, invitation: Invitation) -> dict[str, Any]:
    events = (
        db.query(ProctorEvent).filter(ProctorEvent.invitation_id == invitation.id).order_by(ProctorEvent.id).all()
    )
    counts: dict[str, int] = {}
    for event in events:
        counts[event.event] = counts.get(event.event, 0) + 1
    flags = [
        f"{PROCTOR_EVENTS.get(name, name)}: {count} time(s)"
        for name, count in counts.items()
        if name not in {"face_check_unavailable", "tab_visible", "leave_warning", "terminated_for_leaving"}
    ]
    if counts.get("terminated_for_leaving"):
        flags.insert(0, f"Suspected cheating: left the interview page {MAX_PAGE_LEAVES} times, so the interview was stopped")
    return {
        "consent_at": invitation.consent_at.isoformat() if invitation.consent_at else None,
        "counts": counts,
        "flags": flags,
        "events": [
            {"event": e.event, "label": PROCTOR_EVENTS.get(e.event, e.event), "detail": e.detail,
             "at": e.created_at.isoformat() if e.created_at else None}
            for e in events
        ],
        "recordings": recording_parts(invitation),
        "page_leaves": counts.get("leave_warning", 0) + counts.get("terminated_for_leaving", 0),
        "max_page_leaves": MAX_PAGE_LEAVES,
        "cheating_suspected": counts.get("terminated_for_leaving", 0) > 0,
        "note": "Integrity signals are hints for human review. An interview ended for leaving the page "
        "is reported as suspected cheating; watch the recording before deciding.",
    }


@router.get("/candidates/{candidate_id}/proctoring")
def candidate_proctoring(candidate_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    invitation = db.query(Invitation).filter(Invitation.candidate_id == candidate_id).first()
    if not invitation:
        raise HTTPException(status_code=404, detail="This candidate has no voice interview")
    return {"invitation_status": invitation.status, **proctoring_summary(db, invitation)}


@router.get("/recordings/{invitation_id}/{part}", include_in_schema=False)
def recording_file(invitation_id: int, part: int) -> FileResponse:
    path = RECORDINGS_DIR / f"invitation-{invitation_id}" / f"part-{part}.webm"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Recording not found")
    return FileResponse(_seekable_copy(path), media_type="video/webm")


def _seekable_copy(path: Path) -> Path:
    """Browser recordings have no duration, so players cannot seek. If ffmpeg is installed,
    remux once (no re-encoding) after the recording has stopped growing."""
    import shutil
    import subprocess
    import time

    fixed = path.with_name(path.stem + ".seekable.webm")
    if fixed.exists() and fixed.stat().st_mtime >= path.stat().st_mtime:
        return fixed
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or time.time() - path.stat().st_mtime < 20:
        return path
    try:
        subprocess.run([ffmpeg, "-v", "error", "-y", "-i", str(path), "-c", "copy", str(fixed)], check=True, timeout=120)
        return fixed
    except (subprocess.SubprocessError, OSError) as exc:
        logger.warning("Could not make %s seekable: %s", path.name, exc)
        return path


# --- browser libraries, served from our own origin ---------------------------------------

VENDOR_SOURCES = {
    "ort/": "https://cdn.jsdelivr.net/npm/onnxruntime-web@1.22.0/dist/",
    "vad/": "https://cdn.jsdelivr.net/npm/@ricky0123/vad-web@0.0.31/dist/",
    "mediapipe/": "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@1.5.0/",
    "models/": "https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/1/",
}
VENDOR_TYPES = {".js": "application/javascript", ".mjs": "application/javascript", ".wasm": "application/wasm",
                ".onnx": "application/octet-stream", ".tflite": "application/octet-stream"}


@router.get("/vendor/{path:path}", include_in_schema=False)
def vendor_file(path: str) -> FileResponse:
    """Voice-detection and face-check libraries: fetched once from the CDN, then served locally."""
    prefix = next((p for p in VENDOR_SOURCES if path.startswith(p)), None)
    if prefix is None or ".." in path or "//" in path or Path(path).suffix not in VENDOR_TYPES:
        raise HTTPException(status_code=404, detail="Not found")
    local = VENDOR_DIR / path
    if not local.exists():
        import requests

        url = VENDOR_SOURCES[prefix] + path[len(prefix):]
        try:
            response = requests.get(url, timeout=60)
            response.raise_for_status()
        except requests.RequestException as exc:
            logger.warning("Could not download %s: %s", url, exc)
            raise HTTPException(status_code=502, detail="Library download failed") from exc
        local.parent.mkdir(parents=True, exist_ok=True)
        tmp = local.with_suffix(local.suffix + ".part")
        tmp.write_bytes(response.content)
        tmp.replace(local)
    return FileResponse(local, media_type=VENDOR_TYPES[Path(path).suffix], headers={"Cache-Control": "public, max-age=604800"})


# --- WebSocket voice interview ----------------------------------------------------------


def _speech_url(token: str, bot: InterviewBot) -> str | None:
    if not tts.server_tts_enabled():
        return None
    return f"/interview/{token}/speech/{bot.assistant_message_count() - 1}"


def _agent_message(bot: InterviewBot, token: str) -> dict[str, Any]:
    snapshot = bot.snapshot()
    language = SPEECH_LANG.get(bot.language, "en-US")
    if snapshot["complete"]:
        return {"type": "complete", "text": snapshot["message"], "language": language, "audio_url": _speech_url(token, bot)}
    return {
        "type": "question",
        "text": snapshot["message"],
        "kind": snapshot["message_type"],
        "language": language,
        "progress": snapshot["progress"],
        "audio_url": _speech_url(token, bot),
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
        db.commit()
        await websocket.send_json(
            {
                "type": "welcome",
                "candidate": candidate.name,
                "job": candidate.job.title,
                "consent_required": invitation.consent_at is None,
                "settings": {
                    "turn_end_ms": TURN_END_SILENCE_MS,
                    "nudge_after_s": NUDGE_AFTER_SECONDS,
                    "no_answer_after_s": NO_ANSWER_AFTER_SECONDS,
                    "server_voice": tts.server_tts_enabled(),
                    "acknowledgements": 4,
                    "max_page_leaves": MAX_PAGE_LEAVES,
                },
            }
        )
        # Nothing starts (no questions, no recording) until the candidate agrees.
        if not await _wait_for_start(websocket, db, invitation):
            return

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
            tts.prefetch((bot.language,))
        else:
            bot = _restore_bot(session, candidate)  # resume after a reconnect
        invitation.status = "in_progress"
        db.commit()
        await websocket.send_json(_agent_message(bot, token))

        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                return
            control = _json_payload(message)
            if control.get("type") == "proctor":
                if _log_proctor_event(db, invitation, control) and await _handle_page_leave(websocket, db, invitation, session, bot, candidate):
                    return  # the interview was stopped
                continue
            if control.get("type") == "silence":
                if int(control.get("stage") or 1) < 2:
                    index = bot.say(MESSAGES["nudge"].get(bot.language, MESSAGES["nudge"]["en"]))
                    session.state_json = _json_dumps(bot.to_dict())
                    db.commit()
                    await websocket.send_json(
                        {
                            "type": "say",
                            "kind": "nudge",
                            "text": bot.messages[-1]["content"],
                            "language": SPEECH_LANG.get(bot.language, "en-US"),
                            "audio_url": f"/interview/{token}/speech/{index}" if tts.server_tts_enabled() else None,
                        }
                    )
                    continue
                answer = ""  # still silent: the agent treats it as a non-answer and moves on
            else:
                answer = await _read_answer(websocket, message, bot)
                if answer is None:
                    continue

            await websocket.send_json({"type": "status", "stage": "thinking"})
            result = await asyncio.to_thread(bot.answer, answer)
            session.state_json = _json_dumps(bot.to_dict())
            session.is_complete = bool(result["complete"])
            if session.is_complete and result.get("report"):
                report = {**result["report"], "integrity": proctoring_summary(db, invitation)}
                session.final_report_json = _json_dumps(report)
                _apply_interview_result(candidate, report)
                invitation.status = "completed"
                invitation.completed_at = _utcnow()
            db.commit()

            await websocket.send_json(_agent_message(bot, token))
            if session.is_complete:
                await websocket.close()
                return


async def _wait_for_start(websocket: WebSocket, db: Session, invitation: Invitation) -> bool:
    """Wait for {"type": "start", "consent": true}. Already-consented reconnects skip this."""
    if invitation.consent_at is not None:
        return True
    while True:
        message = await websocket.receive()
        if message["type"] == "websocket.disconnect":
            return False
        payload = _json_payload(message)
        if payload.get("type") == "start" and payload.get("consent") is True:
            invitation.consent_at = _utcnow()
            db.commit()
            return True


def _json_payload(message: dict[str, Any]) -> dict[str, Any]:
    if message.get("text") is None:
        return {}
    try:
        payload = json.loads(message["text"])
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


_last_event: dict[tuple[int, str], float] = {}


def _log_proctor_event(db: Session, invitation: Invitation, payload: dict[str, Any]) -> bool:
    """Store an integrity event sent by the page. Returns True when it is a new page leave."""
    event = str(payload.get("event") or "")[:40]
    if event not in PROCTOR_EVENTS:
        return False
    if event in {"leave_warning", "terminated_for_leaving"}:
        return False  # only the server records these
    key = (invitation.id, event)
    now = datetime.now().timestamp()
    if now - _last_event.get(key, 0) < EVENT_BURST_SECONDS:  # ignore bursts of the same event
        return False
    _last_event[key] = now
    db.add(ProctorEvent(invitation_id=invitation.id, event=event, detail=str(payload.get("detail") or "")[:300]))
    db.commit()
    if event not in LEAVE_EVENTS:
        return False
    leave_key = (invitation.id, "page_leave")
    new_leave = now - _last_event.get(leave_key, 0) >= LEAVE_GROUP_SECONDS
    _last_event[leave_key] = now
    return new_leave


async def _handle_page_leave(
    websocket: WebSocket, db: Session, invitation: Invitation, session: InterviewSession, bot: InterviewBot, candidate: Candidate
) -> bool:
    """Warn the candidate for leaving the page; stop the interview at MAX_PAGE_LEAVES. True if stopped."""
    leaves = 1 + (
        db.query(ProctorEvent)
        .filter(ProctorEvent.invitation_id == invitation.id, ProctorEvent.event == "leave_warning")
        .count()
    )  # counted from the database, so reloading the page does not reset it
    language = bot.language if bot.language in TERMINATED_MESSAGES else "en"
    if leaves < MAX_PAGE_LEAVES:
        db.add(ProctorEvent(invitation_id=invitation.id, event="leave_warning", detail=f"{leaves} of {MAX_PAGE_LEAVES}"))
        db.commit()
        await websocket.send_json(
            {
                "type": "warning",
                "count": leaves,
                "max": MAX_PAGE_LEAVES,
                "text": WARNING_MESSAGES[language].format(max=MAX_PAGE_LEAVES),
            }
        )
        return False

    db.add(ProctorEvent(invitation_id=invitation.id, event="terminated_for_leaving", detail=f"{leaves} of {MAX_PAGE_LEAVES}"))
    db.flush()
    report = _cheating_report(bot, leaves)
    report["integrity"] = proctoring_summary(db, invitation)
    session.is_complete = True
    session.final_report_json = _json_dumps(report)
    _apply_interview_result(candidate, report)
    invitation.status = "completed"
    invitation.completed_at = _utcnow()
    db.commit()
    text = TERMINATED_MESSAGES[language].format(n=leaves)
    index = bot.say(text, kind="closing")
    session.state_json = _json_dumps(bot.to_dict())
    db.commit()
    await websocket.send_json(
        {
            "type": "complete",
            "kind": "terminated",
            "text": text,
            "language": SPEECH_LANG.get(bot.language, "en-US"),
            "audio_url": f"/interview/{invitation.token}/speech/{index}" if tts.server_tts_enabled() else None,
        }
    )
    await websocket.close()
    return True


def _cheating_report(bot: InterviewBot, leaves: int) -> dict[str, Any]:
    """Final report for an interview stopped because the candidate kept leaving the page."""
    state = bot.state or {}
    turns = state.get("turns", [])
    return {
        "interview_score": 0,
        "final_chat_score": 0,
        "recommendation": "reject",
        "cheating_suspected": True,
        "overall_impression": (
            f"The interview was stopped because the candidate left the interview page {leaves} times "
            "despite warnings. Treated as suspected cheating: review the recording before a final decision."
        ),
        "strengths": [],
        "concerns": [f"Left the interview page {leaves} times (another tab or window)"],
        "ended_early": True,
        "end_reason": "integrity_violation",
        "end_reason_label": "Suspected cheating: left the interview page too many times",
        "questions_planned": len(state.get("planned_questions", [])),
        "questions_covered": len({t.get("index") for t in turns if t.get("index") is not None}),
        "language": state.get("language"),
        "per_question_scores": [
            {
                "question": t.get("question"),
                "type": t.get("question_type"),
                "competency": t.get("competency"),
                "answer": t.get("answer"),
                "score": t.get("score") or 0,
                "intent": t.get("intent"),
                "rationale": t.get("rationale", ""),
            }
            for t in turns
        ],
        "decisions": state.get("decisions", []),
    }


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

    payload = _json_payload(message)
    if payload.get("type") == "text" and str(payload.get("text") or "").strip():
        return str(payload["text"]).strip()
    if payload.get("type") == "ping":
        await websocket.send_json({"type": "pong"})
    return None
