"""Interviewer test: metrics, a full simulated run with a scripted AI, and the API."""

import time

import pytest
from fastapi.testclient import TestClient

import src.api.common as common
from src.evaluation import interview_benchmark as bench
from test_interview_agent import FakeLLM

# What each scripted simulated candidate says; FakeLLM scores answers by their first word.
SCRIPT = {"Sami Ferchichi": "GOOD", "Karim Toumi": "WEAK", "Nadia Gharsalli": "VAGUE", "Youssef Hammami": "OFFTOPIC"}


class ScriptedLLM(FakeLLM):
    """FakeLLM for the interviewer, plus a scripted simulated candidate."""

    def create(self, **kwargs):
        system = kwargs["messages"][0]["content"]
        if "role-playing a job candidate" in system:
            self.calls.append("simulate")
            name = system.split("YOUR CHARACTER: ", 1)[1].split("\n", 1)[0]
            text = f"{SCRIPT.get(name, 'GOOD')} I would answer that with a concrete example from my last job."
            message = type("M", (), {"content": text})()
            return type("R", (), {"choices": [type("C", (), {"message": message})()]})()
        return super().create(**kwargs)


def persona(pid):
    return next(p for p in bench.PERSONAS if p.id == pid)


def test_spearman():
    assert bench.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == 1.0
    assert bench.spearman([1, 2, 3, 4], [40, 30, 20, 10]) == -1.0
    assert bench.spearman([1, 2], [1, 2]) is None  # too few points
    assert bench.spearman([1, 2, 3], [5, 5, 5]) is None  # no variation


def run(pid, score, ended_early=False, follow_ups=0, reliable=True):
    return {"persona": pid, "score": score, "ended_early": ended_early, "follow_ups": follow_ups, "reliable": reliable}


def test_summarize_checks_range_early_stop_follow_ups_and_stability():
    runs = [
        run("expert", 88), run("expert", 92),  # stable and in range
        run("average", 50, follow_ups=1), run("average", 48, follow_ups=0),  # one repeat missed the follow-up
        run("weak", 60), run("weak", 20, ended_early=True),  # too generous on average and missed one early stop
        run("off_topic", 0, ended_early=True, reliable=False),  # AI errors: left out
    ]
    chosen = [persona(p) for p in ("expert", "average", "weak", "off_topic")]
    result = bench.summarize(runs, chosen)
    rows = {r["persona"]: r for r in result["candidates"]}
    assert rows["expert"]["mean"] == 90 and rows["expert"]["in_band"] and rows["expert"]["passed"] and rows["expert"]["spread"] == 4
    assert rows["average"]["follow_up_ok"] is False and not rows["average"]["passed"]
    assert rows["weak"]["mean"] == 40 and rows["weak"]["in_band"] is False and rows["weak"]["stop_ok"] is False
    assert rows["off_topic"]["mean"] is None and rows["off_topic"]["unreliable_runs"] == 1
    m = result["metrics"]
    assert m["rank_correlation"] == 1.0 and m["candidates_scored"] == 3 and m["candidates_passed"] == 1
    assert m["unreliable_runs"] == 1 and m["mean_spread"] == pytest.approx((4 + 2 + 40) / 3, abs=0.1)
    text = " ".join(result["findings"])
    assert "Too generous with the weak" in text and "Should have ended the weak" in text
    assert "no follow-up question to the average" in text and "left out" in text


def test_full_simulated_run_with_scripted_ai():
    llm = ScriptedLLM()
    result = bench.run_benchmark(["expert", "weak", "evasive", "off_topic"], repeats=1, client=llm, model="test-model")
    runs = {r["persona"]: r for r in result["runs"]}
    assert all(r["complete"] and r["reliable"] for r in runs.values())
    assert "simulate" in llm.calls and runs["expert"]["llm_calls"] > 3
    assert not runs["expert"]["ended_early"] and runs["expert"]["answer_scores"][0] == 8
    assert runs["weak"]["ended_early"] and runs["off_topic"]["ended_early"]  # the agent stops hopeless interviews
    assert runs["evasive"]["follow_ups"] >= 1  # vague answers get a follow-up
    assert runs["expert"]["transcript"][0]["role"] == "assistant"
    assert set(result["metrics"]) >= {"rank_correlation", "within_band", "early_stop_correct", "follow_up_correct"}


def test_ai_failures_make_a_run_unreliable():
    result = bench.run_benchmark(["expert"], client=FakeLLM(fail=True), model="test-model")
    only = result["runs"][0]
    assert not only["reliable"] and only["llm_errors"]
    assert result["metrics"]["unreliable_runs"] == 1 and result["metrics"]["candidates_scored"] == 0


def test_api_runs_in_background_and_saves(monkeypatch):
    import src.api.main as main

    monkeypatch.setattr(common, "groq_client", ScriptedLLM())
    monkeypatch.setattr(bench, "QUICK", ["expert", "weak"])
    with TestClient(main.app) as client:
        before = client.get("/evaluation/interviewer").json()
        assert len(before["personas"]) == 12 and not before["status"]["running"]
        started = client.post("/evaluation/interviewer", json={"quick": True, "repeats": 1})
        assert started.status_code == 202 and started.json()["total"] == 2
        deadline = time.time() + 30
        while client.get("/evaluation/interviewer").json()["status"]["running"] and time.time() < deadline:
            time.sleep(0.2)
        state = client.get("/evaluation/interviewer").json()
        assert not state["status"]["running"] and state["status"]["error"] is None
        latest = state["latest"]
        assert latest["personas"] == ["expert", "weak"] and "runs" not in latest and state["history"][0]["id"] == latest["id"]
        full = client.get(f"/evaluation/interviewer/{latest['id']}").json()
        assert len(full["runs"]) == 2 and full["runs"][0]["transcript"]
        assert client.get("/evaluation/interviewer/nope").status_code == 404
        assert client.post("/evaluation/interviewer", json={"repeats": 9}).status_code == 422


