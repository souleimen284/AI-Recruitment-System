"""Sample jobs and CVs shipped in samples/ for testing the app (all people are fictional)."""

import json
from pathlib import Path
from typing import Any

from src.config import PROJECT_ROOT

SAMPLES_DIR = PROJECT_ROOT / "samples"
SAMPLE_CV_DIR = SAMPLES_DIR / "cvs"
MIME_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def load_sample_jobs() -> list[dict[str, Any]]:
    path = SAMPLES_DIR / "jobs.json"
    if not path.exists():
        return []
    try:
        jobs = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return [job for job in jobs if isinstance(job, dict) and job.get("title")]


def list_sample_cvs() -> list[Path]:
    if not SAMPLE_CV_DIR.exists():
        return []
    return sorted(path for path in SAMPLE_CV_DIR.iterdir() if path.suffix.lower() in MIME_TYPES)


def sample_job_for_title(title: str) -> dict[str, Any] | None:
    """The sample job a job was created from (matched by title), if any."""
    wanted = (title or "").strip().lower()
    return next((job for job in load_sample_jobs() if job["title"].strip().lower() == wanted), None)
