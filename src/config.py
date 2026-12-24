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
# llama-3.3-70b-versatile was shut down by Groq on 2026-08-16; gpt-oss-120b is its recommended replacement.
GROQ_MODEL = _env("GROQ_MODEL", "openai/gpt-oss-120b")
# Reasoning models (gpt-oss): how hard to think before answering (low | medium | high).
LLM_REASONING_EFFORT = _env("LLM_REASONING_EFFORT", "low")
# When the provider says "rate limit, try again in Ns", wait up to this many seconds in total per request.
LLM_MAX_RATE_LIMIT_WAIT = _env_float("LLM_MAX_RATE_LIMIT_WAIT", 60.0)
OPENROUTER_MODEL = _env("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free")
EMBEDDING_MODEL = _env("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")

API_DATABASE_URL = _env("API_DATABASE_URL", "sqlite:///./data/recruitment_api.db")
UPLOAD_DIR = Path(_env("UPLOAD_DIR", "./data/uploads"))

# Default CV-filter pass mark (0-100). Each job can override it.
PASS_THRESHOLD = _env_float("PASS_THRESHOLD", 60.0)
MAX_UPLOAD_MB = _env_float("MAX_UPLOAD_MB", 10.0)
# Maximum follow-up questions the interview bot may add to one interview.
MAX_FOLLOW_UPS = _env_int("MAX_FOLLOW_UPS", 2)
# --- Interview agent (LangGraph) policy -------------------------------------------
# The agent may stop an interview early once at least this many answers were scored...
INTERVIEW_MIN_ANSWERS_BEFORE_STOP = _env_int("INTERVIEW_MIN_ANSWERS_BEFORE_STOP", 3)
# ...and the average answer score (0-10) is below this value.
INTERVIEW_EARLY_STOP_AVG = _env_float("INTERVIEW_EARLY_STOP_AVG", 3.5)
# An answer scoring at or below this (0-10) is "very weak"...
INTERVIEW_LOW_SCORE = _env_float("INTERVIEW_LOW_SCORE", 2.0)
# ...and this many very weak answers in a row also stops the interview.
INTERVIEW_MAX_CONSECUTIVE_LOW = _env_int("INTERVIEW_MAX_CONSECUTIVE_LOW", 3)
# Off-topic or empty answers allowed before the interview is stopped.
INTERVIEW_MAX_NON_ANSWERS = _env_int("INTERVIEW_MAX_NON_ANSWERS", 3)
# Times the agent will rephrase / redirect the same question.
INTERVIEW_MAX_CLARIFICATIONS = _env_int("INTERVIEW_MAX_CLARIFICATIONS", 1)
# Hard cap on candidate messages in one interview (safety net).
INTERVIEW_MAX_TURNS = _env_int("INTERVIEW_MAX_TURNS", 20)

# Characters of CV text sent to the LLM (keeps requests inside free-tier limits).
MAX_CV_CHARS_FOR_LLM = _env_int("MAX_CV_CHARS_FOR_LLM", 12000)

# --- Voice interview ----------------------------------------------------------------
# Speech-to-text model on Groq (OpenAI Whisper).
WHISPER_MODEL = _env("WHISPER_MODEL", "whisper-large-v3-turbo")
# Address candidates use to open their interview link (nginx in front of the app).
PUBLIC_BASE_URL = _env("PUBLIC_BASE_URL", "http://localhost:8080")
# Largest audio answer accepted over the WebSocket.
MAX_AUDIO_MB = _env_float("MAX_AUDIO_MB", 15.0)

# AI interviewer voice: "piper" (free, runs locally), "groq" (Orpheus, en/ar, tight free quota)
# or "browser" (the browser's built-in voice). Piper falls back to the browser voice on error.
TTS_ENGINE = _env("TTS_ENGINE", "piper").lower()
PIPER_VOICES = {
    "en": _env("PIPER_VOICE_EN", "en_US-lessac-medium"),
    "fr": _env("PIPER_VOICE_FR", "fr_FR-siwis-medium"),
    "ar": _env("PIPER_VOICE_AR", "ar_JO-kareem-medium"),
}
GROQ_TTS_VOICES = {"en": ("canopylabs/orpheus-v1-english", "troy"), "ar": ("canopylabs/orpheus-arabic-saudi", "abdullah")}
VOICES_DIR = Path(_env("VOICES_DIR", "./data/voices"))
TTS_CACHE_DIR = Path(_env("TTS_CACHE_DIR", "./data/tts_cache"))

# Turn-taking on the candidate page: silence (ms) that ends the candidate's turn,
# then seconds of silence before a gentle nudge, and before the question counts as unanswered.
TURN_END_SILENCE_MS = _env_int("TURN_END_SILENCE_MS", 1800)
NUDGE_AFTER_SECONDS = _env_int("NUDGE_AFTER_SECONDS", 15)
NO_ANSWER_AFTER_SECONDS = _env_int("NO_ANSWER_AFTER_SECONDS", 45)
# Leaving the interview page (other tab or window): the candidate is warned each time, and the
# interview ends as suspected cheating when it happens this many times.
MAX_PAGE_LEAVES = max(1, _env_int("MAX_PAGE_LEAVES", 3))

# Browser libraries for the candidate page (voice detection, face check), downloaded once from
# their public CDN and then served by this backend, so candidates do not depend on the CDN.
VENDOR_DIR = Path(_env("VENDOR_DIR", "./data/vendor"))

# Proctoring: webcam + audio recording of the whole interview.
RECORDINGS_DIR = Path(_env("RECORDINGS_DIR", "./data/recordings"))
# Saved results of the interviewer test (simulated candidates).
BENCHMARK_DIR = Path(_env("BENCHMARK_DIR", "./data/benchmarks"))
# Blind screening: hide name, e-mail, phone, birth date, gender, photo... from CV scoring.
BLIND_SCREENING = _env("BLIND_SCREENING", "false").strip().lower() in {"1", "true", "yes", "on"}
# Model that plays the simulated candidates. A different Groq model has its own free allowance,
# so the test takes about half as much from the interviewer's model. Empty: use GROQ_MODEL.
BENCHMARK_SIMULATOR_MODEL = _env("BENCHMARK_SIMULATOR_MODEL", "openai/gpt-oss-20b")
MAX_RECORDING_MB = _env_float("MAX_RECORDING_MB", 600.0)

CORS_ORIGINS = [
    origin.strip()
    for origin in _env("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
    if origin.strip()
]
