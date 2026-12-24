import asyncio
import hashlib
import re
import unicodedata
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.api.assistant import router as assistant_router
from src.api.benchmark import router as benchmark_router
from src.api.fairness import router as fairness_router
from src.api.common import (
    _apply_interview_result,
    _clamp,
    _job_payload,
    _job_threshold,
    _json_dumps,
    _json_loads,
    _restore_bot,
)
from src.api.db import (
    Base,
    Candidate,
    InterviewSession,
    Invitation,
    Job,
    SessionLocal,
    engine,
    ensure_new_columns,
    get_db,
)
from src import tts
from src.api.voice import backfill_invitations, ensure_invitation, ensure_invitations_for_job
from src.api.voice import router as voice_router
from src.chatbot.interview_bot import InterviewBot, convert_legacy_state
from src.config import (
    CORS_ORIGINS,
    MAX_UPLOAD_MB,
    UPLOAD_DIR,
)
from src.evaluation.explainer import (
    SYNTHETIC_TEST_SET,
    evaluate_filtering_system,
    generate_candidate_breakdown,
    heuristic_candidate_breakdown,
    run_bias_audit,
)
from src.samples import MIME_TYPES, list_sample_cvs, load_sample_jobs
from src.llm import check_llm, groq_client
from src.parsers.cv_parser import CVParsingError, parse_cv_file
from src.scoring.scorer import score_candidate


logger = logging.getLogger(__name__)
ALLOWED_EXTENSIONS = {".pdf", ".docx"}
MAX_UPLOAD_BYTES = int(MAX_UPLOAD_MB * 1024 * 1024)


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)
    ensure_new_columns()
    tts.prefetch(("en",))  # download/load the interviewer voice in the background
    created = backfill_invitations()
    if created:
        logger.info("Created %s interview invitations for candidates who already passed", created)
    if not groq_client.available:
        logger.warning("No LLM API key configured: heuristic fallbacks will be used.")
    yield


