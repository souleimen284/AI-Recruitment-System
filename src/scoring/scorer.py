import json
import logging
import re
import time
from functools import lru_cache
from typing import Any

import numpy as np
from openai import APIStatusError, RateLimitError
from sentence_transformers import SentenceTransformer

from src.config import BLIND_SCREENING, EMBEDDING_MODEL, GROQ_MODEL, PASS_THRESHOLD
from src.llm import compact_cv_for_llm, describe_llm_error

logger = logging.getLogger(__name__)


DEFAULT_THRESHOLD = PASS_THRESHOLD
# MiniLM only reads ~256 tokens, so long texts are split into overlapping word chunks.
CHUNK_WORDS = 150
CHUNK_OVERLAP = 30
TOP_K_CHUNKS = 3

LLM_SCORING_SYSTEM_PROMPT = """
You are a senior recruitment scoring engine.

Evaluate the candidate against the job description using only the supplied structured CV and job text.

Score exactly four dimensions, each from 0 to 25:
- technical_skills: match between required/preferred skills and candidate skills
- experience: relevance, seniority, domain fit, and duration of prior work
- education: required education, degrees, institutions, and role relevance
- potential: learning ability, adjacent experience, multilingual value, certifications, and growth indicators

Rules:
- total_score must equal the sum of the four dimension scores and must be between 0 and 100.
- Be strict for missing must-have requirements.
- Be fair to French, English, and Arabic CV content.
- Do not invent facts not supported by the CV.
- Return exactly three concise justification bullets.
- Respond ONLY in valid JSON with no preamble, markdown, comments, or trailing text.

Required JSON schema:
{
  "total_score": 0,
  "dimensions": {
    "technical_skills": 0,
    "experience": 0,
    "education": 0,
    "potential": 0
  },
  "justification_bullets": ["", "", ""]
}
""".strip()


# Personal details that say nothing about ability but can reveal origin, gender or age.
IDENTITY_FIELDS = {
    "full_name", "name", "first_name", "last_name", "email", "phone", "address", "location", "city",
    "date_of_birth", "birth_date", "age", "gender", "sex", "nationality", "marital_status",
    "photo", "picture", "linkedin", "github", "website", "links",
}


def anonymize_cv(cv: dict[str, Any]) -> dict[str, Any]:
    """Blind screening: the CV without identity details, for scoring only.

    The fields above are dropped, and the name, e-mail and phone are blanked out of the raw text
    (used for the similarity score). Skills, experience, education and languages are kept.
    """
    blind = {key: value for key, value in cv.items() if key.lower() not in IDENTITY_FIELDS}
    text = str(cv.get("raw_text") or "")
    for key in ("full_name", "name", "email", "phone"):
        value = str(cv.get(key) or "").strip()
        if len(value) > 2:
            text = re.sub(re.escape(value), "[hidden]", text, flags=re.IGNORECASE)
    for part in str(cv.get("full_name") or "").split():
        if len(part) > 2:
            text = re.sub(rf"\b{re.escape(part)}\b", "[hidden]", text, flags=re.IGNORECASE)
    if text:
        blind["raw_text"] = text
    return blind


def score_candidate(
    cv: dict[str, Any],
    job_description: str | dict[str, Any],
    client: Any,
    threshold: float = DEFAULT_THRESHOLD,
    model: str = GROQ_MODEL,
    blind: bool | None = None,
) -> dict[str, Any]:
    """Score one structured CV with local semantic similarity plus LLM reasoning.

    blind: hide identity details from the scoring (defaults to the BLIND_SCREENING setting).
    The returned name is always the real one, so the recruiter still sees who it is.
    """
    real_name = cv.get("full_name") or cv.get("name")
    if BLIND_SCREENING if blind is None else blind:
        cv = anonymize_cv(cv)
    raw_text = str(cv.get("raw_text") or "")
    similarity_score = semantic_similarity_score(raw_text, _job_plain_text(job_description))
    llm_payload = llm_reasoning_score(
        cv=cv,
        job_description=job_description,
        client=client,
        model=model,
    )
    llm_score = _clamp_score(llm_payload["total_score"])
    weighted_score = round((0.4 * similarity_score) + (0.6 * llm_score), 2)
    return {
        "candidate_id": cv.get("candidate_id") or cv.get("id"),
        "name": real_name,
        "similarity_score": similarity_score,
        "llm_score": llm_score,
        "weighted_score": weighted_score,
        "passed": weighted_score >= threshold,
        "justification": llm_payload["justification_bullets"],
    }


