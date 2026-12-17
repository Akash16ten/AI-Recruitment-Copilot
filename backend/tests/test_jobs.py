"""Job management: create, edit, open/close, validation, and live re-ranking."""

from fastapi.testclient import TestClient

from tests.test_portal import PROFILE, _register

NEW_JOB = {
    "title": "Platform Engineer",
    "department": "Engineering",
    "location": "Remote (India)",
    "description": "Keep our services running smoothly.",
    "required_skills": ["Python", "Docker", "Postgres"],  # "Postgres" is an alias
    "preferred_skills": ["Kubernetes", "AWS", "python"],  # duplicate of a required skill
    "min_experience_years": 2,
    "education_level": "bachelor",
    "weights": {"required_skills": 40, "preferred_skills": 30, "experience": 20, "education": 10},
}


def _create(client: TestClient, headers, **overrides) -> dict:
    response = client.post("/jobs", headers=headers, json={**NEW_JOB, **overrides})
    assert response.status_code == 201, response.text
    return response.json()


def _put(client: TestClient, headers, job: dict, **changes):
    fields = ("title", "department", "location", "description", "required_skills", "preferred_skills",
              "min_experience_years", "education_level", "weights")
    return client.put(f"/jobs/{job['id']}", headers=headers, json={**{f: job[f] for f in fields}, **changes})


def _ranking(client: TestClient, headers, job_id: int) -> list[dict]:
    return client.get(f"/jobs/{job_id}/ranking", headers=headers).json()["rows"]


def test_create_job_normalizes_skills_and_keeps_weights(client: TestClient, recruiter_headers):
    job = _create(client, recruiter_headers)
    assert job["required_skills"] == ["python", "docker", "postgresql"]
    assert job["preferred_skills"] == ["kubernetes", "aws"]  # duplicate of required dropped
    assert job["skill_labels"]["postgresql"] == "PostgreSQL"
    assert job["weights"] == NEW_JOB["weights"]
    assert job["is_active"] is True
    assert job["education_label"] == "Bachelor's"

    manage = {j["id"]: j for j in client.get("/jobs/manage", headers=recruiter_headers).json()}
    assert manage[job["id"]]["applicant_count"] == 0
    assert manage[1]["applicant_count"] == 10


def test_create_without_weights_uses_defaults(client: TestClient, recruiter_headers):
    job = _create(client, recruiter_headers, title="Default Weights Job", weights=None)
    assert job["weights"] == {"required_skills": 50, "preferred_skills": 20, "experience": 20, "education": 10}


def test_invalid_jobs_get_friendly_422(client: TestClient, recruiter_headers):
    cases = {
        "weights": ({"weights": {"required_skills": 50, "preferred_skills": 20, "experience": 20, "education": 0}}, "add up to 100"),
        "negative": ({"weights": {"required_skills": 110, "preferred_skills": -10, "experience": 0, "education": 0}}, "non-negative"),
        "keys": ({"weights": {"required_skills": 100}}, "cover exactly"),
        "education": ({"education_level": "high school"}, "education level"),
        "skills": ({"required_skills": [" ", ""]}, "at least one required skill"),
        "title": ({"title": "   "}, "title"),
        "experience": ({"min_experience_years": -1}, "Minimum experience"),
    }
    for name, (override, message) in cases.items():
        response = client.post("/jobs", headers=recruiter_headers, json={**NEW_JOB, **override})
        assert response.status_code == 422, name
        detail = response.json()["detail"]
        assert isinstance(detail, str) and message in detail, (name, detail)


def test_form_options(client: TestClient, recruiter_headers):
    options = client.get("/jobs/form-options", headers=recruiter_headers).json()
    labels = {o["value"]: o["label"] for o in options["skills"]}
    assert labels["rest api"] == "REST API" and labels["unit testing"] == "Unit testing"
    assert [o["value"] for o in options["education_levels"]] == ["diploma", "bachelor", "master", "phd"]
    assert sum(options["default_weights"].values()) == 100


