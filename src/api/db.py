"""Database models, engine and session for the main backend."""

from datetime import datetime
from pathlib import Path
from typing import Generator

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, create_engine, func, inspect, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

from src.config import API_DATABASE_URL, UPLOAD_DIR

DATABASE_URL = API_DATABASE_URL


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
    # The recruiter's final decision. The AI's suggestion stays in `recommendation`.
    human_decision: Mapped[str | None] = mapped_column(String(20), nullable=True, default=None)
    human_reason: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)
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


class Invitation(Base):
    """Simulated e-mail invitation to the voice interview, sent when a CV passes the filter."""

    __tablename__ = "api_invitations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("api_candidates.id"), unique=True, index=True)
    token: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    email_to: Mapped[str] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    # sent -> opened -> in_progress -> completed
    status: Mapped[str] = mapped_column(String(20), default="sent")
    session_id: Mapped[str | None] = mapped_column(String(64), nullable=True, default=None)
    # When the candidate agreed to be recorded (camera + microphone) and monitored.
    consent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    opened_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)

    candidate: Mapped["Candidate"] = relationship()


class ProctorEvent(Base):
    """Integrity signal from the candidate page (tab switch, no face, ...). Reviewed by a human."""

    __tablename__ = "api_proctor_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    invitation_id: Mapped[int] = mapped_column(ForeignKey("api_invitations.id"), index=True)
    event: Mapped[str] = mapped_column(String(40))
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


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


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


NEW_COLUMNS = {
    "api_candidates": {
        "interview_score": "FLOAT",
        "combined_final_score": "FLOAT",
        "recommendation": "VARCHAR(20)",
        "file_hash": "VARCHAR(64)",
        "human_decision": "VARCHAR(20)",
        "human_reason": "TEXT",
        "decided_at": "DATETIME",
    },
    "api_jobs": {
        "pass_threshold": "FLOAT",
    },
    "api_invitations": {
        "consent_at": "DATETIME",
    },
}


def ensure_new_columns() -> None:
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
