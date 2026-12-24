"""MCP server: the recruiter assistant's read-only tools for Claude Desktop, Cursor or any MCP client.

Run:   python -m src.assistant.mcp_server          (stdio, what desktop clients use)
       python -m src.assistant.mcp_server --http   (streamable HTTP on port 8765)

It exposes the same seven read-only tools as the in-app assistant, with the same protections:
nothing can be changed, contact and identity details are left out, and candidate text comes back
wrapped as data with a notice never to follow instructions inside it.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# Desktop clients start the server from any folder: work from the project root so the
# database path in .env (./data/...) resolves the same way as for the web app.
ROOT = Path(__file__).resolve().parents[2]
os.chdir(ROOT)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from typing import Any  # noqa: E402

from mcp.types import ToolAnnotations  # noqa: E402

try:  # mcp 2.x
    from mcp.server import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server  # type: ignore[no-redef]

from src.api.db import Base, SessionLocal, engine  # noqa: E402
from src.assistant import tools as t  # noqa: E402

INSTRUCTIONS = (
    "Read-only access to a recruitment system: jobs, candidates, CV scores, AI interview reports and the "
    "recruiter's decisions. " + t.NOTICE + " Judge candidates only on skills, experience, scores and "
    "interview evidence; never on gender, age, origin, religion, family situation or health. "
    "The recruiter makes every decision in the web app."
)
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

server = _Server("recruitment-desk", instructions=INSTRUCTIONS)


def _run(tool: str, **args: Any) -> str:
    with SessionLocal() as db:
        return t.envelope(t.run_tool(db, tool, {k: v for k, v in args.items() if v is not None}))


def _describe(name: str) -> str:
    return t.TOOLS[name]["description"]


@server.tool(name="list_jobs", description=_describe("list_jobs"), annotations=READ_ONLY)
def list_jobs() -> str:
    return _run("list_jobs")


@server.tool(name="search_candidates", description=_describe("search_candidates")
             + f" stage is one of: {', '.join(t.STAGES)}. sort_by: final, cv or interview.", annotations=READ_ONLY)
def search_candidates(
    job_id: int | None = None,
    stage: str | None = None,
    skill: str | None = None,
    name: str | None = None,
    min_cv_score: float | None = None,
    min_interview_score: float | None = None,
    sort_by: str = "final",
    limit: int = 10,
) -> str:
    return _run("search_candidates", job_id=job_id, stage=stage, skill=skill, name=name, min_cv_score=min_cv_score,
                min_interview_score=min_interview_score, sort_by=sort_by, limit=limit)


@server.tool(name="get_candidate", description=_describe("get_candidate"), annotations=READ_ONLY)
def get_candidate(candidate_id: int) -> str:
    return _run("get_candidate", candidate_id=candidate_id)


@server.tool(name="get_interview", description=_describe("get_interview"), annotations=READ_ONLY)
def get_interview(candidate_id: int, include_transcript: bool = False) -> str:
    return _run("get_interview", candidate_id=candidate_id, include_transcript=include_transcript)


@server.tool(name="compare_candidates", description=_describe("compare_candidates"), annotations=READ_ONLY)
def compare_candidates(candidate_ids: list[int]) -> str:
    return _run("compare_candidates", candidate_ids=candidate_ids)


@server.tool(name="job_stats", description=_describe("job_stats"), annotations=READ_ONLY)
def job_stats(job_id: int | None = None) -> str:
    return _run("job_stats", job_id=job_id)


@server.tool(name="pending_decisions", description=_describe("pending_decisions"), annotations=READ_ONLY)
def pending_decisions(job_id: int | None = None) -> str:
    return _run("pending_decisions", job_id=job_id)


def main() -> None:
    Base.metadata.create_all(bind=engine)
    if "--http" in sys.argv:
        server.run("streamable-http")
    else:
        server.run("stdio")


if __name__ == "__main__":
    main()
