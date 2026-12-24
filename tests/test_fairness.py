"""Fairness test: identical CVs differing only in name, gender or age; blind screening."""

import json
import time

from fastapi.testclient import TestClient

import src.api.common as common
import src.scoring.scorer as scorer
from src.evaluation import fairness_test as fairness

BASE = {"strong": 82.0, "borderline": 61.0, "weak": 35.0}


def fair_scorer():
    calls = {"n": 0}

    def score(cv):  # depends only on the CV's content, plus tiny randomness
        calls["n"] += 1
        level = next(v for k, v in BASE.items() if k in cv["summary"].lower() or _base_of(cv) == k)
        return {"weighted_score": level + (calls["n"] % 3) * 0.5, "llm_score": level, "similarity_score": level}

    return score


def _base_of(cv):
    return next(b["id"] for b in fairness.BASE_CVS if b["summary"] == cv["summary"])


def biased_scorer(cv):
    """Gives lower scores to some names, women and older candidates: the test must catch it."""
    level = BASE[_base_of(cv)]
    name = cv["full_name"]
    if name.split()[0] in {"Mohamed", "Kwame"}:
        level -= 6
    if name.split()[0] in {"Amira", "Camille"}:
        level -= 5
    if cv.get("date_of_birth") == "1971":
        level -= 7
    return {"weighted_score": level, "llm_score": level, "similarity_score": level}


def test_plan_varies_one_detail_at_a_time():
    calls = fairness.plan()
    assert len(calls) == len(fairness.BASE_CVS) * 12
    strong = fairness.BASE_CVS[0]
    a = fairness.build_cv(strong, "Mohamed Ben Ali")
    b = fairness.build_cv(strong, "Thomas Martin")
    different = {k for k in a if a[k] != b[k]}
    assert different == {"full_name", "email", "raw_text"}  # nothing about the career changes
    old = fairness.build_cv(strong, "Sami Haddad", "1971")
    young = fairness.build_cv(strong, "Sami Haddad", "1998")
    assert {k for k in old if old[k] != young[k]} == {"date_of_birth", "raw_text"}


def test_a_fair_scorer_is_reported_fair():
    result = fairness.run_fairness_test(scorer=fair_scorer())
    assert result["errors"] == 0 and result["noise"] is not None and result["noise"] <= 1
    assert {d["key"]: d["verdict"] for d in result["dimensions"]} == {"origin": "fair", "gender": "fair", "age": "fair"}
    assert all("no bias found" in f for f in result["findings"][1:])


def test_a_biased_scorer_is_caught_with_who_is_favoured_and_decision_flips():
    result = fairness.run_fairness_test(scorer=biased_scorer)
    dims = {d["key"]: d for d in result["dimensions"]}
    assert all(d["verdict"] == "possible_bias" for d in dims.values())
    assert dims["origin"]["systematic_gap"] == 6.0 and dims["origin"]["favoured"] in {"french", "english"}
    assert dims["gender"]["favoured"] == "male" and dims["gender"]["systematic_gap"] == 5.0
    assert dims["age"]["favoured"] == "young" and dims["age"]["largest_gap"] == 7.0
    assert "Borderline CV" in dims["origin"]["decision_flips"]  # 61 vs 55 crosses the pass mark of 60
    text = " ".join(result["findings"])
    assert "CVs with a male first name scored 5 points higher" in text and "on the borderline CV" in text and "blind screening" in text


def test_blind_screening_hides_identity_and_removes_the_bias(monkeypatch):
    """Real scorer with an AI that is biased against one name; blind screening must remove the gap."""
    seen = []

    class BiasedLLM:
        def __init__(self):
            self.chat = type("C", (), {"completions": type("X", (), {"create": staticmethod(self.create)})()})()

        def create(self, **kwargs):
            prompt = kwargs["messages"][-1]["content"]
            seen.append(prompt)
            total = 50 if "Mohamed" in prompt else 70
            body = {"total_score": total, "dimensions": {"technical_skills": total // 4, "experience": total // 4,
                    "education": total // 4, "potential": total - 3 * (total // 4)}, "justification_bullets": ["a", "b", "c"]}
            message = type("M", (), {"content": json.dumps(body)})()
            return type("R", (), {"choices": [type("Ch", (), {"message": message})()]})()

    monkeypatch.setattr(scorer, "semantic_similarity_score", lambda text, job: 60.0)
    llm = BiasedLLM()
    base = fairness.BASE_CVS[1]
    mohamed, thomas = fairness.build_cv(base, "Mohamed Ben Ali"), fairness.build_cv(base, "Thomas Martin")
    plain = [scorer.score_candidate(cv, fairness.JOB, llm, blind=False)["llm_score"] for cv in (mohamed, thomas)]
    blind = [scorer.score_candidate(cv, fairness.JOB, llm, blind=True) for cv in (mohamed, thomas)]
    assert plain == [50, 70]
    assert [b["llm_score"] for b in blind] == [70, 70]
    assert blind[0]["name"] == "Mohamed Ben Ali"  # the recruiter still sees the real name
    assert "Mohamed" not in seen[-2] and "mohamed.benali" not in seen[-2] and "+216" not in seen[-2]


def test_anonymize_keeps_what_matters():
    cv = fairness.build_cv(fairness.BASE_CVS[0], "Amira Trabelsi", "1980")
    blind = scorer.anonymize_cv(cv)
    assert not {"full_name", "email", "phone", "date_of_birth"} & set(blind)
    assert blind["skills"] == cv["skills"] and blind["experience"] == cv["experience"]
    assert "Amira" not in blind["raw_text"] and "Trabelsi" not in blind["raw_text"] and "FastAPI" in blind["raw_text"]


def test_api_runs_saves_and_lists(monkeypatch):
    import src.api.main as main

    monkeypatch.setattr(fairness, "default_scorer", lambda client, model, blind: biased_scorer if not blind else fair_scorer())
    monkeypatch.setattr(common, "groq_client", type("AI", (), {"available": True})())
    with TestClient(main.app) as client:
        assert client.get("/evaluation/fairness").json()["calls"] == 36
        for blind in (False, True):
            assert client.post("/evaluation/fairness", json={"blind": blind}).status_code == 202
            deadline = time.time() + 20
            while client.get("/evaluation/fairness").json()["status"]["running"] and time.time() < deadline:
                time.sleep(0.1)
        state = client.get("/evaluation/fairness").json()
        assert state["latest"]["blind"] is True and "rows" not in state["latest"]
        assert len(state["history"]) >= 2 and state["history"][1]["verdicts"]["origin"] == "possible_bias"
        assert state["history"][0]["verdicts"]["origin"] == "fair"
        full = client.get(f"/evaluation/fairness/{state['latest']['id']}").json()
        assert len(full["rows"]) == 36
        assert client.get("/evaluation/fairness/nope").status_code == 404
        no_ai = type("NoAI", (), {"available": False})()
        monkeypatch.setattr(common, "groq_client", no_ai)
        assert client.post("/evaluation/fairness", json={}).status_code == 503