def test_job_management_is_recruiter_only(client: TestClient, candidate_headers):
    assert client.post("/jobs", headers=candidate_headers, json=NEW_JOB).status_code == 403
    assert client.put("/jobs/1", headers=candidate_headers, json=NEW_JOB).status_code == 403
    assert client.patch("/jobs/1/active", headers=candidate_headers, json={"is_active": False}).status_code == 403
    assert client.get("/jobs/manage", headers=candidate_headers).status_code == 403
    assert client.get("/jobs/form-options", headers=candidate_headers).status_code == 403


def test_unknown_job_404(client: TestClient, recruiter_headers):
    assert client.put("/jobs/9999", headers=recruiter_headers, json=NEW_JOB).status_code == 404
    assert client.patch("/jobs/9999/active", headers=recruiter_headers, json={"is_active": False}).status_code == 404


def test_closed_job_is_hidden_from_candidates_and_blocks_applying(client: TestClient, recruiter_headers):
    job = _create(client, recruiter_headers, title="Short-lived Role")
    headers = _register(client, "closing@example.com")
    assert client.put("/me/profile", headers=headers, json=PROFILE).status_code == 200
    assert job["id"] in [j["id"] for j in client.get("/me/jobs", headers=headers).json()]

    closed = client.patch(f"/jobs/{job['id']}/active", headers=recruiter_headers, json={"is_active": False})
    assert closed.status_code == 200 and closed.json()["is_active"] is False

    assert job["id"] not in [j["id"] for j in client.get("/me/jobs", headers=headers).json()]
    assert job["id"] not in [j["id"] for j in client.get("/jobs", headers=headers).json()]
    assert client.post("/me/applications", headers=headers, json={"job_id": job["id"]}).status_code == 404
    # The recruiter still sees it (marked closed in the UI)
    assert job["id"] in [j["id"] for j in client.get("/jobs", headers=recruiter_headers).json()]

    client.patch(f"/jobs/{job['id']}/active", headers=recruiter_headers, json={"is_active": True})
    assert client.post("/me/applications", headers=headers, json={"job_id": job["id"]}).status_code == 201


def test_editing_skills_reranks_and_clears_cached_questions(client: TestClient, recruiter_headers):
    job = client.get("/jobs/1/admin", headers=recruiter_headers).json()
    before = {r["candidate_code"]: r for r in _ranking(client, recruiter_headers, 1)}
    assert before["CAND-007"]["matched_required_count"] == 4  # missing FastAPI

    app_id = before["CAND-007"]["application_id"]
    client.post(f"/applications/{app_id}/questions", headers=recruiter_headers)
    assert client.get(f"/applications/{app_id}", headers=recruiter_headers).json()["interview_questions"]

    # Weights only: ranking changes, questions stay cached (the prompt doesn't use weights).
    response = _put(client, recruiter_headers, job, weights={"required_skills": 70, "preferred_skills": 10, "experience": 10, "education": 10})
    assert response.status_code == 200, response.text
    after_weights = {r["candidate_code"]: r for r in _ranking(client, recruiter_headers, 1)}
    assert after_weights["CAND-007"]["total_score"] != before["CAND-007"]["total_score"]
    assert client.get(f"/applications/{app_id}", headers=recruiter_headers).json()["interview_questions"]

    # Drop FastAPI from the required skills: CAND-007 now meets all of them, cache cleared.
    required = [s for s in job["required_skills"] if s != "fastapi"]
    response = _put(client, recruiter_headers, job, required_skills=required)
    assert response.status_code == 200, response.text
    after_skills = {r["candidate_code"]: r for r in _ranking(client, recruiter_headers, 1)}
    assert after_skills["CAND-007"]["matched_required_count"] == after_skills["CAND-007"]["total_required"]
    assert after_skills["CAND-007"]["total_score"] > before["CAND-007"]["total_score"]
    assert client.get(f"/applications/{app_id}", headers=recruiter_headers).json()["interview_questions"] is None

    # Put Job 1 back the way it was for any later assertions in this module.
    assert _put(client, recruiter_headers, job).status_code == 200
    restored = {r["candidate_code"]: r["total_score"] for r in _ranking(client, recruiter_headers, 1)}
    assert restored == {code: r["total_score"] for code, r in before.items()}
