"""LangGraph orchestration of the chatbot interview.

The interview is a state machine. Each HTTP call runs the graph for ONE conversation
turn and the graph stops (END) whenever it needs the candidate to speak. The whole
state is a plain JSON-serialisable dict, stored in the database between turns, so an
interview survives an API restart.

    START ─┬─(new interview)──► plan_interview ──► ask_question ──► END (wait for answer)
           │
           └─(answer received)► screen_answer ─┬─(rule hit)──────────────┐
                                               └─► evaluate_answer (LLM) ─┴─► record_answer ─► decide
    decide ─┬─ clarify / redirect ──► clarify ──► END (wait for answer)
            ├─ follow_up ─────────► follow_up ─────► ask_question ─► END
            ├─ next_question ─────► next_question ─► ask_question ─► END
            ├─ end_early ─────────► end_early ─────► final_evaluation ─► closing ─► END
            └─ finish ─────────────────────────────► final_evaluation ─► closing ─► END

Nodes
- plan_interview:   LLM writes 5-7 targeted questions in the CV's language (fallback set if the LLM fails).
- ask_question:     sends the current question (planned or follow-up) to the candidate.
- screen_answer:    fast rules, no LLM: empty answers, "I want to stop", "can you repeat?".
- evaluate_answer:  LLM classifies the intent of the message and scores the answer 0-10.
- record_answer:    stores the scored turn and updates the running counters.
- decide:           the agent's policy. Picks the next action and logs WHY (see InterviewPolicy).
- clarify:          rephrases the question (clarification) or steers back to it (off-topic).
- follow_up:        one probing follow-up when an answer is promising but vague.
- next_question:    moves to the next planned question.
- end_early:        stops the interview (weak answers, unresponsive, misconduct, withdrawal).
- final_evaluation: LLM report: score, impression, strengths, concerns, recommendation.
- closing:          polite closing message adapted to how the interview ended.
"""

import json
import logging
import re
import statistics
import time
from dataclasses import dataclass, field
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from openai import APIStatusError, RateLimitError

from src import config
from src.chatbot.prompts import (
    ANSWER_EVALUATION_SYSTEM_PROMPT,
    CLARIFICATION_SYSTEM_PROMPT,
    END_REASON_LABELS,
    FALLBACK_QUESTIONS,
    FINAL_EVALUATION_SYSTEM_PROMPT,
    LANGUAGE_NAMES,
    MESSAGES,
    QUESTION_GENERATION_SYSTEM_PROMPT,
    TRANSLATION_SYSTEM_PROMPT,
)
from src.llm import compact_cv_for_llm

logger = logging.getLogger(__name__)

Intent = Literal["answer", "clarification_request", "off_topic", "non_answer", "inappropriate", "withdraw"]
Action = Literal["clarify", "redirect", "follow_up", "next_question", "end_early", "finish"]
VALID_INTENTS = {"answer", "clarification_request", "off_topic", "non_answer", "inappropriate", "withdraw"}
EARLY_STOP_REASONS = {"poor_performance", "unresponsive", "inappropriate_conduct", "candidate_withdrew", "max_turns"}
# Endings where the agent's evidence is negative enough to recommend rejection.
REJECT_REASONS = {"poor_performance", "unresponsive", "inappropriate_conduct"}


class InterviewGraphState(TypedDict, total=False):
    # inputs
    candidate_id: Any
    candidate_cv: dict[str, Any]
    job_description: Any
    pending_answer: str | None
    # plan
    language: str  # "en" | "fr" | "ar"
    planned_questions: list[dict[str, Any]]  # {type, competency, question}
    question_index: int  # index of the current planned question
    current: dict[str, Any] | None  # question being asked now (planned or follow-up)
    # conversation
    transcript: list[dict[str, str]]  # {role: assistant|user, content, kind}
    turns: list[dict[str, Any]]  # scored candidate answers
    decisions: list[dict[str, Any]]  # agent decision log (explainability)
    last_message: dict[str, str] | None
    # counters
    clarifications_used: int  # for the current question
    follow_ups_used: int
    non_answer_count: int
    consecutive_low: int
    language_streak: dict[str, Any] | None  # {"lang": "fr", "count": 2}: answers in another language
    # per-turn scratch
    evaluation: dict[str, Any] | None
    next_action: str | None
    # outcome
    complete: bool
    ended_early: bool
    end_reason: str | None
    final_report: dict[str, Any] | None


