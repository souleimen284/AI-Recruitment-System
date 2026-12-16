"""Helpers shared by the HTTP API and the WebSocket voice interview."""

import json
from typing import Any

from src.api.db import Candidate, InterviewSession, Job
from src.chatbot.interview_bot import InterviewBot
from src.config import PASS_THRESHOLD
from src.llm import groq_client


def _restore_bot(session: InterviewSession, candidate: Candidate) -> InterviewBot:
    """Rebuild the interview agent from the state saved in the database."""
    return InterviewBot.from_dict(
        _json_loads(session.state_json, {}),
        client=groq_client,
        candidate_cv=_json_loads(candidate.parsed_cv_json, {}),
        job_description=_job_payload(candidate.job),
    )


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
