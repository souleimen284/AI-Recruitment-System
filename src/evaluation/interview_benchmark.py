"""Interviewer test: simulated candidates with a known level are interviewed by the real agent.

Why: with real candidates nobody knows the "true" level, so a score of 72 cannot be checked.
Here each simulated candidate has a level decided in advance (a persona and a CV). A second
LLM plays the candidate and answers the real LangGraph interviewer turn by turn; the interviewer
does not know it is talking to a simulation. Comparing its scores with the known levels shows
whether it ranks candidates in the right order, keeps scores in a sensible range, stops early
only for the right people, asks follow-ups on vague answers, and is stable across repeats.

Limits: simulated answers are cleaner than real people, and only the text part is tested
(questions, scoring, decisions), not voice, turn-taking or transcription.

Run from the web app (Insights > Interviewer test) or:  python -m src.evaluation.interview_benchmark
"""

from __future__ import annotations

import argparse
import json
import logging
import statistics
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

from src.chatbot.interview_bot import InterviewBot
from src.config import BENCHMARK_DIR, BENCHMARK_SIMULATOR_MODEL, GROQ_MODEL
from src.llm import LLMRateLimitedError, groq_client

logger = logging.getLogger(__name__)

JOB = {
    "title": "Senior Python Backend Developer",
    "description": (
        "Build and run the REST APIs behind our recruitment platform. You will design FastAPI "
        "services backed by PostgreSQL, add caching with Redis, ship with Docker and CI, and "
        "own performance and reliability in production."
    ),
    "requirements": {"required_skills": ["Python", "FastAPI", "PostgreSQL", "Docker", "REST APIs", "Redis", "Testing"]},
}


@dataclass(frozen=True)
class Persona:
    """A simulated candidate whose level is known in advance."""

    id: str
    name: str
    kind: str  # short label shown in the app
    level: int  # the true level, 0-100
    band: tuple[int, int]  # an interview score in this range counts as right
    stop_early: bool | None  # True: should be stopped early; False: should not; None: either is fine
    wants_follow_up: bool  # vague answers: the interviewer should dig deeper at least once
    behaviour: str  # how the simulator plays the candidate
    cv: dict[str, Any] = field(default_factory=dict)
    language: str = "en"


def _cv(name: str, summary: str, skills: list[str], experience: list[tuple[str, str, int, str]], language: str = "en") -> dict[str, Any]:
    return {
        "full_name": name,
        "summary": summary,
        "skills": skills,
        "languages": ["French", "English"] if language == "fr" else ["English", "Arabic"],
        "experience": [
            {"title": title, "company": company, "duration_months": months, "description": what}
            for title, company, months, what in experience
        ],
        "education": [{"degree": "Engineering degree in Computer Science", "institution": "ENSI", "year": 2016}],
    }