@dataclass(frozen=True)
class InterviewPolicy:
    """Rules the `decide` node applies. Defaults come from .env (see src/config.py)."""

    max_follow_ups: int = field(default_factory=lambda: config.MAX_FOLLOW_UPS)
    min_answers_before_stop: int = field(default_factory=lambda: config.INTERVIEW_MIN_ANSWERS_BEFORE_STOP)
    early_stop_avg: float = field(default_factory=lambda: config.INTERVIEW_EARLY_STOP_AVG)
    low_score: float = field(default_factory=lambda: config.INTERVIEW_LOW_SCORE)
    max_consecutive_low: int = field(default_factory=lambda: config.INTERVIEW_MAX_CONSECUTIVE_LOW)
    max_non_answers: int = field(default_factory=lambda: config.INTERVIEW_MAX_NON_ANSWERS)
    max_clarifications: int = field(default_factory=lambda: config.INTERVIEW_MAX_CLARIFICATIONS)
    max_turns: int = field(default_factory=lambda: config.INTERVIEW_MAX_TURNS)


# --- rule-based screening (no LLM) -----------------------------------------------------

WITHDRAW_RE = re.compile(
    r"\b(stop|end|quit|cancel|terminate|finish)\b.{0,20}\binterview\b"
    r"|\bi\s*(want|would like|'d like|wanna)\s+to\s+(stop|quit|leave|withdraw)\b"
    r"|\bi'?\s*a?m\s+(not|no longer)\s+interested\b"
    r"|\bi\s+(give up|withdraw)\b"
    r"|arr[êe]ter\s+(l'|l’|cet\s+)?entretien|je\s+(veux|voudrais|souhaite)\s+arr[êe]ter"
    r"|je\s+ne\s+suis\s+plus\s+int[ée]ress[ée]|j'abandonne|je\s+me\s+retire"
    r"|أريد\s+(التوقف|الانسحاب|إنهاء)|أوقف\s+المقابلة|لم\s+أعد\s+مهتم",
    re.IGNORECASE,
)
CLARIFY_RE = re.compile(
    r"what\s+do\s+you\s+mean|(can|could)\s+you\s+(please\s+)?(repeat|rephrase|clarify|explain)"
    r"|i\s+(don'?t|do\s+not|didn'?t|did\s+not)\s+(understand|get)\s+(the|your|this)\s+question"
    r"|repeat\s+the\s+question|what\s+is\s+the\s+question|^\s*(pardon|sorry)\s*\?\s*$"
    r"|je\s+ne\s+comprends\s+pas|je\s+n'ai\s+pas\s+compris|pouvez-vous\s+(reformuler|r[ée]p[ée]ter|clarifier|expliquer)"
    r"|ماذا\s+تقصد|لم\s+أفهم|هل\s+يمكنك\s+(إعادة|توضيح)",
    re.IGNORECASE,
)
DONT_KNOW_RE = re.compile(
    r"\b(i\s+don'?t\s+know|no\s+idea|not\s+sure|no\s+clue|pass|skip)\b|je\s+ne\s+sais\s+pas|aucune\s+id[ée]e|لا\s+أعرف|لا\s+أدري",
    re.IGNORECASE,
)


def _rule_evaluation(intent: Intent, rationale: str) -> dict[str, Any]:
    return {
        "intent": intent,
        "answer_score": 0,
        "needs_follow_up": False,
        "follow_up_question": None,
        "rationale": rationale,
        "source": "rules",
    }


def fallback_evaluation(answer: str) -> dict[str, Any]:
    """Length/content heuristic used when the LLM is unavailable."""
    words = len(answer.split())
    if DONT_KNOW_RE.search(answer) and words <= 12:
        score = 1
    elif words < 5:
        score = 2
    elif words < 15:
        score = 4
    elif words < 40:
        score = 5
    else:
        score = 6
    return {
        "intent": "answer",
        "answer_score": score,
        "needs_follow_up": False,
        "follow_up_question": None,
        "rationale": "Automatic evaluation unavailable (LLM error); length-based placeholder score.",
        "answer_language": detect_language(answer) if words >= 6 else None,
        "source": "fallback",
    }


# --- the graph ---------------------------------------------------------------------------


