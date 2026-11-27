"""Central settings for the main backend (src/). Values come from .env when set."""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def _env(name: str, default: str) -> str:
    value = os.getenv(name)
    return value.strip() if value and value.strip() else default


def _env_float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


GROQ_API_KEY = _env("GROQ_API_KEY", "")
OPENROUTER_API_KEY = _env("OPENROUTER_API_KEY", "")
GROQ_MODEL = _env("GROQ_MODEL", "llama-3.3-70b-versatile")
OPENROUTER_MODEL = _env("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free")
EMBEDDING_MODEL = _env("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")

# API_DATABASE_URL is separate from DATABASE_URL, which the legacy backend uses.
API_DATABASE_URL = _env("API_DATABASE_URL", "sqlite:///./data/recruitment_api.db")
UPLOAD_DIR = Path(_env("UPLOAD_DIR", "./data/uploads"))

# Default CV-filter pass mark (0-100). Each job can override it.
PASS_THRESHOLD = _env_float("PASS_THRESHOLD", 60.0)
MAX_UPLOAD_MB = _env_float("MAX_UPLOAD_MB", 10.0)
# Maximum follow-up questions the interview bot may add to one interview.
MAX_FOLLOW_UPS = _env_int("MAX_FOLLOW_UPS", 2)
# Characters of CV text sent to the LLM (keeps requests inside free-tier limits).
MAX_CV_CHARS_FOR_LLM = _env_int("MAX_CV_CHARS_FOR_LLM", 12000)

CORS_ORIGINS = [
    origin.strip()
    for origin in _env("CORS_ORIGINS", "http://localhost:8501,http://127.0.0.1:8501").split(",")
    if origin.strip()
]
