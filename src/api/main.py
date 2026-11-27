import asyncio
import hashlib
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Generator
from uuid import uuid4

from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, create_engine, func, inspect, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

from src.chatbot.interview_bot import InterviewBot, InterviewState
from src.config import (
    API_DATABASE_URL,
    CORS_ORIGINS,
    MAX_UPLOAD_MB,
    PASS_THRESHOLD,
    UPLOAD_DIR,
)
from src.evaluation.explainer import (
    SYNTHETIC_TEST_SET,
    evaluate_filtering_system,
    generate_candidate_breakdown,
    run_bias_audit,
)
from src.llm import groq_client
from src.parsers.cv_parser import CVParsingError, parse_cv_file
from src.scoring.scorer import score_candidate


logger = logging.getLogger(__name__)
DATABASE_URL = API_DATABASE_URL
ALLOWED_EXTENSIONS = {".pdf", ".docx"}
MAX_UPLOAD_BYTES = int(MAX_UPLOAD_MB * 1024 * 1024)


class Base(DeclarativeBase):
    pass


class Job(Base):
    __tablename__ = "api_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    title: Mapped[str] = mapped_column(String(240))
    description: Mapped[str] = mapped_column(Text)
    requirements_json: Mapped[str] = mapped_column(Text, default="{}")
    pass_threshold: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    candidates: Mapped[list["Candidate"]] = relationship(back_populates="job")


class Candidate(Base):
    __tablename__ = "api_candidates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("api_jobs.id"), index=True)
    name: Mapped[str] = mapped_column(String(240))
    filename: Mapped[str] = mapped_column(String(500))
    file_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True, default=None)
    parsed_cv_json: Mapped[str] = mapped_column(Text)
    similarity_score: Mapped[float] = mapped_column(Float, default=0.0)
    llm_score: Mapped[float] = mapped_column(Float, default=0.0)
    weighted_score: Mapped[float] = mapped_column(Float, default=0.0)
    passed_filter: Mapped[bool] = mapped_column(Boolean, default=False)
    interview_score: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    combined_final_score: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    recommendation: Mapped[str | None] = mapped_column(String(20), nullable=True, default=None)
    justification_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    job: Mapped["Job"] = relationship(back_populates="candidates")
    interview_sessions: Mapped[list["InterviewSession"]] = relationship(back_populates="candidate")


class InterviewSession(Base):
    __tablename__ = "api_interview_sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, index=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("api_candidates.id"), index=True)
    state_json: Mapped[str] = mapped_column(Text)
    final_report_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_complete: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    candidate: Mapped["Candidate"] = relationship(back_populates="interview_sessions")


if DATABASE_URL.startswith("sqlite:///"):
    _db_path = DATABASE_URL.replace("sqlite:///", "", 1)
    if _db_path and _db_path != ":memory:":
        Path(_db_path).parent.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)
    _ensure_new_columns()
    if not groq_client.available:
        logger.warning("No LLM API key configured: heuristic fallbacks will be used.")
    yield


app = FastAPI(
    title="Recruitment Filtering API",
    description="CV parsing, candidate scoring, shortlist ranking, and chatbot interviews.",
    version="0.2.0",
    lifespan=lifespan,
)
# Streamlit calls the API from its server process, so CORS only matters for browser
# clients. Wildcard origins + credentials is unsafe, so origins are listed explicitly.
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


class CandidateDetail(BaseModel):
    candidate_id: int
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


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@app.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "llm_configured": groq_client.available}