class InterviewGraph:
    """Builds the LangGraph interview agent around an OpenAI-compatible client."""

    def __init__(
        self,
        client: Any,
        model: str = config.GROQ_MODEL,
        max_retries: int = 3,
        policy: InterviewPolicy | None = None,
    ) -> None:
        self.client = client
        self.model = model
        self.max_retries = max_retries
        self.policy = policy or InterviewPolicy()

    def compile(self):
        graph = StateGraph(InterviewGraphState)
        graph.add_node("plan_interview", self.plan_interview)
        graph.add_node("ask_question", self.ask_question)
        graph.add_node("screen_answer", self.screen_answer)
        graph.add_node("evaluate_answer", self.evaluate_answer)
        graph.add_node("record_answer", self.record_answer)
        graph.add_node("decide", self.decide)
        graph.add_node("clarify", self.clarify)
        graph.add_node("follow_up", self.follow_up)
        graph.add_node("next_question", self.next_question)
        graph.add_node("end_early", self.end_early)
        graph.add_node("final_evaluation", self.final_evaluation)
        graph.add_node("closing", self.closing)

        graph.add_conditional_edges(
            START,
            route_start,
            {"plan_interview": "plan_interview", "screen_answer": "screen_answer"},
        )
        graph.add_edge("plan_interview", "ask_question")
        graph.add_edge("ask_question", END)
        graph.add_conditional_edges(
            "screen_answer",
            route_after_screen,
            {"evaluate_answer": "evaluate_answer", "record_answer": "record_answer"},
        )
        graph.add_edge("evaluate_answer", "record_answer")
        graph.add_edge("record_answer", "decide")
        graph.add_conditional_edges(
            "decide",
            route_after_decision,
            {
                "clarify": "clarify",
                "follow_up": "follow_up",
                "next_question": "next_question",
                "end_early": "end_early",
                "final_evaluation": "final_evaluation",
            },
        )
        graph.add_edge("clarify", END)
        graph.add_edge("follow_up", "ask_question")
        graph.add_edge("next_question", "ask_question")
        graph.add_edge("end_early", "final_evaluation")
        graph.add_edge("final_evaluation", "closing")
        graph.add_edge("closing", END)
        return graph.compile()

    # --- nodes ---------------------------------------------------------------------

    def plan_interview(self, state: InterviewGraphState) -> dict[str, Any]:
        cv = state.get("candidate_cv") or {}
        language = detect_language(str(cv.get("raw_text") or json.dumps(cv, ensure_ascii=False)))
        questions: list[dict[str, Any]] = []
        try:
            payload = self._llm_json(
                [
                    {"role": "system", "content": QUESTION_GENERATION_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": (
                            f"INTERVIEW LANGUAGE: {LANGUAGE_NAMES[language]}\n\n"
                            "STRUCTURED CV:\n"
                            f"{json.dumps(compact_cv_for_llm(cv), ensure_ascii=False)}\n\n"
                            "JOB DESCRIPTION:\n"
                            f"{_json_or_text(state.get('job_description'))}"
                        ),
                    },
                ],
                max_tokens=1200,
                temperature=0.3,
            )
            questions = normalize_questions(payload)
        except Exception as exc:
            logger.warning("Question generation failed; using fallback questions: %s", exc)
        if len(questions) < 5:
            questions.extend(fallback_questions(language)[len(questions) : 5])
        questions = questions[:7]
        return {
            "language": language,
            "planned_questions": questions,
            "question_index": 0,
            "current": {**questions[0], "index": 0},
            "transcript": [],
            "turns": [],
            "decisions": [],
            "clarifications_used": 0,
            "follow_ups_used": 0,
            "non_answer_count": 0,
            "consecutive_low": 0,
            "language_streak": None,
            "complete": False,
            "ended_early": False,
            "end_reason": None,
            "final_report": None,
            "pending_answer": None,
            "evaluation": None,
            "next_action": None,
        }

    def ask_question(self, state: InterviewGraphState) -> dict[str, Any]:
        current = state["current"] or {}
        kind = "follow_up" if current.get("type") == "follow_up" else "question"
        message = {"role": "assistant", "content": current.get("question", ""), "kind": kind}
        return {
            "transcript": [*state.get("transcript", []), message],
            "last_message": message,
            "clarifications_used": 0,
            "pending_answer": None,
            "evaluation": None,
        }

    def screen_answer(self, state: InterviewGraphState) -> dict[str, Any]:
        answer = str(state.get("pending_answer") or "").strip()
        transcript = [*state.get("transcript", []), {"role": "user", "content": answer, "kind": "answer"}]
        words = len(answer.split())
        evaluation = None
        if not re.search(r"\w", answer):
            evaluation = _rule_evaluation("non_answer", "Empty or meaningless answer.")
        elif words <= 25 and WITHDRAW_RE.search(answer):
            evaluation = _rule_evaluation("withdraw", "The candidate asked to stop the interview.")
        elif words <= 20 and CLARIFY_RE.search(answer):
            evaluation = _rule_evaluation("clarification_request", "The candidate asked for clarification.")
        return {"transcript": transcript, "evaluation": evaluation}

    def evaluate_answer(self, state: InterviewGraphState) -> dict[str, Any]:
        answer = str(state.get("pending_answer") or "").strip()
        current = state.get("current") or {}
        try:
            payload = self._llm_json(
                [
                    {"role": "system", "content": ANSWER_EVALUATION_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": (
                            "STRUCTURED CV:\n"
                            f"{json.dumps(compact_cv_for_llm(state.get('candidate_cv') or {}), ensure_ascii=False)}\n\n"
                            "JOB DESCRIPTION:\n"
                            f"{_json_or_text(state.get('job_description'))}\n\n"
                            "CONVERSATION SO FAR:\n"
                            f"{_history(state.get('transcript', [])[:-1])}\n\n"
                            f"CURRENT QUESTION ({current.get('type', 'general')}, checks: {current.get('competency') or 'n/a'}):\n"
                            f"{current.get('question', '')}\n\n"
                            "CANDIDATE'S LATEST MESSAGE:\n"
                            f"{answer}"
                        ),
                    },
                ],
                max_tokens=600,
                temperature=0.1,
            )
            evaluation = normalize_evaluation(payload)
        except Exception as exc:
            logger.warning("Answer evaluation failed; using heuristic score: %s", exc)
            evaluation = fallback_evaluation(answer)
        return {"evaluation": evaluation}

    def record_answer(self, state: InterviewGraphState) -> dict[str, Any]:
        evaluation = dict(state.get("evaluation") or fallback_evaluation(""))
        intent = evaluation["intent"]
        if intent == "clarification_request" and state.get("clarifications_used", 0) >= self.policy.max_clarifications:
            intent = "non_answer"
            evaluation["intent"] = intent
            evaluation["rationale"] = "Asked for clarification again instead of answering."
        updates: dict[str, Any] = {"evaluation": evaluation}
        if intent in {"clarification_request", "withdraw"}:
            return updates  # nothing to score

        current = state.get("current") or {}
        score = float(evaluation["answer_score"]) if intent == "answer" else 0.0
        turn = {
            "index": current.get("index"),
            "question": current.get("question", ""),
            "question_type": current.get("type", "general"),
            "competency": current.get("competency"),
            "answer": str(state.get("pending_answer") or "").strip(),
            "score": score,
            "intent": intent,
            "rationale": evaluation.get("rationale", ""),
        }
        updates["turns"] = [*state.get("turns", []), turn]
        # Weak-answer streak only tracks genuine answers; off-topic/empty replies have their own counter.
        if intent == "answer":
            updates["consecutive_low"] = state.get("consecutive_low", 0) + 1 if score <= self.policy.low_score else 0
            updates["language_streak"] = _next_language_streak(
                state.get("language_streak"),
                state.get("language") or "en",
                evaluation.get("answer_language"),
                turn["answer"],
            )
        updates["non_answer_count"] = state.get("non_answer_count", 0) + (intent in {"off_topic", "non_answer"})
        return updates

    def decide(self, state: InterviewGraphState) -> dict[str, Any]:
        action, reason, end_reason = self._policy_decision(state)
        evaluation = state.get("evaluation") or {}
        entry = {
            "turn": sum(1 for message in state.get("transcript", []) if message["role"] == "user"),
            "question_index": (state.get("current") or {}).get("index"),
            "intent": evaluation.get("intent"),
            "score": evaluation.get("answer_score") if evaluation.get("intent") == "answer" else None,
            "action": action,
            "reason": reason,
        }
        updates: dict[str, Any] = {
            "next_action": action,
            "decisions": [*state.get("decisions", []), entry],
        }
        if end_reason:
            updates["end_reason"] = end_reason
        return updates

    def _policy_decision(self, state: InterviewGraphState) -> tuple[Action, str, str | None]:
        """The agent's conversation policy, in priority order."""
        p = self.policy
        evaluation = state.get("evaluation") or {}
        intent = evaluation.get("intent", "answer")
        current = state.get("current") or {}
        # Performance is judged on genuine answers only (non-answers are handled by rule 3).
        scores = [q["score"] for q in question_scores(state.get("turns", [])) if q["answered"]]
        user_messages = sum(1 for message in state.get("transcript", []) if message["role"] == "user")

        # 1. Hard stops.
        if intent == "withdraw":
            return "end_early", "The candidate asked to stop the interview.", "candidate_withdrew"
        if intent == "inappropriate":
            return "end_early", "Inappropriate or abusive message.", "inappropriate_conduct"
        # 2. Candidate needs the question explained (budget checked in record_answer).
        if intent == "clarification_request":
            return "clarify", "The candidate asked for clarification; rephrasing the question.", None
        # 3. Unresponsive candidate.
        if state.get("non_answer_count", 0) >= p.max_non_answers:
            return (
                "end_early",
                f"{state.get('non_answer_count', 0)} off-topic or empty answers (limit {p.max_non_answers}).",
                "unresponsive",
            )
        # 4. Performance-based early stop.
        if len(scores) >= p.min_answers_before_stop:
            average = statistics.mean(scores)
            if average < p.early_stop_avg:
                return (
                    "end_early",
                    f"Average score {average:.1f}/10 over {len(scores)} answered questions is below {p.early_stop_avg:g}.",
                    "poor_performance",
                )
        if state.get("consecutive_low", 0) >= p.max_consecutive_low:
            return (
                "end_early",
                f"{state.get('consecutive_low', 0)} very weak answers in a row (score <= {p.low_score:g}/10).",
                "poor_performance",
            )
        # 5. Safety cap on conversation length.
        if user_messages >= p.max_turns:
            return "end_early", f"Reached the limit of {p.max_turns} candidate messages.", "max_turns"
        # 6. Off-topic: steer back to the same question once.
        if intent in {"off_topic", "non_answer"} and state.get("clarifications_used", 0) < p.max_clarifications:
            return "redirect", "The answer did not address the question; asking it again.", None
        # 7. Probe a promising but vague answer.
        if (
            evaluation.get("needs_follow_up")
            and evaluation.get("follow_up_question")
            and current.get("type") != "follow_up"
            and state.get("follow_ups_used", 0) < p.max_follow_ups
        ):
            return "follow_up", "Answer was promising but vague; asking one follow-up.", None
        # 8. Continue or finish.
        if state.get("question_index", 0) + 1 < len(state.get("planned_questions", [])):
            return "next_question", "Answer recorded; moving to the next planned question.", None
        return "finish", "All planned questions were covered.", "completed"

    def clarify(self, state: InterviewGraphState) -> dict[str, Any]:
        language = state.get("language") or "en"
        question = (state.get("current") or {}).get("question", "")
        if state.get("next_action") == "redirect":
            content = MESSAGES["redirect"][language].format(question=question)
        else:
            rephrased = question
            try:
                payload = self._llm_json(
                    [
                        {"role": "system", "content": CLARIFICATION_SYSTEM_PROMPT},
                        {"role": "user", "content": f"QUESTION:\n{question}"},
                    ],
                    max_tokens=300,
                    temperature=0.3,
                )
                rephrased = str(payload.get("question") or "").strip() or question
            except Exception as exc:
                logger.warning("Clarification failed; repeating the question: %s", exc)
            content = MESSAGES["rephrase"][language].format(question=rephrased)
        message = {"role": "assistant", "content": content, "kind": "clarification"}
        return {
            "transcript": [*state.get("transcript", []), message],
            "last_message": message,
            "clarifications_used": state.get("clarifications_used", 0) + 1,
            "pending_answer": None,
        }

    def follow_up(self, state: InterviewGraphState) -> dict[str, Any]:
        current = state.get("current") or {}
        question = (state.get("evaluation") or {}).get("follow_up_question") or ""
        return {
            "current": {
                "type": "follow_up",
                "competency": current.get("competency"),
                "question": question,
                "index": current.get("index"),
            },
            "follow_ups_used": state.get("follow_ups_used", 0) + 1,
        }

    def next_question(self, state: InterviewGraphState) -> dict[str, Any]:
        index = state.get("question_index", 0) + 1
        updates: dict[str, Any] = {"question_index": index}
        planned = list(state["planned_questions"])
        streak = state.get("language_streak") or {}
        if streak.get("count", 0) >= 2 and streak.get("lang") in LANGUAGE_NAMES:
            # The candidate keeps answering in another language: continue in theirs.
            target = streak["lang"]
            translated = self._translate([q["question"] for q in planned[index:]], target)
            if translated:
                for offset, text in enumerate(translated):
                    planned[index + offset] = {**planned[index + offset], "question": text}
                updates.update(planned_questions=planned, language=target, language_streak=None)
                updates["decisions"] = [
                    *state.get("decisions", []),
                    {
                        "turn": sum(1 for m in state.get("transcript", []) if m["role"] == "user"),
                        "question_index": index,
                        "intent": None,
                        "score": None,
                        "action": "switch_language",
                        "reason": f"The candidate answers in {LANGUAGE_NAMES[target]}; continuing in that language.",
                    },
                ]
        updates["current"] = {**planned[index], "index": index}
        return updates

    def _translate(self, questions: list[str], target: str) -> list[str] | None:
        if not questions:
            return None
        try:
            payload = self._llm_json(
                [
                    {"role": "system", "content": TRANSLATION_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": f"TARGET LANGUAGE: {LANGUAGE_NAMES[target]}\n\nQUESTIONS:\n"
                        + json.dumps(questions, ensure_ascii=False),
                    },
                ],
                max_tokens=1200,
                temperature=0.1,
            )
        except Exception as exc:
            logger.warning("Question translation failed; keeping the original language: %s", exc)
            return None
        translated = [str(q).strip() for q in payload.get("questions") or [] if str(q).strip()]
        return translated if len(translated) == len(questions) else None

    def end_early(self, state: InterviewGraphState) -> dict[str, Any]:
        return {"ended_early": True}

    def final_evaluation(self, state: InterviewGraphState) -> dict[str, Any]:
        turns = state.get("turns", [])
        end_reason = state.get("end_reason") or "completed"
        ended_early = end_reason in EARLY_STOP_REASONS
        per_question = question_scores(turns)
        average_score = round(statistics.mean(q["score"] for q in per_question) * 10) if per_question else 0

        result = {"interview_score": average_score, "overall_impression": "", "strengths": [], "concerns": []}
        if not turns:
            result["overall_impression"] = "The interview ended before any question was answered."
        else:
            try:
                payload = self._llm_json(
                    [
                        {"role": "system", "content": FINAL_EVALUATION_SYSTEM_PROMPT},
                        {
                            "role": "user",
                            "content": (
                                "STRUCTURED CV:\n"
                                f"{json.dumps(compact_cv_for_llm(state.get('candidate_cv') or {}), ensure_ascii=False)}\n\n"
                                "JOB DESCRIPTION:\n"
                                f"{_json_or_text(state.get('job_description'))}\n\n"
                                "ANSWERS WITH SCORES (0-10):\n"
                                f"{json.dumps(_turns_for_llm(turns), ensure_ascii=False)}\n\n"
                                "SCORE PER QUESTION (best answer incl. follow-up, 0-10):\n"
                                f"{json.dumps([q['score'] for q in per_question])}\n\n"
                                "HOW THE INTERVIEW ENDED:\n"
                                f"{END_REASON_LABELS.get(end_reason, end_reason)} "
                                f"({len(_covered(turns))} of {len(state.get('planned_questions', []))} planned questions covered)"
                            ),
                        },
                    ],
                    max_tokens=700,
                    temperature=0.2,
                )
                result = normalize_final(payload, default_score=average_score)
            except Exception as exc:
                logger.warning("Final evaluation failed; using average answer score: %s", exc)
                result["overall_impression"] = (
                    "Final LLM evaluation unavailable; score is the average of per-answer scores. "
                    "Please review the transcript manually."
                )

        score = result["interview_score"]
        if end_reason in REJECT_REASONS:
            score = min(score, 59)
            recommendation = "reject"
        elif end_reason == "candidate_withdrew":
            recommendation = "hold"  # a person should decide what to do with a withdrawal
        else:
            recommendation = recommendation_from_score(score)

        report = {
            "candidate_id": state.get("candidate_id"),
            "interview_score": score,
            "final_chat_score": score,
            "recommendation": recommendation,
            "overall_impression": result["overall_impression"],
            "strengths": result["strengths"],
            "concerns": result["concerns"],
            "ended_early": ended_early,
            "end_reason": end_reason,
            "end_reason_label": END_REASON_LABELS.get(end_reason, end_reason),
            "questions_planned": len(state.get("planned_questions", [])),
            "questions_covered": len(_covered(turns)),
            "question_scores": per_question,
            "language": state.get("language"),
            "questions_answers": [{"question": t["question"], "answer": t["answer"]} for t in turns],
            "per_question_scores": [
                {
                    "question": t["question"],
                    "type": t.get("question_type"),
                    "competency": t.get("competency"),
                    "answer": t["answer"],
                    "score": t["score"],
                    "intent": t.get("intent"),
                    "rationale": t.get("rationale", ""),
                }
                for t in turns
            ],
            "decisions": state.get("decisions", []),
        }
        return {"final_report": report, "ended_early": ended_early, "end_reason": end_reason}

    def closing(self, state: InterviewGraphState) -> dict[str, Any]:
        language = state.get("language") or "en"
        key = {
            "completed": "closing_complete",
            "max_turns": "closing_complete",
            "candidate_withdrew": "closing_withdrew",
            "inappropriate_conduct": "closing_conduct",
        }.get(state.get("end_reason") or "completed", "closing_early")
        message = {"role": "assistant", "content": MESSAGES[key][language], "kind": "closing"}
        return {
            "transcript": [*state.get("transcript", []), message],
            "last_message": message,
            "complete": True,
            "pending_answer": None,
        }

    # --- LLM helper ----------------------------------------------------------------

    def _llm_json(self, messages: list[dict[str, str]], max_tokens: int, temperature: float) -> dict[str, Any]:
        if self.client is None:
            raise RuntimeError("No LLM client configured.")
        for attempt in range(self.max_retries + 1):
            try:
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    response_format={"type": "json_object"},
                )
                return load_json_object(response.choices[0].message.content or "")
            except (RateLimitError, APIStatusError) as exc:
                if not _is_rate_limit(exc) or attempt >= self.max_retries:
                    raise
                time.sleep(min(10, 2 ** (attempt + 1)))
        raise RuntimeError("LLM request failed after retries")


