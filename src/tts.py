"""Text-to-speech for the AI interviewer.

Engines (TTS_ENGINE in .env):
- piper   (default) Piper neural TTS, free and local, English/French/Arabic voices. Each voice
          (~60 MB) is downloaded once from Hugging Face into VOICES_DIR on first use.
- groq    Canopy Labs Orpheus on Groq (English and Saudi Arabic only; small free quota).
- browser no server-side voice: the candidate page uses the browser's built-in voice.

Generated audio is cached on disk (TTS_CACHE_DIR), so a question is synthesized only once.
"""

import hashlib
import io
import logging
import threading
import wave
from pathlib import Path

from src.config import GROQ_TTS_VOICES, PIPER_VOICES, TTS_CACHE_DIR, TTS_ENGINE, VOICES_DIR

logger = logging.getLogger(__name__)

_voice_lock = threading.Lock()
_piper_voices: dict[str, object] = {}
_failed_voices: set[str] = set()


class TTSUnavailable(RuntimeError):
    """No server-side voice for this language; the page falls back to the browser voice."""


def server_tts_enabled() -> bool:
    if TTS_ENGINE == "piper":
        return _piper_module() is not None
    if TTS_ENGINE == "groq":
        from src.llm import groq_client

        return groq_client.primary is not None
    return False


def synthesize(text: str, language: str = "en") -> bytes:
    """WAV audio of `text` spoken in `language` ("en", "fr" or "ar"). Raises TTSUnavailable."""
    text = " ".join(str(text or "").split())
    if not text:
        raise TTSUnavailable("Nothing to say.")
    voice_id = _voice_id(language)
    cache_file = TTS_CACHE_DIR / f"{hashlib.sha256(f'{voice_id}|{text}'.encode()).hexdigest()[:32]}.wav"
    if cache_file.exists():
        return cache_file.read_bytes()
    if TTS_ENGINE == "piper":
        audio = _piper_synthesize(text, language)
    elif TTS_ENGINE == "groq":
        audio = _groq_synthesize(text, language)
    else:
        raise TTSUnavailable("Server-side voice is disabled (TTS_ENGINE=browser).")
    TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file.write_bytes(audio)
    return audio


def prefetch(languages: tuple[str, ...] = ("en",)) -> None:
    """Download and load voices in the background so the first question is not delayed."""
    if TTS_ENGINE != "piper" or _piper_module() is None:
        return

    def _load() -> None:
        for language in languages:
            try:
                _load_piper_voice(language)
            except Exception as exc:  # logged; the page falls back to the browser voice
                logger.warning("Could not prepare the %s interviewer voice: %s", language, exc)

    threading.Thread(target=_load, name="tts-prefetch", daemon=True).start()


# --- Piper ---------------------------------------------------------------------------------


def _piper_module():
    try:
        import piper_tts  # piper-tts >= 1.9

        return piper_tts
    except ImportError:
        try:
            import piper  # older package name

            return piper
        except ImportError:
            return None


def _voice_id(language: str) -> str:
    if TTS_ENGINE == "groq":
        model, voice = GROQ_TTS_VOICES.get(language, ("none", "none"))
        return f"groq:{model}:{voice}"
    return f"piper:{PIPER_VOICES.get(language, PIPER_VOICES['en'])}"


def _load_piper_voice(language: str):
    name = PIPER_VOICES.get(language)
    if not name:
        raise TTSUnavailable(f"No Piper voice configured for '{language}'.")
    with _voice_lock:
        if name in _piper_voices:
            return _piper_voices[name]
        if name in _failed_voices:
            raise TTSUnavailable(f"Voice {name} could not be loaded earlier.")
        module = _piper_module()
        if module is None:
            raise TTSUnavailable("piper-tts is not installed (pip install piper-tts).")
        model_path = VOICES_DIR / f"{name}.onnx"
        try:
            if not model_path.exists():
                VOICES_DIR.mkdir(parents=True, exist_ok=True)
                logger.info("Downloading interviewer voice %s (first use, about 60 MB)...", name)
                model_path = VOICES_DIR / f"{_download_piper_voice(module, name)}.onnx"
            voice = module.PiperVoice.load(model_path)
        except Exception as exc:
            _failed_voices.add(name)
            raise TTSUnavailable(f"Could not load voice {name}: {exc}") from exc
        _piper_voices[name] = voice
        logger.info("Interviewer voice %s ready", name)
        return voice


def _download_piper_voice(module, name: str) -> str:
    """Download a voice into VOICES_DIR; returns its current name (voices are sometimes renamed)."""
    try:
        from importlib import import_module

        downloader = import_module(f"{module.__name__}.download_voices")
        return downloader.download_voice(name, VOICES_DIR) or name
    except Exception as exc:
        raise TTSUnavailable(f"Voice download failed ({exc}). Check the internet connection.") from exc


def _piper_synthesize(text: str, language: str) -> bytes:
    voice = _load_piper_voice(language)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        voice.synthesize_wav(text, wav_file)
    return buffer.getvalue()


# --- Groq Orpheus ---------------------------------------------------------------------------


def _groq_synthesize(text: str, language: str) -> bytes:
    from src.config import LLM_MAX_RATE_LIMIT_WAIT
    from src.llm import call_with_rate_limit_wait, describe_llm_error, groq_client

    if language not in GROQ_TTS_VOICES:
        raise TTSUnavailable(f"Groq Orpheus has no voice for '{language}'.")
    if groq_client.primary is None:
        raise TTSUnavailable("Groq TTS needs GROQ_API_KEY.")
    model, voice = GROQ_TTS_VOICES[language]
    pieces = []
    for chunk in _split_for_tts(text, 200):  # Orpheus accepts at most 200 characters per request
        try:
            response = call_with_rate_limit_wait(
                groq_client.primary.audio.speech.create,
                {"model": model, "voice": voice, "input": chunk, "response_format": "wav"},
                LLM_MAX_RATE_LIMIT_WAIT,
            )
        except Exception as exc:
            raise TTSUnavailable(describe_llm_error(exc)) from exc
        pieces.append(response.read() if hasattr(response, "read") else bytes(response.content))
    return join_wavs(pieces)


def _split_for_tts(text: str, limit: int) -> list[str]:
    """Split on sentence ends, then on words, so every chunk is at most `limit` characters."""
    import re

    chunks: list[str] = []
    current = ""
    for sentence in re.split(r"(?<=[.!?؟])\s+", text):
        if len(sentence) > limit and current:
            chunks.append(current)
            current = ""
        while len(sentence) > limit:
            cut = sentence.rfind(" ", 0, limit)
            cut = cut if cut > 0 else limit
            chunks.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if len(current) + len(sentence) + 1 <= limit:
            current = f"{current} {sentence}".strip()
        else:
            if current:
                chunks.append(current)
            current = sentence
    if current:
        chunks.append(current)
    return chunks


def join_wavs(pieces: list[bytes]) -> bytes:
    if len(pieces) == 1:
        return pieces[0]
    out = io.BytesIO()
    with wave.open(out, "wb") as writer:
        for index, piece in enumerate(pieces):
            with wave.open(io.BytesIO(piece)) as reader:
                if index == 0:
                    writer.setparams(reader.getparams())
                writer.writeframes(reader.readframes(reader.getnframes()))
    return out.getvalue()


def wav_duration_seconds(audio: bytes) -> float:
    with wave.open(io.BytesIO(audio)) as wav_file:
        return wav_file.getnframes() / float(wav_file.getframerate())


def voices_dir() -> Path:
    return VOICES_DIR