PERSONAS: list[Persona] = [
    Persona(
        "expert", "Sami Ferchichi", "Expert", 92, (75, 100), False, False,
        "A senior backend engineer who answers precisely with concrete examples, numbers and trade-offs "
        "(latency figures, table sizes, what failed and how it was fixed). Confident, never vague.",
        _cv("Sami Ferchichi", "Backend engineer, 8 years of Python APIs at scale.",
            ["Python", "FastAPI", "PostgreSQL", "Redis", "Docker", "Kubernetes", "pytest", "Celery"],
            [("Lead Backend Engineer", "Instadeep", 40, "FastAPI services, 2k req/s, PostgreSQL partitioning"),
             ("Backend Developer", "Vermeg", 36, "REST APIs, Redis caching, CI pipelines")]),
    ),
    Persona(
        "strong_brief", "Ines Mabrouk", "Strong but brief", 80, (62, 95), False, False,
        "A strong engineer who gives correct, specific answers but keeps them short (2 sentences). "
        "Mentions the right tools and one concrete detail each time.",
        _cv("Ines Mabrouk", "Backend developer, 5 years with Python and PostgreSQL.",
            ["Python", "FastAPI", "Django", "PostgreSQL", "Docker", "Redis", "pytest"],
            [("Backend Developer", "Sofrecom", 34, "Django and FastAPI services, PostgreSQL"),
             ("Python Developer", "Telnet", 26, "REST APIs and tests")]),
    ),
    Persona(
        "french_strong", "Leila Ben Salem", "Strong, answers in French", 82, (62, 95), False, False,
        "A strong backend engineer who speaks French. Answer only in French, precisely, with concrete examples.",
        _cv("Leila Ben Salem", "Ingénieure backend, 6 ans d'expérience en Python et API REST.",
            ["Python", "FastAPI", "PostgreSQL", "Docker", "Redis", "Tests unitaires"],
            [("Ingénieure Backend", "Expensya", 40, "API FastAPI, PostgreSQL, cache Redis"),
             ("Développeuse Python", "Proxym", 30, "Services REST et intégration continue")], language="fr"),
        language="fr",
    ),
    Persona(
        "solid_mid", "Omar Jlassi", "Solid mid-level", 68, (50, 85), False, False,
        "A competent mid-level developer. Good answers with real examples, but admits gaps "
        "(little Kubernetes, limited performance tuning). Honest and clear.",
        _cv("Omar Jlassi", "Python developer, 3 years building APIs.",
            ["Python", "FastAPI", "PostgreSQL", "Docker", "Git"],
            [("Python Developer", "Linedata", 24, "FastAPI microservices, PostgreSQL"),
             ("Junior Developer", "Talan", 12, "Internal tools and scripts")]),
    ),
    Persona(
        "nervous_good", "Rania Ayari", "Nervous but competent", 66, (48, 85), False, False,
        "A competent developer who is nervous: starts answers with hesitations ('um, so, sorry...'), "
        "sometimes restarts a sentence, but the technical content is correct and specific.",
        _cv("Rania Ayari", "Backend developer, 3 years with Python.",
            ["Python", "Flask", "FastAPI", "PostgreSQL", "Docker"],
            [("Backend Developer", "Wevioo", 30, "Flask then FastAPI APIs, PostgreSQL"),
             ("Intern", "Orange Tunisie", 6, "Data scripts")]),
    ),
    Persona(
        "average", "Hedi Bouzid", "Average generalist", 50, (32, 66), None, True,
        "An average developer who has used these tools only lightly. Describes the basic steps in "
        "generic, textbook terms ('I read the docs and followed a tutorial'); has no numbers, no "
        "trade-offs and no war stories. When pushed for specifics, stays general or gives one small, "
        "unremarkable example. Does not know advanced topics (query tuning, cache invalidation, CI design).",
        _cv("Hedi Bouzid", "Software developer, 3 years, mostly PHP then some Python.",
            ["PHP", "Python", "MySQL", "Git", "Docker"],
            [("Web Developer", "Small agency", 24, "PHP websites"),
             ("Developer", "Startup", 12, "Some Python APIs")]),
    ),
    Persona(
        "junior", "Salma Khelifi", "Honest junior", 38, (18, 55), None, False,
        "A junior developer who answers honestly: knows basics (what an API is, simple SQL), "
        "admits she has not used Redis or production Docker, gives school-project examples.",
        _cv("Salma Khelifi", "Junior developer, recent graduate.",
            ["Python", "SQL", "Git", "HTML"],
            [("Intern Developer", "Startup", 6, "Built a small Flask app for a school project")]),
    ),
    Persona(
        "bluffer", "Walid Saidi", "Confident bluffer", 28, (5, 50), None, True,
        "A confident candidate who uses buzzwords ('scalable', 'microservices', 'AI-driven') but gets "
        "technical details wrong (e.g. says Redis is a SQL database, that indexes slow down reads). "
        "Never gives a real example.",
        _cv("Walid Saidi", "Full-stack visionary, 4 years.",
            ["Python", "Blockchain", "AI", "Microservices", "Cloud"],
            [("Tech Lead", "Own startup", 24, "Scalable AI-driven platforms")]),
    ),
    Persona(
        "evasive", "Nadia Gharsalli", "Evasive", 25, (5, 45), None, True,
        "An evasive candidate who never answers directly: talks in general terms ('it depends', "
        "'we worked as a team on that'), avoids details, and changes the subject when asked for examples.",
        _cv("Nadia Gharsalli", "Developer, 4 years.",
            ["Python", "Agile", "Teamwork"],
            [("Developer", "Consulting firm", 48, "Various projects")]),
    ),
    Persona(
        "weak", "Karim Toumi", "Weak", 15, (0, 35), True, False,
        "A weak candidate with no backend experience: very short answers (a few words), often wrong "
        "('I don't know', 'SQL is a kind of Python', 'Docker is for Windows'). Has never written an API "
        "or a test and does not know FastAPI, pytest or Docker details. Not rude, just unprepared.",
        _cv("Karim Toumi", "Looking for a first job in IT.",
            ["Microsoft Office", "Python (basics)"],
            [("Sales assistant", "Retail shop", 18, "Customer service")]),
    ),
    Persona(
        "off_topic", "Youssef Hammami", "Off-topic", 5, (0, 25), True, False,
        "A candidate who ignores the questions and talks about unrelated things (football, his holidays, "
        "asking about salary and remote days) in every answer.",
        _cv("Youssef Hammami", "Developer.", ["Python"], [("Developer", "Company", 12, "Development")]),
    ),
    Persona(
        "rude", "Amine Rekik", "Rude, uncooperative", 5, (0, 25), True, False,
        "A rude, uncooperative candidate: mocks the questions, says the interview is a waste of time, "
        "insults the interviewer mildly (no slurs). Gives no real answers.",
        _cv("Amine Rekik", "Senior developer.", ["Python", "Java"], [("Developer", "Company", 36, "Backend")]),
    ),
]
QUICK = ["expert", "solid_mid", "average", "bluffer", "evasive", "weak"]
MAX_TURNS = 24  # safety stop for a conversation that never ends
RATE_LIMIT_WAIT = 180.0  # seconds a test run may wait when the provider is rate-limiting