# --- routers -----------------------------------------------------------------------------


def route_start(state: InterviewGraphState) -> str:
    if state.get("pending_answer") is not None and state.get("planned_questions"):
        return "screen_answer"
    return "plan_interview"


def route_after_screen(state: InterviewGraphState) -> str:
    return "record_answer" if state.get("evaluation") else "evaluate_answer"


def route_after_decision(state: InterviewGraphState) -> str:
    action = state.get("next_action")
    return {
        "clarify": "clarify",
        "redirect": "clarify",
        "follow_up": "follow_up",
        "next_question": "next_question",
        "end_early": "end_early",
    }.get(action or "", "final_evaluation")


# --- normalisation helpers ------------------------------------------------------------------


def normalize_questions(payload: dict[str, Any]) -> list[dict[str, Any]]:
    items = payload.get("questions") if isinstance(payload.get("questions"), list) else []
    questions = []
    for item in items:
        if isinstance(item, dict):
            text = str(item.get("question") or "").strip()
            question_type = str(item.get("type") or "general").strip().lower() or "general"
            competency = str(item.get("competency") or "").strip() or None
        else:
            text, question_type, competency = str(item).strip(), "general", None
        if text:
            if question_type == "follow_up":
                question_type = "general"  # reserved for agent follow-ups
            questions.append({"type": question_type, "competency": competency, "question": text})
    return questions


