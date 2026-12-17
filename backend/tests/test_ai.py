"""AI service: template fallback, mocked provider, caching. No real network calls."""

import json

import pytest
from fastapi.testclient import TestClient

from app.services import ai

VALID_AI_JSON = {
    "questions": [
        {"question": "How would you learn FastAPI quickly on the job?", "focus_skill": "FastAPI", "why_asked": "FastAPI missing."},
        {"question": "In 'Food Delivery Backend', how did you design the API?", "focus_skill": "REST API", "why_asked": "Named project."},
        {"question": "An endpoint is slow under load. How do you investigate?", "focus_skill": "SQL", "why_asked": "Role scenario."},
    ]
}


def _application_id(client: TestClient, headers, code: str, job_id: int = 1) -> int:
    rows = client.get(f"/jobs/{job_id}/ranking", headers=headers).json()["rows"]
    return next(r["application_id"] for r in rows if r["candidate_code"] == code)


def _questions(client: TestClient, headers, app_id: int, regenerate: bool = False):
    response = client.post(f"/applications/{app_id}/questions", headers=headers, params={"regenerate": regenerate})
    assert response.status_code == 200, response.text
    return response.json()


def test_provider_refuses_without_api_key():
    with pytest.raises(ai.AIUnavailableError):
        ai.generate_json("hello", ai.InterviewQuestionSet)


def test_no_key_falls_back_to_three_template_questions(client: TestClient, recruiter_headers):
    app_id = _application_id(client, recruiter_headers, "CAND-007")  # missing FastAPI
    body = _questions(client, recruiter_headers, app_id)

    assert body["source"] == "template"
    assert body["cached"] is False
    assert len(body["questions"]) == 3
    q1, q2, q3 = body["questions"]
    assert q1["focus_skill"] == "FastAPI" and "required skill" in q1["why_asked"]
    assert "Food Delivery Backend" in q2["question"] or "Finance Reporting Service" in q2["question"]
    assert "Backend Engineer (Python)" in q3["question"]


def test_template_q1_targets_weakest_area_when_nothing_required_is_missing(client: TestClient, recruiter_headers):
    app_id = _application_id(client, recruiter_headers, "CAND-005")  # REST API only inferred
    q1 = _questions(client, recruiter_headers, app_id, regenerate=True)["questions"][0]
    assert q1["focus_skill"] == "REST API"
    assert "inferred" in q1["why_asked"]


def test_cache_hit_then_regenerate(client: TestClient, recruiter_headers):
    app_id = _application_id(client, recruiter_headers, "CAND-001")
    first = _questions(client, recruiter_headers, app_id)
    second = _questions(client, recruiter_headers, app_id)
    assert second["cached"] is True
    assert second["generated_at"] == first["generated_at"]
    assert second["questions"] == first["questions"]

    regenerated = _questions(client, recruiter_headers, app_id, regenerate=True)
    assert regenerated["cached"] is False
    assert regenerated["generated_at"] != first["generated_at"]

    detail = client.get(f"/applications/{app_id}", headers=recruiter_headers).json()
    assert detail["interview_questions"]["generated_at"] == regenerated["generated_at"]


def test_valid_ai_output_is_used(client: TestClient, recruiter_headers, monkeypatch):
    prompts: list[str] = []

    def fake_generate_json(prompt, schema):
        prompts.append(prompt)
        return VALID_AI_JSON

    monkeypatch.setattr(ai, "generate_json", fake_generate_json)
    app_id = _application_id(client, recruiter_headers, "CAND-007")
    body = _questions(client, recruiter_headers, app_id, regenerate=True)

    assert body["source"] == "ai"
    assert body["questions"] == VALID_AI_JSON["questions"]
    # Guardrails and facts are in the prompt; personal details are not.
    assert "Do not invent" in prompts[0] and "protected attribute" in prompts[0]
    assert "Karthik" not in prompts[0] and "Mumbai" not in prompts[0]


@pytest.mark.parametrize(
    "bad_output",
    [
        json.JSONDecodeError("bad", "doc", 0),
        TimeoutError("took too long"),
        {"unexpected": "shape"},
        {"questions": VALID_AI_JSON["questions"][:2]},  # not exactly 3
        {"questions": [{"question": "", "focus_skill": "", "why_asked": ""}] * 3},
    ],
)
def test_bad_ai_output_falls_back_to_template(client: TestClient, recruiter_headers, monkeypatch, bad_output):
    def fake_generate_json(prompt, schema):
        if isinstance(bad_output, Exception):
            raise bad_output
        return bad_output

    monkeypatch.setattr(ai, "generate_json", fake_generate_json)
    app_id = _application_id(client, recruiter_headers, "CAND-002")
    body = _questions(client, recruiter_headers, app_id, regenerate=True)
    assert body["source"] == "template"
    assert len(body["questions"]) == 3