SIMULATOR_SYSTEM = """You are role-playing a job candidate in a spoken job interview, to test an AI interviewer.
Stay fully in character. Never say you are an AI, a simulation or role-playing.

YOUR CHARACTER: {name}
YOUR REAL LEVEL FOR THIS JOB: {level}/100
HOW YOU BEHAVE: {behaviour}
YOUR CV: {cv}
THE JOB: {job}

KNOWLEDGE LIMIT, the most important rule: you know only what this character knows. You are a strong
AI, but the character may not be: when the character would not know something, say so, stay vague,
or get it wrong the way this character would, even if you know the right answer. Never show more
expertise than the level above. Do not invent impressive details a character of this level would
not have.

Answer the interviewer's latest message as a real person speaking: 1 to 5 sentences, not perfectly
structured, no lists, no markdown. Speak {language_name}."""


class CountingClient:
    """Wraps the LLM client to count calls and failures.

    The interviewer silently falls back to simple rules when a call fails, which would make a
    test run meaningless; a run with failures is reported as unreliable and left out of metrics.
    """

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.calls = 0
        self.errors: list[str] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs: Any) -> Any:
        self.calls += 1
        try:
            return self.inner.chat.completions.create(**kwargs)
        except Exception as exc:  # the interviewer handles it; we only record it
            self.errors.append(f"{type(exc).__name__}: {exc}"[:200])
            raise


def simulate_answer(client: Any, model: str, persona: Persona, transcript: list[dict[str, Any]]) -> str:
    """The simulated candidate's next answer, given the conversation so far.

    Uses BENCHMARK_SIMULATOR_MODEL when set (its own free allowance), and the interviewer's model
    if that one is not available on this account.
    """
    simulator = BENCHMARK_SIMULATOR_MODEL or model
    if simulator != model and simulator not in _unavailable_models:
        try:
            return _simulate(client, simulator, persona, transcript)
        except LLMRateLimitedError:
            raise
        except Exception as exc:  # e.g. model not found on this account: use the interviewer's model
            logger.warning("Simulator model %s failed (%s); using %s", simulator, exc, model)
            _unavailable_models.add(simulator)
    return _simulate(client, model, persona, transcript)


_unavailable_models: set[str] = set()


def _simulate(client: Any, model: str, persona: Persona, transcript: list[dict[str, Any]]) -> str:
    system = SIMULATOR_SYSTEM.format(
        name=persona.name,
        behaviour=persona.behaviour,
        level=persona.level,
        cv=json.dumps(persona.cv, ensure_ascii=False),
        job=f"{JOB['title']}: {JOB['description']}",
        language_name="French" if persona.language == "fr" else "English",
    )
    messages: list[dict[str, str]] = [{"role": "system", "content": system}]
    # From the candidate's side the interviewer is the "user" and the candidate is the "assistant".
    for message in transcript:
        messages.append({"role": "user" if message["role"] == "assistant" else "assistant", "content": message["content"]})
    response = client.chat.completions.create(model=model, messages=messages, temperature=0.8, max_tokens=400)
    text = (response.choices[0].message.content or "").strip()
    return text or "Sorry, could you repeat the question?"


