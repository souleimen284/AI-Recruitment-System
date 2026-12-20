"""Interview bot facade used by the API.

The conversation logic lives in `interview_graph.py` (a LangGraph state machine).
This class runs one graph turn per call and converts the state to/from JSON so the
API can store it in the database between HTTP requests.
"""

import copy
import logging
from dataclasses import replace
from typing import Any

from src.chatbot.interview_graph import (
    InterviewGraph,
    InterviewGraphState,
    InterviewPolicy,
    detect_language,
)
from src.config import GROQ_MODEL
from src.llm import groq_client

logger = logging.getLogger(__name__)

# Keys only used inside one graph run; not worth persisting.
_TRANSIENT_KEYS = {"pending_answer", "next_action"}


class InterviewBot:
    """Runs the LangGraph interview agent one turn at a time."""

    def __init__(
        self,
        client: Any = groq_client,
        model: str = GROQ_MODEL,
        max_retries: int = 3,
        policy: InterviewPolicy | None = None,
        max_follow_ups: int | None = None,
    ) -> None:
        policy = policy or InterviewPolicy()
        if max_follow_ups is not None:
            policy = replace(policy, max_follow_ups=max_follow_ups)
        self.agent = InterviewGraph(client=client, model=model, max_retries=max_retries, policy=policy)
        self.graph = self.agent.compile()
        self.state: InterviewGraphState | None = None

    # --- conversation -------------------------------------------------------------

    def start_session(
        self,
        candidate_cv: dict[str, Any],
        job_description: str | dict[str, Any],
        candidate_id: str | int | None = None,
    ) -> dict[str, Any]:
        """Plan the interview and return the first question."""
        self.state = self._run(
            {
                "candidate_id": candidate_id or candidate_cv.get("candidate_id") or candidate_cv.get("id"),
                "candidate_cv": candidate_cv,
                "job_description": job_description,
            }
        )
        return self.snapshot()

    def answer(self, answer_text: str) -> dict[str, Any]:
        """Feed one candidate message to the agent and return what it says next."""
        state = self._require_state()
        if state.get("complete"):
            return self.snapshot()
        self.state = self._run({**state, "pending_answer": answer_text})
        return self.snapshot()

    def snapshot(self) -> dict[str, Any]:
        state = self._require_state()
        last = state.get("last_message") or {}
        complete = bool(state.get("complete"))
        kind = last.get("kind")
        return {
            "candidate_id": state.get("candidate_id"),
            "message": last.get("content"),
            "message_type": kind,
            "next_question": None if complete else last.get("content"),
            "follow_up": last.get("content") if kind == "follow_up" else None,
            "complete": complete,
            "ended_early": bool(state.get("ended_early")),
            "end_reason": state.get("end_reason"),
            "progress": self.progress(),
            "report": state.get("final_report"),
        }

    def progress(self) -> dict[str, int]:
        state = self._require_state()
        return {
            "question_number": int(state.get("question_index", 0)) + 1,
            "questions_planned": len(state.get("planned_questions", [])),
            "answers_scored": len(state.get("turns", [])),
        }

    def say(self, text: str, kind: str = "nudge") -> int:
        """Record something the interviewer said outside the graph (e.g. a nudge after silence).

        Returns the position of the message among the interviewer's messages.
        """
        state = self._require_state()
        state["transcript"] = [*state.get("transcript", []), {"role": "assistant", "content": text, "kind": kind}]
        return self.assistant_message_count() - 1

    def assistant_message_count(self) -> int:
        return sum(1 for message in (self.state or {}).get("transcript", []) if message["role"] == "assistant")

    @property
    def language(self) -> str:
        return (self.state or {}).get("language") or "en"

    @property
    def report(self) -> dict[str, Any] | None:
        return (self.state or {}).get("final_report")

    @property
    def messages(self) -> list[dict[str, str]]:
        return list((self.state or {}).get("transcript", []))

    # --- persistence --------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        state = self._require_state()
        return {key: value for key, value in copy.deepcopy(dict(state)).items() if key not in _TRANSIENT_KEYS}

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any],
        client: Any = groq_client,
        candidate_cv: dict[str, Any] | None = None,
        job_description: Any = None,
        **kwargs: Any,
    ) -> "InterviewBot":
        bot = cls(client=client, **kwargs)
        state = dict(data or {})
        if "transcript" not in state:
            state = convert_legacy_state(state)
        if not state.get("candidate_cv") and candidate_cv is not None:
            state["candidate_cv"] = candidate_cv
        if not state.get("job_description") and job_description is not None:
            state["job_description"] = job_description
        bot.state = state  # type: ignore[assignment]
        return bot

    # --- internals ----------------------------------------------------------------

    def _run(self, state: dict[str, Any]) -> InterviewGraphState:
        result = self.graph.invoke(state)
        return {key: value for key, value in result.items() if key not in _TRANSIENT_KEYS}  # type: ignore[return-value]

    def _require_state(self) -> InterviewGraphState:
        if self.state is None:
            raise RuntimeError("Interview session has not been started.")
        return self.state


def convert_legacy_state(data: dict[str, Any]) -> dict[str, Any]:
    """Convert a session saved by the pre-LangGraph bot so it can continue."""
    planned = [
        {
            "type": item.get("type", "general"),
            "competency": item.get("competency"),
            "question": item.get("question", ""),
        }
        for item in data.get("planned_questions") or []
        if isinstance(item, dict)
    ]
    asked = data.get("questions_asked") or []
    answers = data.get("answers_given") or []
    transcript: list[dict[str, str]] = []
    for index, question in enumerate(asked):
        transcript.append({"role": "assistant", "content": question, "kind": "question"})
        if index < len(answers):
            transcript.append({"role": "user", "content": answers[index], "kind": "answer"})
    turns = [
        {
            "index": None,
            "question": item.get("question", ""),
            "question_type": "general",
            "competency": None,
            "answer": item.get("answer", ""),
            "score": float(item.get("score") or 0),
            "intent": "answer",
            "rationale": item.get("rationale", ""),
        }
        for item in data.get("per_question_scores") or []
    ]
    index = int(data.get("question_index") or 0)
    current = {**planned[index], "index": index} if index < len(planned) else None
    last = transcript[-1] if transcript and transcript[-1]["role"] == "assistant" else None
    cv = data.get("candidate_cv") or {}
    return {
        "candidate_id": data.get("candidate_id"),
        "candidate_cv": cv,
        "job_description": data.get("job_description"),
        "language": detect_language(str(cv.get("raw_text") or "")),
        "planned_questions": planned,
        "question_index": index,
        "current": current,
        "transcript": transcript,
        "turns": turns,
        "decisions": [],
        "last_message": last,
        "clarifications_used": 0,
        "follow_ups_used": sum(1 for item in planned if item["type"] == "follow_up"),
        "non_answer_count": 0,
        "consecutive_low": 0,
        "evaluation": None,
        "complete": bool(data.get("complete")),
        "ended_early": False,
        "end_reason": "completed" if data.get("complete") else None,
        "final_report": None,
    }