def normalize_evaluation(payload: dict[str, Any]) -> dict[str, Any]:
    intent = str(payload.get("intent") or "answer").strip().lower()
    if intent not in VALID_INTENTS:
        intent = "answer"
    follow_up = payload.get("follow_up_question")
    needs_follow_up = payload.get("needs_follow_up")
    if isinstance(needs_follow_up, str):
        needs_follow_up = needs_follow_up.strip().lower() in {"true", "yes", "1"}
    # Older prompt format used decision="follow_up".
    if str(payload.get("decision") or "").lower() == "follow_up":
        needs_follow_up = True
    return {
        "intent": intent,
        "answer_score": _clamp(payload.get("answer_score"), 0, 10) if intent == "answer" else 0,
        "needs_follow_up": bool(needs_follow_up) and intent == "answer",
        "follow_up_question": str(follow_up).strip() if follow_up and str(follow_up).strip().lower() != "null" else None,
        "rationale": str(payload.get("rationale") or "").strip(),
        "answer_language": language_code(payload.get("answer_language")),
        "source": "llm",
    }


def normalize_final(payload: dict[str, Any], default_score: int) -> dict[str, Any]:
    raw = payload.get("interview_score", payload.get("final_chat_score"))
    return {
        "interview_score": _clamp(raw, 0, 100) if raw is not None else default_score,
        "overall_impression": str(payload.get("overall_impression") or "").strip(),
        "strengths": _string_list(payload.get("strengths"))[:3],
        "concerns": _string_list(payload.get("concerns"))[:3],
    }


