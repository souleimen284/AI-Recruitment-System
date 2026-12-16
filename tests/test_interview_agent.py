"""Tests for the LangGraph interview agent, using a scripted fake LLM (no API key needed).

Run with:  python -m pytest tests -q
"""

import json
from types import SimpleNamespace

import pytest

from src.chatbot.interview_bot import InterviewBot
from src.chatbot.interview_graph import InterviewPolicy
from src.chatbot.prompts import MESSAGES

CV = {
    "full_name": "Test Candidate",
    "skills": ["Python", "FastAPI", "SQL"],
    "experience": [{"title": "Backend developer", "company": "Acme", "duration_months": 36}],
    "raw_text": "Backend developer with the skills Python, FastAPI and SQL, and three years of experience.",
}
JOB = {"title": "Python Developer", "description": "Build FastAPI services with SQL.", "requirements": {}}
PLANNED = [
    {"type": "technical", "competency": "FastAPI", "question": f"Planned question {i}?"} for i in range(1, 7)
]


class FakeLLM:
    """Answers each prompt type with scripted JSON. Answer keywords drive the evaluation:
    GOOD -> 8/10, WEAK -> 1/10, VAGUE -> 5/10 + follow-up, OFFTOPIC, RUDE."""

    def __init__(self, final_score: int = 85, fail: bool = False) -> None:
        self.final_score = final_score
        self.fail = fail
        self.calls: list[str] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        system = kwargs["messages"][0]["content"]
        user = kwargs["messages"][-1]["content"]
        if self.fail:
            raise ConnectionError("LLM down")
        if "interview designer" in system:
            self.calls.append("plan")
            self.plan_prompt = user
            payload = {"questions": PLANNED}
        elif "Translate each interview question" in system:
            self.calls.append("translate")
            questions = json.loads(user.split("QUESTIONS:\n", 1)[1])
            payload = {"questions": [f"[FR] {q}" for q in questions]}
        elif "interview evaluator" in system:
            self.calls.append("evaluate")
            answer = user.split("CANDIDATE'S LATEST MESSAGE:\n", 1)[1]
            payload = self._evaluate(answer)
        elif "did not understand" in system:
            self.calls.append("clarify")
            payload = {"question": "In simple words: what did you build?"}
        else:
            self.calls.append("final")
            payload = {
                "interview_score": self.final_score,
                "overall_impression": "Scripted impression.",
                "strengths": ["APIs"],
                "concerns": ["Testing"],
            }
        message = SimpleNamespace(content=json.dumps(payload))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    @staticmethod
    def _evaluate(answer: str) -> dict:
        base = {"intent": "answer", "needs_follow_up": False, "follow_up_question": None, "rationale": "scripted",
                "answer_language": "fr" if "[fr]" in answer else "en"}
        if answer.startswith("GOOD"):
            return {**base, "answer_score": 8}
        if answer.startswith("WEAK"):
            return {**base, "answer_score": 1}
        if answer.startswith("VAGUE"):
            return {**base, "answer_score": 5, "needs_follow_up": True, "follow_up_question": "Can you give a concrete example?"}
        if answer.startswith("OFFTOPIC"):
            return {**base, "intent": "off_topic", "answer_score": 0}
        if answer.startswith("RUDE"):
            return {**base, "intent": "inappropriate", "answer_score": 0}
        return {**base, "answer_score": 6}


def make_bot(llm=None, **policy) -> InterviewBot:
    return InterviewBot(client=llm or FakeLLM(), max_retries=0, policy=InterviewPolicy(**policy) if policy else None)


def start(bot: InterviewBot) -> dict:
    return bot.start_session(CV, JOB, candidate_id=1)


def test_complete_interview_with_good_answers():
    bot = make_bot()
    snap = start(bot)
    assert snap["message"] == "Planned question 1?"
    for _ in range(len(PLANNED)):
        snap = bot.answer("GOOD answer with a concrete example")
    assert snap["complete"] and not snap["ended_early"]
    report = snap["report"]
    assert report["end_reason"] == "completed"
    assert report["recommendation"] == "advance"
    assert report["questions_covered"] == len(PLANNED)
    assert report["strengths"] == ["APIs"]
    assert snap["message"] == MESSAGES["closing_complete"]["en"]
    assert [d["action"] for d in report["decisions"]][-1] == "finish"