@app.post("/jobs", response_model=JobCreated)
async def create_job(payload: JobCreate, db: Session = Depends(get_db)) -> JobCreated:
    job = Job(
        title=payload.title,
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
        file_hash = hashlib.sha256(content).hexdigest()

        existing = (
            db.query(Candidate)
            .filter(Candidate.job_id == job.id, Candidate.file_hash == file_hash)
            .first()
        )
        if existing:
            results.append(_upload_result(existing, duplicate=True))
            continue

        path = UPLOAD_DIR / f"{uuid4().hex}_{filename}"
        path.write_bytes(content)
        try:
            parsed_cv = await asyncio.to_thread(parse_cv_file, path, groq_client)
        except CVParsingError as exc:
            path.unlink(missing_ok=True)
            detail = str(exc).replace(path.name, filename)
            raise HTTPException(status_code=422, detail=detail) from exc

        candidate = Candidate(
            job_id=job.id,
            name=parsed_cv.get("full_name") or Path(filename).stem,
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
        db.commit()
        db.refresh(candidate)
        results.append(_upload_result(candidate))

    return results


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
        state_json=_json_dumps(_state_to_dict(bot.state)),
        is_complete=bool(snapshot["complete"]),
    )
    db.add(record)
    db.commit()
    first_question = snapshot["next_question"]
    return InterviewStartResponse(session_id=session_id, first_question=first_question)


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

    before_index = bot.state.question_index if bot.state else 0
    result = await asyncio.to_thread(bot.answer, payload.answer)
    follow_up = _follow_up_question(bot, before_index)

    session.state_json = _json_dumps(_state_to_dict(bot.state))
    session.is_complete = bool(result.get("recommendation") or result.get("complete"))
    if session.is_complete:
        session.final_report_json = _json_dumps(result)
        _apply_interview_result(candidate, result)
    db.commit()

    return InterviewAnswerResponse(
        next_question=None if session.is_complete else result.get("next_question"),
        is_complete=session.is_complete,
        follow_up=follow_up,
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


NEW_COLUMNS = {
    "api_candidates": {
        "interview_score": "FLOAT",
        "combined_final_score": "FLOAT",
        "recommendation": "VARCHAR(20)",
        "file_hash": "VARCHAR(64)",
    },
    "api_jobs": {
        "pass_threshold": "FLOAT",
    },
}


def _ensure_new_columns() -> None:
    """Add columns introduced after the database was first created (SQLite has no auto-migrate)."""
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    with engine.begin() as connection:
        for table, columns in NEW_COLUMNS.items():
            if table not in tables:
                continue
            existing = {column["name"] for column in inspector.get_columns(table)}
            for column_name, column_type in columns.items():
                if column_name not in existing:
                    connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {column_name} {column_type}"))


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


def _upload_result(candidate: Candidate, duplicate: bool = False) -> CandidateUploadResult:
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
    if session is not None:
        state = _json_loads(session.state_json, {})
        questions = state.get("questions_asked") or []
        answers = state.get("answers_given") or []
        for index, question in enumerate(questions):
            messages.append({"role": "assistant", "content": question})
            if index < len(answers):
                messages.append({"role": "user", "content": answers[index]})
        report = _json_loads(session.final_report_json, None)

    return CandidateDetail(
        candidate_id=candidate.id,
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
    )


def _restore_bot(session: InterviewSession, candidate: Candidate) -> InterviewBot:
    state_data = _json_loads(session.state_json, {})
    bot = InterviewBot(client=groq_client)
    bot.state = InterviewState(
        candidate_id=state_data.get("candidate_id"),
        candidate_cv=state_data.get("candidate_cv") or _json_loads(candidate.parsed_cv_json, {}),
        job_description=state_data.get("job_description") or _job_payload(candidate.job),
        planned_questions=state_data.get("planned_questions") or [],
        question_index=int(state_data.get("question_index") or 0),
        questions_asked=state_data.get("questions_asked") or [],
        answers_given=state_data.get("answers_given") or [],
        per_question_scores=state_data.get("per_question_scores") or [],
        complete=bool(state_data.get("complete")),
    )
    return bot


def _state_to_dict(state: InterviewState | None) -> dict[str, Any]:
    if state is None:
        return {}
    return {
        "candidate_id": state.candidate_id,
        "candidate_cv": state.candidate_cv,
        "job_description": state.job_description,
        "planned_questions": state.planned_questions,
        "question_index": state.question_index,
        "questions_asked": state.questions_asked,
        "answers_given": state.answers_given,
        "per_question_scores": state.per_question_scores,
        "complete": state.complete,
    }


def _follow_up_question(bot: InterviewBot, before_index: int) -> str | None:
    state = bot.state
    if state is None:
        return None
    next_index = before_index + 1
    if next_index >= len(state.planned_questions):
        return None
    next_question = state.planned_questions[next_index]
    if next_question.get("type") == "follow_up":
        return next_question.get("question")
    return None


def _apply_interview_result(candidate: Candidate, report: dict[str, Any]) -> None:
    interview_score = float(report.get("interview_score", report.get("final_chat_score", 0)) or 0)
    if 0.0 <= interview_score <= 1.0:
        interview_score *= 100.0
    interview_score = round(_clamp(interview_score, 0.0, 100.0), 2)

    cv_filter_score = round(_clamp(float(candidate.weighted_score or 0), 0.0, 100.0), 2)

    candidate.interview_score = interview_score
    candidate.combined_final_score = round((0.4 * cv_filter_score) + (0.6 * interview_score), 2)
    recommendation = str(report.get("recommendation") or "").lower().strip()
    if recommendation not in {"advance", "hold", "reject"}:
        recommendation = _recommendation_from_interview_score(interview_score)
    candidate.recommendation = recommendation


def _recommendation_from_interview_score(interview_score: float) -> str:
    if interview_score >= 80:
        return "advance"
    if interview_score >= 60:
        return "hold"
    return "reject"


def _job_threshold(job: Job) -> float:
    return float(job.pass_threshold) if job.pass_threshold is not None else PASS_THRESHOLD


def _clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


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


def _job_payload(job: Job) -> dict[str, Any]:
    return {
        "title": job.title,
        "description": job.description,
        "requirements": _json_loads(job.requirements_json, {}),
    }


def _json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _json_loads(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default