def recommendation_from_score(score: float) -> str:
    if score >= 80:
        return "advance"
    if score >= 60:
        return "hold"
    return "reject"


def detect_language(text: str) -> str:
    if not text:
        return "en"
    arabic = len(re.findall(r"[؀-ۿ]", text))
    letters = len(re.findall(r"[^\W\d_]", text)) or 1
    if arabic / letters > 0.3:
        return "ar"
    lower = f" {text.lower()} "
    french = sum(lower.count(w) for w in (" le ", " la ", " les ", " des ", " et ", " je ", " une ", " pour ", " avec ", "é", "è"))
    english = sum(lower.count(w) for w in (" the ", " and ", " of ", " with ", " for ", " i ", " a ", " to "))
    return "fr" if french > english else "en"


def language_code(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    if not text:
        return None
    if text.startswith(("fr", "fra")) or "français" in text:
        return "fr"
    if text.startswith(("ar", "arab")) or "عرب" in text:
        return "ar"
    if text.startswith(("en", "eng", "ang")):
        return "en"
    return None


def fallback_questions(language: str) -> list[dict[str, Any]]:
    return [
        {"type": qtype, "competency": competency, "question": question}
        for qtype, competency, question in FALLBACK_QUESTIONS.get(language, FALLBACK_QUESTIONS["en"])
    ]


def load_json_object(content: str) -> dict[str, Any]:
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


def question_scores(turns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One score per question: the best genuine answer to it or its follow-up (0 if none)."""
    groups: dict[Any, dict[str, Any]] = {}
    for position, turn in enumerate(turns):
        key = turn.get("index") if turn.get("index") is not None else f"turn-{position}"
        group = groups.setdefault(key, {"index": turn.get("index"), "question": turn.get("question", ""),
                                        "score": 0.0, "answered": False})
        if turn.get("intent") == "answer":
            group["score"] = max(group["score"], float(turn.get("score") or 0)) if group["answered"] else float(turn.get("score") or 0)
            group["answered"] = True
    return list(groups.values())


def _next_language_streak(
    streak: dict[str, Any] | None, interview_language: str, answer_language: str | None, answer: str
) -> dict[str, Any] | None:
    if not answer_language or len(answer.split()) < 4:
        return streak  # too short to tell; keep the current streak
    if answer_language == interview_language:
        return None
    if streak and streak.get("lang") == answer_language:
        return {"lang": answer_language, "count": streak.get("count", 0) + 1}
    return {"lang": answer_language, "count": 1}


def _covered(turns: list[dict[str, Any]]) -> set[Any]:
    return {turn.get("index") for turn in turns if turn.get("index") is not None}


def _turns_for_llm(turns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {k: turn.get(k) for k in ("question", "question_type", "competency", "answer", "score", "intent", "rationale")}
        for turn in turns
    ]


def _history(transcript: list[dict[str, str]], limit: int = 12) -> str:
    lines = []
    for message in transcript[-limit:]:
        speaker = "Interviewer" if message["role"] == "assistant" else "Candidate"
        lines.append(f"{speaker}: {message['content']}")
    return "\n".join(lines) or "(start of interview)"


def _clamp(value: Any, minimum: int, maximum: int) -> int:
    try:
        number = int(round(float(str(value).strip())))
    except (TypeError, ValueError):
        number = minimum
    return max(minimum, min(maximum, number))


def _string_list(value: Any) -> list[str]:
    values = value if isinstance(value, list) else ([value] if value else [])
    return [str(item).strip() for item in values if str(item).strip()]


def _is_rate_limit(exc: Exception) -> bool:
    return isinstance(exc, RateLimitError) or getattr(exc, "status_code", None) == 429


def _json_or_text(value: Any) -> str:
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value or "")
