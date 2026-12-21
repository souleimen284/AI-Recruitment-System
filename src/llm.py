"""LLM client shared by the main backend.

`groq_client` looks like a normal OpenAI client (client.chat.completions.create),
but if Groq is rate-limited, down, or has no key, the same request is retried on
OpenRouter (when OPENROUTER_API_KEY is set).
"""

import logging
import re
import time
from types import SimpleNamespace
from typing import Any

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    OpenAI,
    RateLimitError,
)

from src.config import (
    GROQ_API_KEY,
    GROQ_MODEL,
    LLM_MAX_RATE_LIMIT_WAIT,
    LLM_REASONING_EFFORT,
    MAX_CV_CHARS_FOR_LLM,
    OPENROUTER_API_KEY,
    OPENROUTER_MODEL,
)


logger = logging.getLogger(__name__)


class LLMUnavailableError(RuntimeError):
    """Raised when no LLM provider is configured or reachable."""


class LLMRateLimitedError(LLMUnavailableError):
    """Still rate-limited after waiting LLM_MAX_RATE_LIMIT_WAIT seconds."""


def retry_after_seconds(exc: Exception, default: float = 5.0) -> float:
    """Seconds the provider asks us to wait: Retry-After header, else 'try again in 1m2.5s' text."""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None) or {}
    try:
        value = headers.get("retry-after")
        if value is not None:
            return max(0.5, float(value))
    except (TypeError, ValueError):
        pass
    match = re.search(r"try again in (?:(\d+)m)?([\d.]+)(ms|s)", str(exc))
    if match:
        minutes = float(match.group(1) or 0)
        amount = float(match.group(2))
        seconds = amount / 1000 if match.group(3) == "ms" else amount
        return max(0.5, minutes * 60 + seconds)
    return default


LIMIT_NAMES = {
    "requests per day": "free daily request limit",
    "tokens per day": "free daily token limit",
    "requests per minute": "per-minute request limit",
    "tokens per minute": "per-minute token limit",
}


def _format_wait(seconds: float) -> str:
    seconds = int(seconds + 0.5)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} h {minutes} min"
    if minutes:
        return f"{minutes} min {secs} s" if secs and minutes < 10 else f"{minutes} min"
    return f"{secs} s"


def rate_limit_message(exc: Exception) -> str:
    """Which limit the provider hit, and how long it asks to wait, in plain words."""
    text = str(exc)
    which = next((name for key, name in LIMIT_NAMES.items() if key in text.lower()), "rate limit")
    model = re.search(r"model `([^`]+)`", text)
    limit = re.search(r"Limit (\d+)", text)
    wait = _format_wait(retry_after_seconds(exc, default=0.0))
    model_part = f" for {model.group(1)}" if model else ""
    limit_part = f" ({limit.group(1)})" if limit else ""
    asks = f" It asks to wait {wait}." if wait != "0 s" else ""
    advice = (
        " Wait, set GROQ_MODEL in .env to another model (each has its own allowance), or add "
        "OPENROUTER_API_KEY as a fallback."
        if "daily" in which
        else " Wait a minute and try again."
    )
    return f"Groq's {which}{limit_part}{model_part} is used up.{asks}{advice}"


def _is_rate_limited(exc: Exception) -> bool:
    return isinstance(exc, RateLimitError) or getattr(exc, "status_code", None) == 429


def call_with_rate_limit_wait(create: Any, kwargs: dict[str, Any], max_wait: float) -> Any:
    """Call create(**kwargs); on HTTP 429 sleep as long as the provider asks, up to max_wait in total."""
    waited = 0.0
    while True:
        try:
            return create(**kwargs)
        except Exception as exc:
            if not _is_rate_limited(exc):
                raise
            delay = retry_after_seconds(exc) + 0.5
            if waited + delay > max_wait:
                raise LLMRateLimitedError(rate_limit_message(exc)) from exc
            logger.info("LLM rate limit reached; waiting %.1fs before retrying", delay)
            time.sleep(delay)
            waited += delay


def _make_client(api_key: str, base_url: str) -> OpenAI | None:
    # OpenAI() raises at construction time when the key is missing, so only build
    # clients for providers that are actually configured.
    if not api_key or api_key.startswith("your_"):
        return None
    return OpenAI(api_key=api_key, base_url=base_url, timeout=60, max_retries=1)


# Extra completion tokens reserved for a reasoning model's hidden thinking, so the
# JSON answer is not cut off by the max_tokens limits the callers set for the answer.
REASONING_TOKEN_BUDGET = 2048


def is_reasoning_model(model: str) -> bool:
    return str(model).startswith(("openai/gpt-oss", "gpt-oss", "qwen/qwen3"))


def adapt_request(kwargs: dict[str, Any]) -> dict[str, Any]:
    """Adjust a chat request for reasoning models: low effort, hidden reasoning, more tokens."""
    if not is_reasoning_model(kwargs.get("model", "")):
        return kwargs
    adapted = dict(kwargs)
    if "max_tokens" in adapted:
        adapted["max_tokens"] = int(adapted["max_tokens"]) + REASONING_TOKEN_BUDGET
    extra = dict(adapted.get("extra_body") or {})
    if str(adapted["model"]).startswith(("openai/gpt-oss", "gpt-oss")):
        adapted.setdefault("reasoning_effort", LLM_REASONING_EFFORT)
        extra.setdefault("include_reasoning", False)
    else:
        extra.setdefault("reasoning_format", "hidden")
    adapted["extra_body"] = extra
    return adapted