def batch_score(
    cvs: list[dict[str, Any]],
    job_description: str | dict[str, Any],
    client: Any,
    threshold: float = DEFAULT_THRESHOLD,
    model: str = GROQ_MODEL,
) -> list[dict[str, Any]]:
    """Score all CVs and return candidates sorted by weighted score descending."""
    scored = [
        score_candidate(
            cv=cv,
            job_description=job_description,
            client=client,
            threshold=threshold,
            model=model,
        )
        for cv in cvs
    ]
    return sorted(scored, key=lambda item: item["weighted_score"], reverse=True)


def semantic_similarity_score(cv_raw_text: str, job_description: str) -> float:
    """Return CV/job cosine similarity normalized to 0-100.

    The embedding model truncates input at ~256 tokens, so embedding a whole CV
    would only "see" its first page. Instead the CV is split into overlapping
    chunks, each chunk is compared with the job description, and the score is
    the mean of the best TOP_K_CHUNKS matches (the most relevant CV sections).
    """
    if not cv_raw_text.strip() or not job_description.strip():
        return 0.0
    model = _embedding_model()
    cv_chunks = _chunk_text(cv_raw_text)
    job_chunks = _chunk_text(job_description)

    job_vectors = model.encode(job_chunks, normalize_embeddings=True, convert_to_numpy=True)
    job_vector = job_vectors.mean(axis=0)
    norm = float(np.linalg.norm(job_vector))
    if norm == 0:
        return 0.0
    job_vector = job_vector / norm

    cv_vectors = model.encode(cv_chunks, normalize_embeddings=True, convert_to_numpy=True)
    similarities = np.sort(cv_vectors @ job_vector)[::-1]
    cosine = float(similarities[: min(TOP_K_CHUNKS, len(similarities))].mean())
    normalized = max(0.0, min(1.0, cosine)) * 100
    return round(normalized, 2)


def _chunk_text(text: str, size: int = CHUNK_WORDS, overlap: int = CHUNK_OVERLAP) -> list[str]:
    words = text.split()
    if len(words) <= size:
        return [" ".join(words)]
    step = max(1, size - overlap)
    chunks = []
    for start in range(0, len(words), step):
        chunk = words[start : start + size]
        if len(chunk) < overlap and chunks:
            break
        chunks.append(" ".join(chunk))
    return chunks


def llm_reasoning_score(
    cv: dict[str, Any],
    job_description: str | dict[str, Any],
    client: Any,
    model: str = GROQ_MODEL,
) -> dict[str, Any]:
    """Ask the Groq LLM for dimension-level recruitment reasoning."""
    messages = [
        {"role": "system", "content": LLM_SCORING_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                "JOB DESCRIPTION:\n"
                f"{_json_or_text(job_description)}\n\n"
                "STRUCTURED CV:\n"
                f"{json.dumps(compact_cv_for_llm(cv), ensure_ascii=False)}"
            ),
        },
    ]
    try:
        content = _chat_completion_with_rate_limit_retry(
            client=client,
            model=model,
            messages=messages,
            max_retries=3,
        )
        return _normalize_llm_payload(_load_json_object(content))
    except Exception as exc:
        logger.warning("LLM scoring failed; using fallback score: %s", describe_llm_error(exc))
        return fallback_llm_score(cv=cv, job_description=job_description)


def fallback_llm_score(
    cv: dict[str, Any],
    job_description: str | dict[str, Any],
) -> dict[str, Any]:
    """Deterministic fallback when the LLM is unavailable or returns invalid JSON."""
    job_text = _job_text(job_description).lower()
    skills = [str(skill).lower() for skill in cv.get("skills", [])]
    skill_hits = sum(1 for skill in skills if skill and skill in job_text)
    technical = min(25, skill_hits * 5)

    experiences = cv.get("experience") or []
    experience = min(25, len(experiences) * 6)
    if any((item.get("duration_months") or 0) >= 24 for item in experiences if isinstance(item, dict)):
        experience = min(25, experience + 5)

    education_entries = cv.get("education") or []
    education = 18 if education_entries else 5
    certifications = cv.get("certifications") or []
    potential = min(25, 8 + len(certifications) * 3 + len(cv.get("languages") or []) * 2)

    total = technical + experience + education + potential
    return _normalize_llm_payload(
        {
            "total_score": total,
            "dimensions": {
                "technical_skills": technical,
                "experience": experience,
                "education": education,
                "potential": potential,
            },
            "justification_bullets": [
                "Fallback score used because LLM scoring was unavailable.",
                f"Matched {skill_hits} listed skills against the job description.",
                "Score is based on structured skills, experience, education, languages, and certifications.",
            ],
        }
    )