app = FastAPI(
    title="Recruitment Filtering API",
    description="CV parsing, candidate scoring, shortlist ranking, and chatbot interviews.",
    version="0.2.0",
    lifespan=lifespan,
)
# The web app is served by this API (same origin); CORS only matters for the Vite dev
# server (npm run dev). Wildcard origins + credentials is unsafe, so origins are listed explicitly.
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class JobCreate(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    description: str = Field(min_length=1)
    requirements: dict[str, Any] | list[Any] | str | None = None
    pass_threshold: float | None = Field(default=None, ge=0, le=100)


class JobCreated(BaseModel):
    job_id: int
    pass_threshold: float


class JobSummary(BaseModel):
    job_id: int
    title: str
    description: str
    requirements: dict[str, Any] | list[Any] | str | None = None
    pass_threshold: float


class ThresholdUpdate(BaseModel):
    pass_threshold: float = Field(ge=0, le=100)


class ThresholdResult(BaseModel):
    job_id: int
    pass_threshold: float
    passed: int
    total: int


class CandidateUploadResult(BaseModel):
    candidate_id: int
    name: str | None
    score: float
    similarity_score: float | None = None
    llm_score: float | None = None
    weighted_score: float | None = None
    passed_filter: bool
    llm_justification: list[str] = []
    duplicate: bool = False
    duplicate_reason: str | None = None


class CandidateDetail(BaseModel):
    candidate_id: int
    job_id: int | None = None
    job_title: str | None = None
    name: str | None
    filename: str
    similarity_score: float
    llm_score: float
    weighted_score: float
    passed_filter: bool
    interview_score: float | None
    final_ranking_score: float | None
    recommendation: str | None
    status: str
    llm_justification: list[str]
    education: list[dict[str, Any]]
    interview_session_id: str | None
    interview_complete: bool
    interview_messages: list[dict[str, str]]
    interview_report: dict[str, Any] | None
    interview_progress: dict[str, int] | None = None
    invitation_status: str | None = None
    interview_via_invitation: bool = False
    profile: dict[str, Any] = {}
    # Human in the loop: the AI suggests (`recommendation`), the recruiter decides.
    awaiting_decision: bool = False
    human_decision: str | None = None
    human_reason: str | None = None
    decided_at: datetime | None = None
    ai_overridden: bool = False


DECISIONS = ("advance", "hold", "reject")


class DecisionRequest(BaseModel):
    decision: Literal["advance", "hold", "reject"]
    reason: str = Field(default="", max_length=1000)


class ShortlistCandidate(BaseModel):
    candidate_id: int
    name: str | None
    similarity_score: float
    llm_score: float
    weighted_score: float
    passed_filter: bool
    llm_justification: list[str]


class FinalRankingCandidate(BaseModel):
    candidate_id: int
    name: str | None
    cv_filter_score: float
    interview_score: float | None
    final_ranking_score: float | None
    status: str
    recommendation: str | None
    llm_justification: list[str]


class InterviewStartResponse(BaseModel):
    session_id: str
    first_question: str


class InterviewAnswer(BaseModel):
    answer: str = Field(min_length=1)


class InterviewAnswerResponse(BaseModel):
    next_question: str | None
    is_complete: bool
    follow_up: str | None
    # What the interview agent said back: a question, follow-up, clarification or closing.
    message: str | None = None
    message_type: str | None = None
    ended_early: bool = False
    end_reason: str | None = None
    progress: dict[str, int] | None = None


@app.get("/health")
def health(check_llm_call: bool = Query(default=False, alias="check_llm")) -> dict[str, Any]:
    """With ?check_llm=true, makes one tiny real LLM request and reports whether it works."""
    result: dict[str, Any] = {"status": "ok", "llm_configured": groq_client.available}
    if check_llm_call:
        llm = check_llm()
        result["llm_working"] = llm["ok"]
        result["llm_error"] = llm["error"]
    return result


@app.post("/jobs", response_model=JobCreated)
async def create_job(payload: JobCreate, db: Session = Depends(get_db)) -> JobCreated:
    title = " ".join(payload.title.split())
    if not title:
        raise HTTPException(status_code=422, detail="Give the job a title.")
    taken = next((j for j in db.query(Job).all() if _same_text(j.title, title)), None)
    if taken is not None:
        raise HTTPException(
            status_code=409,
            detail=f'A job named "{taken.title}" already exists. Choose a different name, for example by adding the team or location.',
        )
    job = Job(
        title=title,
        description=payload.description,
        requirements_json=_json_dumps(payload.requirements or {}),
        pass_threshold=payload.pass_threshold,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return JobCreated(job_id=job.id, pass_threshold=_job_threshold(job))


@app.get("/jobs", response_model=list[JobSummary])
def list_jobs(db: Session = Depends(get_db)) -> list[JobSummary]:
    jobs = db.query(Job).order_by(Job.created_at.desc()).all()
    result: list[JobSummary] = []
    for job in jobs:
        result.append(
            JobSummary(
                job_id=job.id,
                title=job.title,
                description=job.description,
                requirements=_json_loads(job.requirements_json, {}),
                pass_threshold=_job_threshold(job),
            )
        )
    return result


@app.patch("/jobs/{job_id}/threshold", response_model=ThresholdResult)
def update_threshold(
    job_id: int,
    payload: ThresholdUpdate,
    db: Session = Depends(get_db),
) -> ThresholdResult:
    """Change the pass mark and re-apply it to already-scored candidates (no re-scoring)."""
    job = _get_job_or_404(db, job_id)
    job.pass_threshold = payload.pass_threshold
    candidates = db.query(Candidate).filter(Candidate.job_id == job_id).all()
    for candidate in candidates:
        candidate.passed_filter = float(candidate.weighted_score or 0) >= payload.pass_threshold
    db.flush()
    ensure_invitations_for_job(db, job.id)  # candidates who now pass get their invitation
    db.commit()
    return ThresholdResult(
        job_id=job.id,
        pass_threshold=payload.pass_threshold,
        passed=sum(1 for candidate in candidates if candidate.passed_filter),
        total=len(candidates),
    )


@app.get("/jobs/{job_id}/candidates", response_model=list[CandidateDetail])
def list_candidates(job_id: int, db: Session = Depends(get_db)) -> list[CandidateDetail]:
    """All candidates for a job with their latest interview, so the UI can rebuild its state."""
    _get_job_or_404(db, job_id)
    candidates = (
        db.query(Candidate)
        .filter(Candidate.job_id == job_id)
        .order_by(Candidate.weighted_score.desc())
        .all()
    )
    return [_candidate_detail(db, candidate) for candidate in candidates]


CV_MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def _cv_file(candidate: Candidate) -> Path | None:
    """The uploaded CV on disk. Files are saved as <random>_<original name>; the content
    hash tells apart two candidates who sent a file with the same name."""
    if not candidate.filename or not UPLOAD_DIR.exists():
        return None
    suffix = f"_{candidate.filename}"
    matches = [p for p in UPLOAD_DIR.iterdir() if p.is_file() and p.name.endswith(suffix)]
    for path in matches:
        if candidate.file_hash and hashlib.sha256(path.read_bytes()).hexdigest() == candidate.file_hash:
            return path
    return matches[0] if len(matches) == 1 and not candidate.file_hash else None


@app.get("/candidates/{candidate_id}/cv/info")
def candidate_cv_info(candidate_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Whether the original CV file can be shown, plus the text the parser read from it."""
    candidate = _get_candidate_or_404(db, candidate_id)
    path = _cv_file(candidate)
    cv = _json_loads(candidate.parsed_cv_json, {})
    return {
        "filename": candidate.filename,
        "file_available": path is not None,
        "kind": Path(candidate.filename or "").suffix.lower().lstrip(".") or None,
        "text": str(cv.get("raw_text") or ""),
    }


@app.get("/candidates/{candidate_id}/cv")
def candidate_cv(candidate_id: int, download: bool = False, db: Session = Depends(get_db)) -> FileResponse:
    """The original CV file: shown in the browser (PDF) or downloaded."""
    candidate = _get_candidate_or_404(db, candidate_id)
    path = _cv_file(candidate)
    if path is None:
        raise HTTPException(status_code=404, detail="The original CV file is no longer on disk.")
    media_type = CV_MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")
    disposition = "attachment" if download or media_type != "application/pdf" else "inline"
    return FileResponse(path, media_type=media_type, filename=candidate.filename, content_disposition_type=disposition)


@app.get("/candidates/{candidate_id}", response_model=CandidateDetail)
def get_candidate(candidate_id: int, db: Session = Depends(get_db)) -> CandidateDetail:
    """One candidate's file, so it can be opened from any page."""
    candidate = db.get(Candidate, candidate_id)
    if candidate is None:
        raise HTTPException(status_code=404, detail="Candidate not found")
    return _candidate_detail(db, candidate)


@app.get("/candidates", response_model=list[CandidateDetail])
def list_all_candidates(db: Session = Depends(get_db)) -> list[CandidateDetail]:
    """Candidates of every job, for the "All jobs" view of the Candidates page."""
    candidates = db.query(Candidate).order_by(Candidate.weighted_score.desc()).all()
    return [_candidate_detail(db, candidate) for candidate in candidates]


@app.get("/jobs/{job_id}/bias-audit")
def bias_audit(job_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    _get_job_or_404(db, job_id)
    candidates = db.query(Candidate).filter(Candidate.job_id == job_id).all()
    rows = [
        {
            "name": candidate.name,
            "weighted_score": candidate.weighted_score,
            "education": _json_loads(candidate.parsed_cv_json, {}).get("education") or [],
        }
        for candidate in candidates
    ]
    return run_bias_audit(rows)


@app.get("/interview/graph")
def interview_graph() -> dict[str, Any]:
    """Structure of the LangGraph interview agent (for documentation / the UI diagram)."""
    graph = InterviewBot(client=None).graph.get_graph()
    return {
        "nodes": [node_id for node_id in graph.nodes],
        "edges": [
            {"source": edge.source, "target": edge.target, "conditional": bool(edge.conditional)}
            for edge in graph.edges
        ],
        "mermaid": graph.draw_mermaid(),
    }


@app.get("/evaluation/synthetic")
async def synthetic_evaluation(
    threshold: float = Query(default=50.0, ge=0, le=100),
) -> dict[str, Any]:
    """Precision/recall/F1 of the semantic filter on the small built-in labeled demo set."""
    return await asyncio.to_thread(evaluate_filtering_system, SYNTHETIC_TEST_SET, threshold)


@app.post("/jobs/{job_id}/candidates/upload", response_model=list[CandidateUploadResult])
async def upload_candidates(
    job_id: int,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
) -> list[CandidateUploadResult]:
    job = _get_job_or_404(db, job_id)
    results: list[CandidateUploadResult] = []
    for upload in files:
        filename, content = await _read_upload(upload)
        results.append(await ingest_cv(db, job, filename, content))
    return results


def _name_from_filename(filename: str) -> str:
    """Readable fallback name when the CV parser found none: "01_Karim_Mansour.pdf" -> "Karim Mansour"."""
    stem = re.sub(r"^[\d\s._-]+", "", Path(filename).stem)
    return re.sub(r"[_\-.]+", " ", stem).strip() or Path(filename).stem


async def ingest_cv(db: Session, job: Job, filename: str, content: bytes) -> CandidateUploadResult:
    """Parse, score and store one CV for a job (shared by uploads and sample CVs)."""
    file_hash = hashlib.sha256(content).hexdigest()
    existing = (
        db.query(Candidate)
        .filter(Candidate.job_id == job.id, Candidate.file_hash == file_hash)
        .first()
    )
    if existing:
        return _upload_result(existing, duplicate=True, reason="This exact file was already uploaded for this job.")

    path = UPLOAD_DIR / f"{uuid4().hex}_{filename}"
    path.write_bytes(content)
    try:
        parsed_cv = await asyncio.to_thread(parse_cv_file, path, groq_client)
    except CVParsingError as exc:
        path.unlink(missing_ok=True)
        detail = str(exc).replace(path.name, filename)
        raise HTTPException(status_code=422, detail=detail) from exc

    # The same person may send another file (a new CV version): one application per job.
    already = _same_person(db, job, parsed_cv)
    if already is not None:
        path.unlink(missing_ok=True)
        existing, reason = already
        return _upload_result(existing, duplicate=True, reason=reason)

    candidate = Candidate(
        job_id=job.id,
        name=parsed_cv.get("full_name") or _name_from_filename(filename),
        filename=filename,
        file_hash=file_hash,
        parsed_cv_json=_json_dumps(parsed_cv),
    )
    db.add(candidate)
    db.flush()

    parsed_cv["candidate_id"] = candidate.id
    parsed_cv["name"] = candidate.name
    score = await asyncio.to_thread(
        score_candidate,
        parsed_cv,
        _job_payload(job),
        groq_client,
        _job_threshold(job),
    )
    candidate.parsed_cv_json = _json_dumps(parsed_cv)
    candidate.similarity_score = score["similarity_score"]
    candidate.llm_score = score["llm_score"]
    candidate.weighted_score = score["weighted_score"]
    candidate.passed_filter = score["passed"]
    candidate.justification_json = _json_dumps(score["justification"])
    db.flush()
    ensure_invitation(db, candidate)  # simulated e-mail with the voice interview link
    db.commit()
    db.refresh(candidate)
    return _upload_result(candidate)


@app.get("/jobs/{job_id}/shortlist", response_model=list[ShortlistCandidate])
async def shortlist(job_id: int, db: Session = Depends(get_db)) -> list[ShortlistCandidate]:
    _get_job_or_404(db, job_id)
    candidates = (
        db.query(Candidate)
        .filter(Candidate.job_id == job_id, Candidate.passed_filter.is_(True))
        .order_by(Candidate.weighted_score.desc())
        .all()
    )
    return [
        ShortlistCandidate(
            candidate_id=candidate.id,
            name=candidate.name,
            similarity_score=candidate.similarity_score,
            llm_score=candidate.llm_score,
            weighted_score=candidate.weighted_score,
            passed_filter=candidate.passed_filter,
            llm_justification=_json_loads(candidate.justification_json, []),
        )
        for candidate in candidates
    ]


@app.get("/jobs/{job_id}/final-ranking", response_model=list[FinalRankingCandidate])
async def final_ranking(job_id: int, db: Session = Depends(get_db)) -> list[FinalRankingCandidate]:
    _get_job_or_404(db, job_id)
    candidates = db.query(Candidate).filter(Candidate.job_id == job_id).all()

    rows = [
        FinalRankingCandidate(
            candidate_id=candidate.id,
            name=candidate.name,
            cv_filter_score=round(_clamp(float(candidate.weighted_score or 0.0), 0.0, 100.0), 2),
            interview_score=round(_clamp(float(candidate.interview_score), 0.0, 100.0), 2)
            if candidate.interview_score is not None
            else None,
            final_ranking_score=round(_clamp(float(candidate.combined_final_score), 0.0, 100.0), 2)
            if candidate.combined_final_score is not None
            else None,
            status="not started" if candidate.interview_score is None else str(candidate.recommendation or "hold"),
            recommendation=candidate.recommendation,
            llm_justification=_json_loads(candidate.justification_json, []),
        )
        for candidate in candidates
    ]

    rows.sort(
        key=lambda item: (
            item.final_ranking_score is None,
            -(item.final_ranking_score or 0.0),
            -(item.cv_filter_score or 0.0),
        )
    )
    return rows


@app.post("/candidates/{candidate_id}/interview/start", response_model=InterviewStartResponse)
async def start_interview(
    candidate_id: int,
    db: Session = Depends(get_db),
) -> InterviewStartResponse:
    candidate = _get_candidate_or_404(db, candidate_id)
    bot = InterviewBot(client=groq_client)
    snapshot = await asyncio.to_thread(
        bot.start_session,
        _json_loads(candidate.parsed_cv_json, {}),
        _job_payload(candidate.job),
        candidate.id,
    )
    session_id = uuid4().hex
    record = InterviewSession(
        id=session_id,
        candidate_id=candidate.id,
        state_json=_json_dumps(bot.to_dict()),
        is_complete=bool(snapshot["complete"]),
    )
    db.add(record)
    db.commit()
    return InterviewStartResponse(session_id=session_id, first_question=snapshot["message"] or "")


@app.post(
    "/candidates/{candidate_id}/interview/{session_id}/answer",
    response_model=InterviewAnswerResponse,
)
async def answer_interview(
    candidate_id: int,
    session_id: str,
    payload: InterviewAnswer,
    db: Session = Depends(get_db),
) -> InterviewAnswerResponse:
    candidate = _get_candidate_or_404(db, candidate_id)
    session = _get_interview_or_404(db, session_id, candidate_id)
    if session.is_complete:
        raise HTTPException(status_code=409, detail="Interview is already complete")
    bot = _restore_bot(session, candidate)

    result = await asyncio.to_thread(bot.answer, payload.answer)

    session.state_json = _json_dumps(bot.to_dict())
    session.is_complete = bool(result["complete"])
    if session.is_complete and result.get("report"):
        session.final_report_json = _json_dumps(result["report"])
        _apply_interview_result(candidate, result["report"])
    db.commit()

    return InterviewAnswerResponse(
        next_question=result["next_question"],
        is_complete=session.is_complete,
        follow_up=result["follow_up"],
        message=result["message"],
        message_type=result["message_type"],
        ended_early=result["ended_early"],
        end_reason=result["end_reason"],
        progress=result["progress"],
    )


@app.get("/candidates/{candidate_id}/interview/{session_id}/report")
async def interview_report(
    candidate_id: int,
    session_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    candidate = _get_candidate_or_404(db, candidate_id)
    session = _get_interview_or_404(db, session_id, candidate.id)
    if not session.final_report_json:
        if not session.is_complete:
            raise HTTPException(status_code=409, detail="Interview is not complete yet")
    report = _json_loads(session.final_report_json, {})
    if candidate.interview_score is None and report:
        _apply_interview_result(candidate, report)
        db.commit()
    return report


@app.get("/candidates/{candidate_id}/explain")
async def explain_candidate(
    candidate_id: int,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    candidate = _get_candidate_or_404(db, candidate_id)
    payload = {
        **_json_loads(candidate.parsed_cv_json, {}),
        "candidate_id": candidate.id,
        "name": candidate.name,
        "similarity_score": candidate.similarity_score,
        "llm_score": candidate.llm_score,
        "weighted_score": candidate.weighted_score,
        "interview_score": candidate.interview_score,
        "combined_final_score": candidate.combined_final_score,
        "recommendation": candidate.recommendation,
        "llm_justification": _json_loads(candidate.justification_json, []),
    }
    return await asyncio.to_thread(
        generate_candidate_breakdown,
        payload,
        _job_payload(candidate.job),
        groq_client,
    )


async def _read_upload(upload: UploadFile) -> tuple[str, bytes]:
    filename = Path(upload.filename or "cv").name
    extension = Path(filename).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"Unsupported file type: {extension or 'none'}")
    content = await upload.read(MAX_UPLOAD_BYTES + 1)
    if not content:
        raise HTTPException(status_code=400, detail=f"Uploaded file is empty: {filename}")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"{filename} is larger than the {MAX_UPLOAD_MB:g} MB upload limit",
        )
    return filename, content


def _same_text(a: str | None, b: str | None) -> bool:
    """Equal ignoring case, accents and extra spaces ("Senior  Développeur" = "senior developpeur")."""
    def norm(value: str | None) -> str:
        decomposed = unicodedata.normalize("NFKD", value or "")
        return " ".join("".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold().split())

    return bool(norm(a)) and norm(a) == norm(b)


def _same_person(db: Session, job: Job, parsed_cv: dict[str, Any]) -> tuple[Candidate, str] | None:
    """An earlier application to this job by the same person: same e-mail, or same full name."""
    email = str(parsed_cv.get("email") or "").strip().lower()
    name = parsed_cv.get("full_name")
    for other in db.query(Candidate).filter(Candidate.job_id == job.id).all():
        other_cv = _json_loads(other.parsed_cv_json, {})
        if email and str(other_cv.get("email") or "").strip().lower() == email:
            return other, f"{other.name or 'This candidate'} already applied to this job with the same e-mail ({email})."
        if name and _same_text(other_cv.get("full_name") or other.name, name):
            return other, f"{other.name} already applied to this job."
    return None


def _upload_result(candidate: Candidate, duplicate: bool = False, reason: str | None = None) -> CandidateUploadResult:
    return CandidateUploadResult(
        candidate_id=candidate.id,
        name=candidate.name,
        score=candidate.weighted_score,
        similarity_score=candidate.similarity_score,
        llm_score=candidate.llm_score,
        weighted_score=candidate.weighted_score,
        passed_filter=candidate.passed_filter,
        llm_justification=_json_loads(candidate.justification_json, []),
        duplicate=duplicate,
        duplicate_reason=reason if duplicate else None,
    )


def _candidate_detail(db: Session, candidate: Candidate) -> CandidateDetail:
    session = (
        db.query(InterviewSession)
        .filter(InterviewSession.candidate_id == candidate.id)
        .order_by(InterviewSession.created_at.desc())
        .first()
    )
    messages: list[dict[str, str]] = []
    report = None
    progress = None
    invitation = db.query(Invitation).filter(Invitation.candidate_id == candidate.id).first()
    if session is not None:
        state = _json_loads(session.state_json, {})
        if "transcript" not in state:
            state = convert_legacy_state(state)
        messages = [
            {"role": m["role"], "content": m["content"], "kind": m.get("kind") or ""}
            for m in state.get("transcript", [])
        ]
        progress = {
            "question_number": int(state.get("question_index") or 0) + 1,
            "questions_planned": len(state.get("planned_questions") or []),
            "answers_scored": len(state.get("turns") or []),
        }
        report = _json_loads(session.final_report_json, None)

    return CandidateDetail(
        candidate_id=candidate.id,
        job_id=candidate.job_id,
        job_title=candidate.job.title if candidate.job else None,
        name=candidate.name,
        filename=candidate.filename,
        similarity_score=candidate.similarity_score or 0.0,
        llm_score=candidate.llm_score or 0.0,
        weighted_score=candidate.weighted_score or 0.0,
        passed_filter=bool(candidate.passed_filter),
        interview_score=candidate.interview_score,
        final_ranking_score=candidate.combined_final_score,
        recommendation=candidate.recommendation,
        status="not started"
        if candidate.interview_score is None
        else str(candidate.recommendation or "hold"),
        llm_justification=_json_loads(candidate.justification_json, []),
        education=_json_loads(candidate.parsed_cv_json, {}).get("education") or [],
        interview_session_id=session.id if session else None,
        interview_complete=bool(session.is_complete) if session else False,
        interview_messages=messages,
        interview_report=report,
        interview_progress=progress,
        invitation_status=invitation.status if invitation else None,
        profile=_profile(_json_loads(candidate.parsed_cv_json, {})),
        interview_via_invitation=bool(invitation and session and invitation.session_id == session.id),
        awaiting_decision=bool(session and session.is_complete) and candidate.human_decision is None,
        human_decision=candidate.human_decision,
        human_reason=candidate.human_reason,
        decided_at=candidate.decided_at,
        ai_overridden=candidate.human_decision is not None and candidate.human_decision != candidate.recommendation,
    )


def _profile(cv: dict[str, Any]) -> dict[str, Any]:
    """CV highlights shown in the recruiter app (never the raw text)."""
    return {
        "email": cv.get("email"),
        "phone": cv.get("phone"),
        "skills": (cv.get("skills") or [])[:20],
        "languages": cv.get("languages") or [],
        "certifications": cv.get("certifications") or [],
        "experience": [
            {k: item.get(k) for k in ("title", "company", "duration_months")}
            for item in (cv.get("experience") or [])[:6]
            if isinstance(item, dict)
        ],
    }


def _get_job_or_404(db: Session, job_id: int) -> Job:
    job = db.get(Job, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


def _get_candidate_or_404(db: Session, candidate_id: int) -> Candidate:
    candidate = db.get(Candidate, candidate_id)
    if not candidate:
        raise HTTPException(status_code=404, detail="Candidate not found")
    return candidate


def _get_interview_or_404(db: Session, session_id: str, candidate_id: int) -> InterviewSession:
    session = db.get(InterviewSession, session_id)
    if not session or session.candidate_id != candidate_id:
        raise HTTPException(status_code=404, detail="Interview session not found")
    return session


# Registered last so /interview/{token} cannot shadow routes such as /interview/graph.
app.include_router(voice_router)
app.include_router(benchmark_router)
app.include_router(fairness_router)
app.include_router(assistant_router)


# --- Sample data (fictional jobs and CVs in samples/) -------------------------------------


@app.get("/samples")
def samples() -> dict[str, Any]:
    """Sample jobs and CVs for testing; the UI creates a job and uploads CVs from here."""
    return {
        "jobs": load_sample_jobs(),
        "cvs": [{"file": path.name, "bytes": path.stat().st_size} for path in list_sample_cvs()],
    }


@app.post("/jobs/{job_id}/samples/{filename}", response_model=CandidateUploadResult)
async def upload_sample_cv(job_id: int, filename: str, db: Session = Depends(get_db)) -> CandidateUploadResult:
    """Parse and score one sample CV for a job (the browser cannot read files on the server)."""
    job = _get_job_or_404(db, job_id)
    path = next((p for p in list_sample_cvs() if p.name == filename), None)
    if path is None or path.suffix.lower() not in MIME_TYPES:
        raise HTTPException(status_code=404, detail="Sample CV not found")
    return await ingest_cv(db, job, path.name, path.read_bytes())


@app.get("/candidates/{candidate_id}/breakdown")
def candidate_breakdown(candidate_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Five-axis 0-10 breakdown computed from the scores (instant, no LLM call)."""
    candidate = _get_candidate_or_404(db, candidate_id)
    session = (
        db.query(InterviewSession)
        .filter(InterviewSession.candidate_id == candidate.id, InterviewSession.final_report_json.isnot(None))
        .order_by(InterviewSession.created_at.desc())
        .first()
    )
    return heuristic_candidate_breakdown(
        {
            "weighted_score": candidate.weighted_score,
            "llm_score": candidate.llm_score,
            "similarity_score": candidate.similarity_score,
            "interview_report": _json_loads(session.final_report_json, {}) if session else {},
        }
    )


# --- The web app (React, built into src/web/dist; source in frontend/) --------------------

WEB_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"
_NOT_BUILT = (
    "<!doctype html><title>Recruitment desk</title><p style='font-family:sans-serif;padding:2rem'>"
    "The web app is not built. Run <code>npm install</code> and <code>npm run build</code> in "
    "<code>frontend/</code>. The API is available at <a href='/docs'>/docs</a>.</p>"
)


@app.get("/", include_in_schema=False)
def recruiter_app():
    index = WEB_DIST / "index.html"
    return FileResponse(index) if index.exists() else HTMLResponse(_NOT_BUILT)


if (WEB_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")


@app.post("/candidates/{candidate_id}/decision", response_model=CandidateDetail)
def decide_candidate(candidate_id: int, payload: DecisionRequest, db: Session = Depends(get_db)) -> CandidateDetail:
    """Record the recruiter's final decision after the interview. Overriding the AI needs a reason."""
    candidate = db.get(Candidate, candidate_id)
    if candidate is None:
        raise HTTPException(status_code=404, detail="Candidate not found")
    finished = (
        db.query(InterviewSession)
        .filter(InterviewSession.candidate_id == candidate_id, InterviewSession.is_complete.is_(True))
        .first()
    )
    if finished is None:
        raise HTTPException(status_code=409, detail="Decide after the interview is finished.")
    reason = payload.reason.strip()
    if payload.decision != candidate.recommendation and len(reason) < 5:
        raise HTTPException(
            status_code=422,
            detail="You are changing the AI's suggestion: write a short reason so the decision can be explained later.",
        )
    candidate.human_decision = payload.decision
    candidate.human_reason = reason or None
    candidate.decided_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    return _candidate_detail(db, candidate)


@app.delete("/candidates/{candidate_id}/decision", response_model=CandidateDetail)
def reopen_decision(candidate_id: int, db: Session = Depends(get_db)) -> CandidateDetail:
    """Undo the recruiter's decision; the candidate waits for a decision again."""
    candidate = db.get(Candidate, candidate_id)
    if candidate is None:
        raise HTTPException(status_code=404, detail="Candidate not found")
    candidate.human_decision = candidate.human_reason = candidate.decided_at = None
    db.commit()
    return _candidate_detail(db, candidate)


class DecisionRow(BaseModel):
    candidate_id: int
    name: str | None
    filename: str
    job_id: int
    job_title: str
    decision: str | None  # None: interview finished, waiting for the recruiter
    reason: str | None
    decided_at: datetime | None
    ai_suggestion: str | None
    ai_overridden: bool
    cv_score: float
    interview_score: float | None
    final_score: float | None
    cheating_suspected: bool
    interview_finished_at: datetime | None


@app.get("/decisions", response_model=list[DecisionRow])
def list_decisions(db: Session = Depends(get_db)) -> list[DecisionRow]:
    """Final decisions across all jobs, plus finished interviews still waiting for one."""
    finished = {
        s.candidate_id: s
        for s in db.query(InterviewSession).filter(InterviewSession.is_complete.is_(True)).order_by(InterviewSession.updated_at)
    }
    rows: list[DecisionRow] = []
    query = db.query(Candidate, Job).join(Job, Candidate.job_id == Job.id)
    for candidate, job in query.all():
        session = finished.get(candidate.id)
        if candidate.human_decision is None and session is None:
            continue
        report = _json_loads(session.final_report_json, {}) if session else {}
        rows.append(
            DecisionRow(
                candidate_id=candidate.id,
                name=candidate.name,
                filename=candidate.filename,
                job_id=job.id,
                job_title=job.title,
                decision=candidate.human_decision,
                reason=candidate.human_reason,
                decided_at=candidate.decided_at,
                ai_suggestion=candidate.recommendation,
                ai_overridden=candidate.human_decision is not None and candidate.human_decision != candidate.recommendation,
                cv_score=candidate.weighted_score or 0.0,
                interview_score=candidate.interview_score,
                final_score=candidate.combined_final_score,
                cheating_suspected=bool((report or {}).get("cheating_suspected")),
                interview_finished_at=session.updated_at if session else None,
            )
        )
    # Most recent decisions first; candidates still waiting come first of all.
    epoch = datetime(1970, 1, 1)
    rows.sort(key=lambda r: (r.decision is not None, -((r.decided_at or r.interview_finished_at or epoch) - epoch).total_seconds()))
    return rows