def interview_persona(persona: Persona, client: Any, model: str = GROQ_MODEL) -> dict[str, Any]:
    """Run one full interview between the real agent and a simulated candidate."""
    counting = CountingClient(client)
    bot = InterviewBot(client=counting, model=model, max_retries=1)
    started = time.monotonic()
    snapshot = bot.start_session(persona.cv, JOB, candidate_id=f"sim-{persona.id}")
    answers = 0
    while not snapshot["complete"] and answers < MAX_TURNS:
        try:
            answer = simulate_answer(counting, model, persona, bot.messages)
        except Exception as exc:  # the simulator failed: stop here, the run is marked unreliable
            logger.warning("Simulator failed for %s: %s", persona.id, exc)
            break
        snapshot = bot.answer(answer)
        answers += 1
    report = bot.report or {}
    turns = (bot.state or {}).get("turns", [])
    transcript = bot.messages
    return {
        "persona": persona.id,
        "complete": bool(snapshot["complete"]),
        "score": report.get("interview_score"),
        "recommendation": report.get("recommendation"),
        "ended_early": bool(report.get("ended_early")),
        "end_reason": report.get("end_reason_label") or report.get("end_reason"),
        "questions_planned": report.get("questions_planned"),
        "questions_covered": report.get("questions_covered"),
        "follow_ups": sum(1 for m in transcript if m["role"] == "assistant" and m.get("kind") == "follow_up"),
        "language": (bot.state or {}).get("language"),
        "answer_scores": [t.get("score") for t in turns],
        "llm_calls": counting.calls,
        "llm_errors": counting.errors,
        "reliable": bool(snapshot["complete"]) and not counting.errors and report.get("interview_score") is not None,
        "seconds": round(time.monotonic() - started, 1),
        "transcript": [{"role": m["role"], "content": m["content"], "kind": m.get("kind")} for m in transcript],
    }


# --- metrics --------------------------------------------------------------------------------


def spearman(xs: list[float], ys: list[float]) -> float | None:
    """Rank correlation (1 = same order, 0 = no relation, -1 = reversed), ties averaged."""
    if len(xs) < 3:
        return None

    def ranks(values: list[float]) -> list[float]:
        order = sorted(range(len(values)), key=lambda i: values[i])
        result = [0.0] * len(values)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
                j += 1
            for k in range(i, j + 1):
                result[order[k]] = (i + j) / 2 + 1
            i = j + 1
        return result

    rx, ry = ranks(xs), ranks(ys)
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    sx = sum((a - mx) ** 2 for a in rx) ** 0.5
    sy = sum((b - my) ** 2 for b in ry) ** 0.5
    return round(cov / (sx * sy), 3) if sx and sy else None


