"""LLM client shared by the main backend.

`groq_client` looks like a normal OpenAI client (client.chat.completions.create),
but if Groq is rate-limited, down, or has no key, the same request is retried on
OpenRouter (when OPENROUTER_API_KEY is set).
"""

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
    MAX_CV_CHARS_FOR_LLM,
    OPENROUTER_API_KEY,
    OPENROUTER_MODEL,
)


class LLMUnavailableError(RuntimeError):
    """Raised when no LLM provider is configured or reachable."""


def _make_client(api_key: str, base_url: str) -> OpenAI | None:
    # OpenAI() raises at construction time when the key is missing, so only build
    # clients for providers that are actually configured.
    if not api_key or api_key.startswith("your_"):
        return None
    return OpenAI(api_key=api_key, base_url=base_url, timeout=60, max_retries=1)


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
                return self.primary.chat.completions.create(**kwargs)
            except Exception as exc:
                if self.fallback is None or not _should_fall_back(exc):
                    raise
                primary_error = exc
        else:
            primary_error = None

        fallback_kwargs = {**kwargs, "model": self.fallback_model}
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