def test_follow_up_is_asked_once_per_question_and_capped():
    bot = make_bot(max_follow_ups=2)
    start(bot)
    snap = bot.answer("VAGUE answer")
    assert snap["message_type"] == "follow_up"
    assert snap["follow_up"] == "Can you give a concrete example?"
    snap = bot.answer("VAGUE again")  # no follow-up to a follow-up
    assert snap["message"] == "Planned question 2?"
    bot.answer("VAGUE answer")  # second follow-up (limit 2)
    snap = bot.answer("GOOD")
    assert snap["message"] == "Planned question 3?"
    snap = bot.answer("VAGUE answer")  # limit reached: no third follow-up
    assert snap["message"] == "Planned question 4?"
    assert bot.state["follow_ups_used"] == 2


def test_stops_early_when_answers_are_poor():
    llm = FakeLLM(final_score=85)  # the policy must override an optimistic LLM
    bot = make_bot(llm)
    start(bot)
    bot.answer("WEAK")
    bot.answer("WEAK")
    snap = bot.answer("WEAK")
    assert snap["complete"] and snap["ended_early"]
    assert snap["end_reason"] == "poor_performance"
    report = snap["report"]
    assert report["recommendation"] == "reject"
    assert report["interview_score"] <= 59
    assert report["questions_covered"] == 3
    assert snap["message"] == MESSAGES["closing_early"]["en"]


def test_good_start_is_not_stopped_by_one_bad_answer():
    bot = make_bot()
    start(bot)
    bot.answer("GOOD")
    bot.answer("GOOD")
    snap = bot.answer("WEAK")
    assert not snap["complete"]
    assert snap["message"] == "Planned question 4?"


def test_consecutive_weak_answers_stop_the_interview():
    bot = make_bot(min_answers_before_stop=99, max_consecutive_low=3)
    start(bot)
    bot.answer("GOOD")
    bot.answer("WEAK")
    bot.answer("WEAK")
    snap = bot.answer("WEAK")
    assert snap["end_reason"] == "poor_performance"
    assert "in a row" in snap["report"]["decisions"][-1]["reason"]


def test_clarification_then_moves_on_if_asked_again():
    llm = FakeLLM()
    bot = make_bot(llm)
    start(bot)
    snap = bot.answer("Sorry, can you repeat the question?")
    assert snap["message_type"] == "clarification"
    assert "In simple words" in snap["message"]
    assert "evaluate" not in llm.calls  # caught by the rule-based screen, no LLM call
    snap = bot.answer("I don't understand the question")
    assert snap["message"] == "Planned question 2?"  # budget used: counted as a non-answer
    assert bot.state["turns"][-1]["intent"] == "non_answer"


def test_off_topic_redirect_then_unresponsive_stop():
    bot = make_bot(max_non_answers=3)
    start(bot)
    snap = bot.answer("OFFTOPIC what's the weather")
    assert snap["message_type"] == "clarification"
    assert "Planned question 1?" in snap["message"]
    snap = bot.answer("OFFTOPIC still unrelated")
    assert snap["message"] == "Planned question 2?"
    snap = bot.answer("GOOD")
    assert not snap["complete"]  # off-topic replies do not drag down the performance average
    snap = bot.answer("OFFTOPIC again")
    assert snap["complete"] and snap["end_reason"] == "unresponsive"
    assert snap["report"]["recommendation"] == "reject"


def test_candidate_can_withdraw():
    bot = make_bot()
    start(bot)
    bot.answer("GOOD")
    snap = bot.answer("I want to stop the interview please")
    assert snap["complete"] and snap["end_reason"] == "candidate_withdrew"
    assert snap["report"]["recommendation"] == "hold"
    assert snap["message"] == MESSAGES["closing_withdrew"]["en"]


def test_long_answer_mentioning_stopping_is_not_a_withdrawal():
    bot = make_bot()
    start(bot)
    long_answer = "GOOD " + "In my last job we had to stop the interview process for a role and rebuild the hiring API. " * 3
    snap = bot.answer(long_answer)
    assert not snap["complete"]


def test_inappropriate_message_ends_interview():
    bot = make_bot()
    start(bot)
    snap = bot.answer("RUDE this is stupid")
    assert snap["end_reason"] == "inappropriate_conduct"
    assert snap["report"]["recommendation"] == "reject"


def test_state_survives_json_round_trip():
    llm = FakeLLM()
    bot = make_bot(llm)
    start(bot)
    bot.answer("VAGUE answer")
    saved = json.loads(json.dumps(bot.to_dict()))
    restored = InterviewBot.from_dict(saved, client=llm, max_retries=0)
    snap = restored.answer("GOOD concrete example")
    assert snap["message"] == "Planned question 2?"
    assert len(restored.state["turns"]) == 2