def test_api_refuses_a_second_run_and_without_ai(monkeypatch):
    import src.api.main as main

    with TestClient(main.app) as client:
        monkeypatch.setattr(bench.benchmark_job, "status", {"running": True})
        monkeypatch.setattr(common, "groq_client", ScriptedLLM())
        assert client.post("/evaluation/interviewer", json={}).status_code == 409
        no_ai = type("NoAI", (), {"available": False})()
        monkeypatch.setattr(common, "groq_client", no_ai)
        assert client.post("/evaluation/interviewer", json={}).status_code == 503


def test_a_run_waits_longer_on_rate_limits_then_restores_the_setting():
    llm = ScriptedLLM()
    llm.max_rate_limit_wait = 60.0
    seen = []
    original = bench._run

    def spy(*args, **kwargs):
        seen.append(llm.max_rate_limit_wait)
        return original(*args, **kwargs)

    bench._run, saved = spy, bench._run
    try:
        bench.run_benchmark(["expert"], client=llm, model="test-model")
    finally:
        bench._run = saved
    assert seen == [bench.RATE_LIMIT_WAIT] and llm.max_rate_limit_wait == 60.0


def test_simulator_is_told_its_level_and_knowledge_limit():
    llm = ScriptedLLM()
    seen = {}
    real = llm.create

    def capture(**kwargs):
        seen.setdefault("system", kwargs["messages"][0]["content"])
        return real(**kwargs)

    llm.chat.completions.create = capture
    bench.simulate_answer(llm, "m", persona("weak"), [{"role": "assistant", "content": "What is FastAPI?"}])
    assert "YOUR REAL LEVEL FOR THIS JOB: 15/100" in seen["system"] and "KNOWLEDGE LIMIT" in seen["system"]


class DailyLimitLLM(ScriptedLLM):
    """Works for a few calls, then Groq's daily limit is used up."""

    def __init__(self, calls_allowed: int):
        super().__init__()
        self.allowed = calls_allowed

    def create(self, **kwargs):
        self.allowed -= 1
        if self.allowed < 0:
            from src.llm import LLMRateLimitedError

            raise LLMRateLimitedError("Groq's free daily request limit (100) for openai/gpt-oss-120b is used up.")
        return super().create(**kwargs)


def test_a_run_stops_when_the_daily_limit_is_used_up():
    result = bench.run_benchmark(["expert", "weak", "average"], client=DailyLimitLLM(calls_allowed=12), model="m")
    assert len(result["runs"]) == 1 and not result["runs"][0]["reliable"]  # stopped after the first failure
    assert "daily request limit" in result["stopped_early"]


def test_simulator_uses_its_own_model_and_falls_back(monkeypatch):
    monkeypatch.setattr(bench, "BENCHMARK_SIMULATOR_MODEL", "sim-model")
    monkeypatch.setattr(bench, "_unavailable_models", set())
    llm = ScriptedLLM()
    models = []
    real = llm.create

    def record(**kwargs):
        models.append(kwargs["model"])
        if kwargs["model"] == "missing-model":
            raise RuntimeError("Error code: 404 model not found")
        return real(**kwargs)

    llm.chat.completions.create = record
    bench.simulate_answer(llm, "main-model", persona("expert"), [{"role": "assistant", "content": "Hi?"}])
    assert models == ["sim-model"]
    monkeypatch.setattr(bench, "BENCHMARK_SIMULATOR_MODEL", "missing-model")
    models.clear()
    answer = bench.simulate_answer(llm, "main-model", persona("expert"), [{"role": "assistant", "content": "Hi?"}])
    assert models == ["missing-model", "main-model"] and answer.startswith("GOOD")
    models.clear()
    bench.simulate_answer(llm, "main-model", persona("expert"), [{"role": "assistant", "content": "Hi?"}])
    assert models == ["main-model"]  # remembered: no second try on the missing model


def test_scoring_rules_cover_what_the_interviewer_test_found():
    """Rules added after the interviewer test: bluffing, vagueness and generic behavioral answers."""
    from src.chatbot import prompts

    rules = prompts.ANSWER_EVALUATION_SYSTEM_PROMPT if hasattr(prompts, "ANSWER_EVALUATION_SYSTEM_PROMPT") else ""
    rules = rules or next(v for k, v in vars(prompts).items() if isinstance(v, str) and "interview evaluator" in v)
    assert "caps the" in rules and "score at 3" in rules  # technical errors (run 1: bluffer scored 78)
    assert "Evasive answers score at most 4" in rules  # run 2: evasive candidate scored 58
    assert "score at most 5" in rules  # generic behavioral answers
    assert "score 3 or lower" in rules  # vague even when asked directly for specifics