def test_questions_are_recruiter_only_and_404(client: TestClient, recruiter_headers, candidate_headers):
    assert client.post("/applications/1/questions", headers=candidate_headers).status_code == 403
    assert client.post("/applications/9999/questions", headers=recruiter_headers).status_code == 404


# ---------- Level 3: Q1 priority and focus_skill validation ----------
def test_project_title_as_focus_skill_falls_back_to_template(client: TestClient, recruiter_headers, monkeypatch):
    bad = {"questions": [dict(q) for q in VALID_AI_JSON["questions"]]}
    bad["questions"][1]["focus_skill"] = "Food Delivery Backend"  # a CAND-007 project title
    monkeypatch.setattr(ai, "generate_json", lambda prompt, schema: bad)
    app_id = _application_id(client, recruiter_headers, "CAND-007")
    body = _questions(client, recruiter_headers, app_id, regenerate=True)
    assert body["source"] == "template"
    assert all(q["focus_skill"] != "Food Delivery Backend" for q in body["questions"])


def test_unknown_focus_skill_falls_back_to_template(client: TestClient, recruiter_headers, monkeypatch):
    bad = {"questions": [dict(q) for q in VALID_AI_JSON["questions"]]}
    bad["questions"][2]["focus_skill"] = "Leadership vibes"
    monkeypatch.setattr(ai, "generate_json", lambda prompt, schema: bad)
    app_id = _application_id(client, recruiter_headers, "CAND-007")
    assert _questions(client, recruiter_headers, app_id, regenerate=True)["source"] == "template"


def test_prompt_lists_allowed_focus_skills_and_q1_priority(client: TestClient, recruiter_headers, monkeypatch):
    prompts: list[str] = []

    def fake(prompt, schema):
        prompts.append(prompt)
        return VALID_AI_JSON

    monkeypatch.setattr(ai, "generate_json", fake)
    app_id = _application_id(client, recruiter_headers, "CAND-007")
    assert _questions(client, recruiter_headers, app_id, regenerate=True)["source"] == "ai"
    facts = json.loads(prompts[0].split("Facts:\n", 1)[1])
    assert {"FastAPI", "REST API", "SQL", "Python"} <= set(facts["allowed_focus_skills"])
    assert "Food Delivery Backend" not in facts["allowed_focus_skills"]
    assert "HALF credit" in prompts[0] and "never a\n  project title" in prompts[0]


def _score(**kwargs):
    from app.schemas import MissingSkill, ScoreResult, SkillMatch

    def match(label, evidence_type, source=None, credit=1.0):
        return SkillMatch(skill=label.lower(), label=label, evidence_type=evidence_type, source=source, credit=credit)

    base = {"total_score": 80, "fit_label": "Strong", "breakdown": [], "rationale": "",
            "matched_required": [], "missing_required": [], "matched_preferred": [], "missing_preferred": []}
    base.update({k: [match(*m) if k.startswith("matched") else MissingSkill(skill=m.lower(), label=m) for m in v]
                 for k, v in kwargs.items()})
    return ScoreResult(**base)


def test_template_q1_priority_order():
    # inferred (half-credit) required beats project-only required and missing preferred
    score = _score(
        matched_required=[("Python", "skills"), ("SQL", "project", "Shop API"), ("REST API", "inferred", "FastAPI", 0.5)],
        missing_preferred=["Docker"],
    )
    assert ai._weakest_area(score)[0] == "REST API"
    # then project-only required
    score = _score(matched_required=[("Python", "skills"), ("SQL", "project", "Shop API")], missing_preferred=["Docker"])
    assert ai._weakest_area(score) == ("SQL", "SQL is required but was only seen in the project 'Shop API'.")
    # then missing preferred, even if a preferred skill is only inferred
    score = _score(matched_required=[("Python", "skills")], missing_preferred=["Docker"],
                   matched_preferred=[("AWS", "inferred", "AWS Lambda", 0.5)])
    assert ai._weakest_area(score)[0] == "Docker"
