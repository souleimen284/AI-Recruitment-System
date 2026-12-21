"""Interviewer test endpoints: start a run of simulated interviews and read the results."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from src.api import common
from src.evaluation import interview_benchmark as bench

router = APIRouter(prefix="/evaluation/interviewer", tags=["evaluation"])


class StartRequest(BaseModel):
    quick: bool = False  # 6 candidates instead of 12
    repeats: int = Field(default=1, ge=1, le=3)  # >1 measures stability


def _overview(result: dict[str, Any]) -> dict[str, Any]:
    return {
        key: result.get(key)
        for key in ("id", "started_at", "finished_at", "model", "repeats", "personas", "metrics")
    }


@router.get("")
def interviewer_test_status() -> dict[str, Any]:
    """Progress of a running test, the candidates used, the latest result and earlier runs."""
    results = bench.load_results()
    latest = results[0] if results else None
    if latest:
        latest = {k: v for k, v in latest.items() if k != "runs"}  # transcripts: see /{run_id}
    return {
        "status": bench.benchmark_job.status,
        "llm_configured": bool(getattr(common.groq_client, "available", True)),
        "personas": bench.persona_catalogue(),
        "latest": latest,
        "history": [_overview(r) for r in results],
    }


@router.post("", status_code=202)
def start_interviewer_test(payload: StartRequest) -> dict[str, Any]:
    if not getattr(common.groq_client, "available", True):
        raise HTTPException(status_code=503, detail="The interviewer test needs the AI: set GROQ_API_KEY in .env.")
    personas = bench.QUICK if payload.quick else [p.id for p in bench.PERSONAS]
    if not bench.benchmark_job.start(personas, payload.repeats, client=common.groq_client):
        raise HTTPException(status_code=409, detail="A test is already running.")
    return bench.benchmark_job.status


@router.get("/{run_id}")
def interviewer_test_result(run_id: str) -> dict[str, Any]:
    """A saved run with every transcript."""
    for result in bench.load_results():
        if result.get("id") == run_id:
            return result
    raise HTTPException(status_code=404, detail="Test run not found")