@lru_cache(maxsize=1)
def _embedding_model() -> SentenceTransformer:
    return SentenceTransformer(EMBEDDING_MODEL)


def _chat_completion_with_rate_limit_retry(
    client: Any,
    model: str,
    messages: list[dict[str, str]],
    max_retries: int,
) -> str:
    for attempt in range(max_retries + 1):
        try:
            response = client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=0,
                max_tokens=900,
                response_format={"type": "json_object"},
            )
            return response.choices[0].message.content or ""
        except (RateLimitError, APIStatusError) as exc:
            if not _is_rate_limit(exc) or attempt >= max_retries:
                raise
            time.sleep(10)
    raise RuntimeError("Groq scoring request failed after rate-limit retries")


def _is_rate_limit(exc: Exception) -> bool:
    return isinstance(exc, RateLimitError) or getattr(exc, "status_code", None) == 429


def _load_json_object(content: str) -> dict[str, Any]:
    try:
        payload = json.loads(content)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", content, flags=re.DOTALL)
        if not match:
            raise
        payload = json.loads(match.group(0))
    if not isinstance(payload, dict):
        raise ValueError("LLM response must be a JSON object")
    return payload


def _normalize_llm_payload(payload: dict[str, Any]) -> dict[str, Any]:
    dimensions = payload.get("dimensions") if isinstance(payload.get("dimensions"), dict) else {}
    normalized_dimensions = {
        "technical_skills": _clamp_dimension(dimensions.get("technical_skills")),
        "experience": _clamp_dimension(dimensions.get("experience")),
        "education": _clamp_dimension(dimensions.get("education")),
        "potential": _clamp_dimension(dimensions.get("potential")),
    }
    dimension_sum = sum(normalized_dimensions.values())
    total_score = _clamp_score(payload.get("total_score"))
    if total_score == 0 and dimension_sum > 0:
        total_score = dimension_sum
    bullets = _string_list(payload.get("justification_bullets"))[:3]
    while len(bullets) < 3:
        bullets.append("No additional justification provided.")
    return {
        "total_score": _clamp_score(total_score),
        "dimensions": normalized_dimensions,
        "justification_bullets": bullets,
    }


def _clamp_dimension(value: Any) -> float:
    return round(max(0.0, min(25.0, _as_float(value))), 2)


def _clamp_score(value: Any) -> float:
    return round(max(0.0, min(100.0, _as_float(value))), 2)


def _as_float(value: Any) -> float:
    if value is None or value == "":
        return 0.0
    try:
        return float(str(value).strip())
    except ValueError:
        return 0.0


def _string_list(value: Any) -> list[str]:
    if value is None:
        return []
    values = value if isinstance(value, list) else [value]
    result = []
    for item in values:
        text = str(item).strip()
        if text and text not in result:
            result.append(text)
    return result


def _job_plain_text(job_description: str | dict[str, Any]) -> str:
    """Readable job text for embeddings (JSON keys and brackets add noise)."""
    if not isinstance(job_description, dict):
        return str(job_description)
    parts = [str(job_description.get("title") or ""), str(job_description.get("description") or "")]
    requirements = job_description.get("requirements")
    if isinstance(requirements, dict):
        skills = requirements.get("required_skills") or []
        if skills:
            parts.append("Required skills: " + ", ".join(str(skill) for skill in skills))
    elif requirements:
        parts.append(str(requirements))
    return "\n".join(part for part in parts if part.strip())


def _job_text(job_description: str | dict[str, Any]) -> str:
    if isinstance(job_description, dict):
        return json.dumps(job_description, ensure_ascii=False)
    return str(job_description)


def _json_or_text(value: str | dict[str, Any]) -> str:
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return str(value)
