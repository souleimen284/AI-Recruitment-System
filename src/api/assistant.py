"""Recruiter assistant endpoints: ask questions about the hiring data in plain language."""

from __future__ import annotations

import json
from typing import Any, Iterator, Literal

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from src.api import common
from src.api.db import SessionLocal
from src.assistant.agent import MAX_TOOL_CALLS, RecruiterAssistant
from src.assistant.tools import TOOLS

router = APIRouter(prefix="/assistant", tags=["assistant"])


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    history: list[ChatTurn] = Field(default_factory=list, max_length=20)


@router.get("")
def assistant_status() -> dict[str, Any]:
    return {
        "llm_configured": bool(getattr(common.groq_client, "available", True)),
        "tools": [{"name": name, "description": spec["description"]} for name, spec in TOOLS.items()],
        "max_tool_calls": MAX_TOOL_CALLS,
    }


@router.post("/chat")
def chat(request: ChatRequest) -> StreamingResponse:
    """Streams newline-delimited JSON events: step_started, step, then answer or error."""

    def events() -> Iterator[str]:
        db = SessionLocal()
        try:
            assistant = RecruiterAssistant(db, client=common.groq_client)
            history = [turn.model_dump() for turn in request.history]
            for event in assistant.stream(request.question, history):
                yield json.dumps(event, ensure_ascii=False, default=str) + "\n"
        finally:
            db.close()

    return StreamingResponse(events(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
