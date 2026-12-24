"""Fairness test endpoints: score identical CVs that differ only in name, gender or age."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from src.api import common
from src.config import BLIND_SCREENING
from src.evaluation import fairness_test as fairness

router = APIRouter(prefix="/evaluation/fairness", tags=["evaluation"])


class StartRequest(BaseModel):
    blind: bool = False  # score with blind screening (name, contact, birth date hidden)


@router.get("")
def fairness_status() -> dict[str, Any]:
    results = fairness.load_results()
    return {
        "status": fairness.fairness_job.status,
        "llm_configured": bool(getattr(common.groq_client, "available", True)),
        "blind_screening_on": BLIND_SCREENING,
        "calls": len(fairness.plan()),
        "latest": {k: v for k, v in results[0].items() if k != "rows"} if results else None,
        "history": [
            {k: r.get(k) for k in ("id", "started_at", "blind", "noise", "tolerance")}
            | {"verdicts": {d["key"]: d["verdict"] for d in r.get("dimensions", [])},
               "gaps": {d["key"]: d["systematic_gap"] for d in r.get("dimensions", [])}}
            for r in results
        ],
    }


@router.post("", status_code=202)
def start_fairness_test(payload: StartRequest) -> dict[str, Any]:
    if not getattr(common.groq_client, "available", True):
        raise HTTPException(status_code=503, detail="The fairness test needs the AI: set GROQ_API_KEY in .env.")
    if not fairness.fairness_job.start(payload.blind, client=common.groq_client):
        raise HTTPException(status_code=409, detail="A fairness test is already running.")
    return fairness.fairness_job.status


@router.get("/{run_id}")
def fairness_result(run_id: str) -> dict[str, Any]:
    for result in fairness.load_results():
        if result.get("id") == run_id:
            return result
    raise HTTPException(status_code=404, detail="Fairness test run not found")