def test_legacy_session_can_continue():
    legacy = {
        "candidate_id": 1,
        "candidate_cv": CV,
        "job_description": JOB,
        "planned_questions": [{"type": "technical", "question": q["question"]} for q in PLANNED[:5]],
        "question_index": 1,
        "questions_asked": ["Planned question 1?", "Planned question 2?"],
        "answers_given": ["old answer"],
        "per_question_scores": [{"question": "Planned question 1?", "answer": "old answer", "score": 7, "rationale": ""}],
        "complete": False,
    }
    bot = InterviewBot.from_dict(legacy, client=FakeLLM(), max_retries=0)
    snap = bot.answer("GOOD")
    assert snap["message"] == "Planned question 3?"
    assert len(bot.messages) == 5


def test_works_without_llm_and_in_french():
    french_cv = {
        **CV,
        "raw_text": "Développeur backend avec des compétences en Python et une expérience de trois ans pour les API.",
    }
    bot = InterviewBot(client=FakeLLM(fail=True), max_retries=0)
    snap = bot.start_session(french_cv, JOB, candidate_id=2)
    assert bot.state["language"] == "fr"
    assert "compétence" in snap["message"]
    snap = bot.answer("Je ne sais pas")
    snap = bot.answer("je ne sais pas")
    snap = bot.answer("aucune idée")
    assert snap["end_reason"] == "poor_performance"
    assert snap["message"] == MESSAGES["closing_early"]["fr"]
    assert "unavailable" in snap["report"]["overall_impression"]


def test_max_turns_safety_cap():
    bot = make_bot(max_turns=2)
    start(bot)
    bot.answer("GOOD")
    snap = bot.answer("GOOD")
    assert snap["complete"] and snap["end_reason"] == "max_turns"


@pytest.mark.parametrize("text", ["", "   ", "???"])
def test_empty_answers_are_non_answers(text):
    bot = make_bot()
    start(bot)
    snap = bot.answer(text)
    assert snap["message_type"] == "clarification"
    assert bot.state["non_answer_count"] == 1


def test_interview_language_comes_from_the_cv_not_the_llm():
    llm = FakeLLM()
    bot = make_bot(llm)
    start(bot)
    assert "INTERVIEW LANGUAGE: English" in llm.plan_prompt
    assert bot.state["language"] == "en"


def test_switches_language_when_candidate_keeps_answering_in_another_one():
    llm = FakeLLM()
    bot = make_bot(llm)
    start(bot)
    snap = bot.answer("GOOD [fr] j'ai construit des API avec FastAPI")
    assert snap["message"] == "Planned question 2?"  # one answer is not enough to switch
    snap = bot.answer("GOOD [fr] nous utilisions PostgreSQL et Docker en production")
    assert snap["message"] == "[FR] Planned question 3?"
    assert bot.state["language"] == "fr"
    assert bot.state["decisions"][-1]["action"] == "switch_language"
    while not snap["complete"]:
        snap = bot.answer("GOOD [fr] réponse détaillée avec un exemple concret")
    assert snap["message"] == MESSAGES["closing_complete"]["fr"]


def test_good_follow_up_answer_counts_for_the_question():
    bot = make_bot()
    start(bot)
    bot.answer("VAGUE answer")
    bot.answer("GOOD concrete example after the follow-up")
    from src.chatbot.interview_graph import question_scores
    scores = question_scores(bot.state["turns"])
    assert len(scores) == 1 and scores[0]["score"] == 8


def test_rate_limit_waits_as_long_as_the_provider_asks(monkeypatch):
    import httpx
    import openai
    from src import llm

    slept = []
    monkeypatch.setattr(llm.time, "sleep", slept.append)
    request = httpx.Request("POST", "https://api.groq.com/x")

    def limited(message="Please try again in 6s."):
        return openai.RateLimitError(message, response=httpx.Response(429, request=request), body=None)

    calls = {"n": 0}

    def create(**_):
        calls["n"] += 1
        if calls["n"] < 3:
            raise limited()
        return "ok"

    assert llm.call_with_rate_limit_wait(create, {}, max_wait=60) == "ok"
    assert slept == [6.5, 6.5]

    def always_limited(**_):
        raise limited("Please try again in 40s.")

    with pytest.raises(llm.LLMRateLimitedError):
        llm.call_with_rate_limit_wait(always_limited, {}, max_wait=60)


@pytest.mark.parametrize("text,seconds", [("try again in 6s.", 6), ("try again in 1m2.5s", 62.5), ("try again in 250ms", 0.5)])
def test_retry_after_parsing(text, seconds):
    from src.llm import retry_after_seconds
    assert retry_after_seconds(Exception(text)) == seconds