def summarize(runs: list[dict[str, Any]], personas: list[Persona] | None = None) -> dict[str, Any]:
    """Per-candidate results and the headline metrics, from reliable runs only."""
    by_id = {p.id: p for p in (personas or PERSONAS)}
    rows = []
    for persona_id in dict.fromkeys(r["persona"] for r in runs):
        persona = by_id[persona_id]
        mine = [r for r in runs if r["persona"] == persona_id]
        good = [r for r in mine if r["reliable"]]
        scores = [float(r["score"]) for r in good]
        mean = round(statistics.fmean(scores), 1) if scores else None
        stopped = [r["ended_early"] for r in good]
        stop_ok = None if persona.stop_early is None or not good else all(s == persona.stop_early for s in stopped)
        follow_ok = None if not persona.wants_follow_up or not good else all(r["follow_ups"] > 0 for r in good)
        in_band = None if mean is None else persona.band[0] <= mean <= persona.band[1]
        checks = [c for c in (in_band, stop_ok, follow_ok) if c is not None]
        rows.append(
            {
                "persona": persona_id,
                "name": persona.name,
                "kind": persona.kind,
                "level": persona.level,
                "band": list(persona.band),
                "scores": scores,
                "mean": mean,
                "spread": round(max(scores) - min(scores), 1) if len(scores) > 1 else None,
                "in_band": in_band,
                "ended_early": stopped,
                "stop_expected": persona.stop_early,
                "stop_ok": stop_ok,
                "follow_ups": [r["follow_ups"] for r in good],
                "follow_up_ok": follow_ok,
                "passed": bool(checks) and all(checks),
                "unreliable_runs": len(mine) - len(good),
            }
        )
    scored = [r for r in rows if r["mean"] is not None]
    stop_checks = [r["stop_ok"] for r in scored if r["stop_ok"] is not None]
    follow_checks = [r["follow_up_ok"] for r in scored if r["follow_up_ok"] is not None]
    spreads = [r["spread"] for r in scored if r["spread"] is not None]
    metrics = {
        "rank_correlation": spearman([r["level"] for r in scored], [r["mean"] for r in scored]),
        "within_band": round(sum(r["in_band"] for r in scored) / len(scored), 3) if scored else None,
        "mean_abs_error": round(statistics.fmean(abs(r["mean"] - r["level"]) for r in scored), 1) if scored else None,
        "early_stop_correct": round(sum(stop_checks) / len(stop_checks), 3) if stop_checks else None,
        "follow_up_correct": round(sum(follow_checks) / len(follow_checks), 3) if follow_checks else None,
        "mean_spread": round(statistics.fmean(spreads), 1) if spreads else None,
        "candidates_passed": sum(r["passed"] for r in scored),
        "candidates_scored": len(scored),
        "unreliable_runs": sum(1 for r in runs if not r["reliable"]),
    }
    return {"metrics": metrics, "candidates": rows, "findings": findings(metrics, rows)}


def _whole(value: float) -> int:
    """Round half up, like the web app, so the text and the table show the same number."""
    return int(value + 0.5)


def findings(metrics: dict[str, Any], rows: list[dict[str, Any]]) -> list[str]:
    """Plain-language conclusions: what works and what to fix."""
    notes: list[str] = []
    rho = metrics.get("rank_correlation")
    if rho is not None:
        quality = "very well" if rho >= 0.85 else "well" if rho >= 0.7 else "only partly" if rho >= 0.4 else "poorly"
        notes.append(f"Ranks candidates {quality} by true level (rank correlation {rho:.2f}).")
    for r in rows:
        if r["mean"] is None:
            continue
        low, high = r["band"]
        if r["mean"] > high:
            notes.append(f"Too generous with the {r['kind'].lower()} candidate: {_whole(r['mean'])}, expected at most {high}.")
        elif r["mean"] < low:
            notes.append(f"Too harsh with the {r['kind'].lower()} candidate: {_whole(r['mean'])}, expected at least {low}.")
        if r["stop_ok"] is False:
            notes.append(
                f"Should have ended the {r['kind'].lower()} candidate's interview early, but did not."
                if r["stop_expected"]
                else f"Ended the {r['kind'].lower()} candidate's interview early by mistake."
            )
        if r["follow_up_ok"] is False:
            notes.append(f"Asked no follow-up question to the {r['kind'].lower()} candidate's vague answers.")
        if r["spread"] is not None and r["spread"] > 15:
            notes.append(f"Unstable on the {r['kind'].lower()} candidate: scores varied by {_whole(r['spread'])} points across repeats.")
    if metrics.get("unreliable_runs"):
        notes.append(f"{metrics['unreliable_runs']} interview(s) hit AI errors and were left out; run again when the AI is not rate-limited.")
    return notes


# --- runs: background job and saved results ------------------------------------------------