def _should_fall_back(exc: Exception) -> bool:
    if isinstance(exc, (RateLimitError, APIConnectionError, APITimeoutError, AuthenticationError)):
        return True
    status = getattr(exc, "status_code", None)
    return status == 429 or (isinstance(status, int) and status >= 500)


class FallbackLLMClient:
    """Minimal OpenAI-compatible wrapper: Groq first, OpenRouter second."""

    def __init__(
        self,
        primary: OpenAI | None,
        fallback: OpenAI | None,
        fallback_model: str,
    ) -> None:
        self.primary = primary
        self.fallback = fallback
        self.fallback_model = fallback_model
        self.max_rate_limit_wait = LLM_MAX_RATE_LIMIT_WAIT
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    @property
    def available(self) -> bool:
        return self.primary is not None or self.fallback is not None

    def _create(self, **kwargs: Any) -> Any:
        if self.primary is None and self.fallback is None:
            raise LLMUnavailableError(
                "No LLM provider configured. Set GROQ_API_KEY (or OPENROUTER_API_KEY) in .env."
            )
        if self.primary is not None:
            try:
                return call_with_rate_limit_wait(
                    self.primary.chat.completions.create,
                    adapt_request(kwargs),
                    self.max_rate_limit_wait,
                )
            except LLMRateLimitedError as exc:
                if self.fallback is None:
                    raise
                primary_error = exc
            except Exception as exc:
                if self.fallback is None or not _should_fall_back(exc):
                    raise
                primary_error = exc
        else:
            primary_error = None

        fallback_kwargs = adapt_request({**kwargs, "model": self.fallback_model})
        try:
            return self.fallback.chat.completions.create(**fallback_kwargs)
        except APIStatusError as exc:
            # Some free OpenRouter models do not support JSON mode; retry without it.
            if exc.status_code == 400 and "response_format" in fallback_kwargs:
                fallback_kwargs.pop("response_format")
                return self.fallback.chat.completions.create(**fallback_kwargs)
            if primary_error is not None and _should_fall_back(exc):
                raise primary_error from exc
            raise


groq_client = FallbackLLMClient(
    primary=_make_client(GROQ_API_KEY, "https://api.groq.com/openai/v1"),
    fallback=_make_client(OPENROUTER_API_KEY, "https://openrouter.ai/api/v1"),
    fallback_model=OPENROUTER_MODEL,
)
DEFAULT_MODEL = GROQ_MODEL


def compact_cv_for_llm(cv: dict[str, Any]) -> dict[str, Any]:
    """Structured CV without the full raw text, so the CV is not sent to the LLM twice.

    If the structured fields are nearly empty (e.g. the regex fallback parser was
    used), a truncated excerpt of the raw text is kept so the LLM still has evidence.
    """
    compact = {
        key: value
        for key, value in cv.items()
        if key not in {"raw_text", "candidate_id", "id"}
    }
    has_structure = bool(cv.get("skills") or cv.get("experience") or cv.get("education"))
    if not has_structure:
        raw_text = str(cv.get("raw_text") or "")
        if raw_text:
            compact["cv_text_excerpt"] = raw_text[: MAX_CV_CHARS_FOR_LLM // 2]
    return compact


def describe_llm_error(exc: Exception) -> str:
    """Short, human-readable reason an LLM call failed (never includes the API key)."""
    status = getattr(exc, "status_code", None)
    if isinstance(exc, LLMRateLimitedError):
        return str(exc)
    if isinstance(exc, LLMUnavailableError):
        return str(exc)
    if isinstance(exc, AuthenticationError) or status == 401:
        return "Invalid or revoked API key (HTTP 401). Create a new key at console.groq.com and put it in .env."
    if isinstance(exc, RateLimitError) or status == 429:
        return rate_limit_message(exc)
    if status == 403:
        return "Access denied by the provider (HTTP 403)."
    if status == 404:
        return f"Model not found (HTTP 404). Check GROQ_MODEL in .env (currently {GROQ_MODEL})."
    if isinstance(exc, (APIConnectionError, APITimeoutError)):
        return "Cannot reach the LLM provider (network, firewall, proxy or VPN problem)."
    text = str(exc).replace("\n", " ")
    return f"{type(exc).__name__}: {text[:200]}"


def check_llm() -> dict[str, Any]:
    """Make one tiny real request so configuration problems show up immediately."""
    if not groq_client.available:
        return {"ok": False, "error": "No API key configured (GROQ_API_KEY in .env)."}
    try:
        groq_client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[{"role": "user", "content": "Reply with OK."}],
            max_tokens=2,
            temperature=0,
        )
        return {"ok": True, "error": None}
    except Exception as exc:
        return {"ok": False, "error": describe_llm_error(exc)}
