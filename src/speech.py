"""Speech-to-text for the voice interview: OpenAI Whisper served by Groq."""

import logging

from src.config import LLM_MAX_RATE_LIMIT_WAIT, WHISPER_MODEL
from src.llm import call_with_rate_limit_wait, describe_llm_error, groq_client

logger = logging.getLogger(__name__)


class TranscriptionError(RuntimeError):
    """The audio could not be transcribed (no key, provider error, unreadable audio)."""


def guess_audio_filename(audio: bytes) -> str:
    """Whisper needs a file name with the right extension; browsers send WebM, Ogg or MP4."""
    head = audio[:12]
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "answer.webm"
    if head.startswith(b"OggS"):
        return "answer.ogg"
    if head.startswith(b"RIFF") and audio[8:12] == b"WAVE":
        return "answer.wav"
    if head[4:8] == b"ftyp":
        return "answer.m4a"
    if head.startswith(b"ID3") or head[:2] in (b"\xff\xfb", b"\xff\xf3"):
        return "answer.mp3"
    return "answer.webm"


def transcribe_audio(audio: bytes, prompt: str | None = None) -> str:
    """Return the text spoken in `audio`. `prompt` (the current question) helps with technical words."""
    client = groq_client.primary
    if client is None:
        raise TranscriptionError("Speech-to-text needs GROQ_API_KEY in .env.")
    if len(audio) < 1000:
        raise TranscriptionError("The recording is too short. Please try again.")
    kwargs = {
        "model": WHISPER_MODEL,
        "file": (guess_audio_filename(audio), audio),
        "temperature": 0,
    }
    if prompt:
        kwargs["prompt"] = prompt[:400]
    try:
        result = call_with_rate_limit_wait(client.audio.transcriptions.create, kwargs, LLM_MAX_RATE_LIMIT_WAIT)
    except Exception as exc:
        logger.warning("Transcription failed: %s", describe_llm_error(exc))
        raise TranscriptionError(describe_llm_error(exc)) from exc
    text = getattr(result, "text", result)
    return str(text or "").strip()