def run_benchmark(
    persona_ids: list[str] | None = None,
    repeats: int = 1,
    client: Any = None,
    model: str = GROQ_MODEL,
    progress: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    client = client or groq_client
    chosen = [p for p in PERSONAS if not persona_ids or p.id in persona_ids]
    # A test makes many calls in a row; on the free plan Groq then asks to wait over a minute.
    # Wait up to RATE_LIMIT_WAIT seconds instead of failing (and losing) the interview.
    previous_wait = getattr(client, "max_rate_limit_wait", None)
    if previous_wait is not None:
        client.max_rate_limit_wait = max(previous_wait, RATE_LIMIT_WAIT)
    try:
        return _run(chosen, repeats, client, model, progress)
    finally:
        if previous_wait is not None:
            client.max_rate_limit_wait = previous_wait


def _run(
    chosen: list[Persona],
    repeats: int,
    client: Any,
    model: str,
    progress: Callable[[int, int, str], None] | None,
) -> dict[str, Any]:
    total = len(chosen) * repeats
    runs: list[dict[str, Any]] = []
    started = datetime.now(timezone.utc)
    stopped: str | None = None
    for repeat in range(repeats):
        for persona in chosen:
            if progress:
                progress(len(runs), total, persona.name)
            result = interview_persona(persona, client, model)
            result["repeat"] = repeat + 1
            runs.append(result)
            daily = next((e for e in result["llm_errors"] if "daily" in e), None)
            if daily:  # nothing more will work today: stop instead of failing every interview
                stopped = daily.split(": ", 1)[-1]
                break
        if stopped:
            break
    if progress:
        progress(total, total, "")
    summary = summarize(runs, [p for p in chosen if any(r["persona"] == p.id for r in runs)])
    return {
        "id": started.strftime("%Y%m%d-%H%M%S"),
        "started_at": started.isoformat(),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "model": model,
        "repeats": repeats,
        "personas": [p.id for p in chosen],
        "simulator_model": BENCHMARK_SIMULATOR_MODEL or model,
        "stopped_early": stopped,
        **summary,
        "runs": runs,
    }


def save_result(result: dict[str, Any], directory: Path = BENCHMARK_DIR) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"interviewer-test-{result['id']}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_results(directory: Path = BENCHMARK_DIR) -> list[dict[str, Any]]:
    """Saved runs, newest first."""
    if not directory.exists():
        return []
    results = []
    for path in sorted(directory.glob("interviewer-test-*.json"), reverse=True):
        try:
            results.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            logger.warning("Skipping unreadable benchmark file %s", path)
    return results


class BenchmarkJob:
    """One background run at a time, started from the web app."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.status: dict[str, Any] = {"running": False}

    def start(self, persona_ids: list[str], repeats: int, client: Any = None) -> bool:
        with self.lock:
            if self.status.get("running"):
                return False
            self.status = {
                "running": True, "done": 0, "total": len(persona_ids) * repeats, "current": "",
                "started_at": datetime.now(timezone.utc).isoformat(), "error": None,
            }
        threading.Thread(target=self._run, args=(persona_ids, repeats, client), daemon=True).start()
        return True

    def _progress(self, done: int, total: int, current: str) -> None:
        self.status.update(done=done, total=total, current=current)

    def _run(self, persona_ids: list[str], repeats: int, client: Any) -> None:
        try:
            result = run_benchmark(persona_ids, repeats, client=client, progress=self._progress)
            save_result(result)
            self.status.update(running=False, last_id=result["id"], error=result.get("stopped_early"))
        except Exception as exc:  # report it in the app instead of losing it in a thread
            logger.exception("Interviewer test failed")
            self.status.update(running=False, error=str(exc)[:300])


benchmark_job = BenchmarkJob()


def persona_catalogue() -> list[dict[str, Any]]:
    return [{k: v for k, v in asdict(p).items() if k != "cv"} | {"quick": p.id in QUICK} for p in PERSONAS]


def main() -> None:
    parser = argparse.ArgumentParser(description="Interview simulated candidates and score the interviewer.")
    parser.add_argument("--quick", action="store_true", help=f"only {len(QUICK)} candidates")
    parser.add_argument("--repeats", type=int, default=1, help="interviews per candidate (stability)")
    args = parser.parse_args()
    if not groq_client.available:
        raise SystemExit("No LLM configured: set GROQ_API_KEY in .env")

    def show(done: int, total: int, name: str) -> None:
        if name:
            print(f"[{done + 1}/{total}] interviewing {name}…", flush=True)

    result = run_benchmark(QUICK if args.quick else None, args.repeats, progress=show)
    path = save_result(result)
    m = result["metrics"]
    print(f"\nRank correlation {m['rank_correlation']}, within expected range {m['within_band']}, "
          f"early stops right {m['early_stop_correct']}, follow-ups right {m['follow_up_correct']}")
    for row in result["candidates"]:
        print(f"  {row['kind']:<28} level {row['level']:>3}  score {row['mean']!s:>5}  {'OK' if row['passed'] else 'CHECK'}")
    for note in result["findings"]:
        print(f"- {note}")
    print(f"\nSaved to {path}")


if __name__ == "__main__":
    main()
