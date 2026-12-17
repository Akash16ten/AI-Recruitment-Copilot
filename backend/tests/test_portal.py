"""Candidate self-service portal: registration, profile, applying, and strict data hiding."""

from fastapi.testclient import TestClient

FORBIDDEN_KEYS = {"score", "total_score", "fit_label", "rank", "interview_questions", "breakdown", "weights"}

PROFILE = {
    "name": "Neha Kulkarni",
    "location": "Nagpur",
    "years_experience": 3,
    "education": {"degree": "B.Tech", "field": "Computer Science", "institution": "Vidarbha Institute", "year": 2021},
    "skills": ["Python", "FastAPI", "PostgreSQL", "Git"],
    "projects": [{"title": "Invoice Service", "description": "FastAPI invoices.", "tech": ["FastAPI"]}],
}


def _all_keys(value) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _all_keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _all_keys(v)}
    return set()


def _register(client: TestClient, email: str, **extra) -> dict[str, str]:
    body = {"email": email, "password": "Secret@123", "full_name": "Neha Kulkarni", **extra}
    response = client.post("/auth/register", json=body)
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


# ---------- registration ----------
def test_register_always_creates_a_candidate(client: TestClient):
    headers = _register(client, "sneaky@example.com", role="recruiter")
    me = client.get("/auth/me", headers=headers).json()
    assert me["role"] == "candidate"
    assert client.get("/candidates", headers=headers).status_code == 403


def test_register_rejects_duplicates_and_weak_input(client: TestClient):
    _register(client, "dupe@example.com")
    assert client.post("/auth/register", json={"email": "DUPE@example.com", "password": "Secret@123", "full_name": "X Y"}).status_code == 409
    assert client.post("/auth/register", json={"email": "a@example.com", "password": "short", "full_name": "X Y"}).status_code == 422
    assert client.post("/auth/register", json={"email": "not-an-email", "password": "Secret@123", "full_name": "X Y"}).status_code == 422
    assert client.post("/auth/register", json={"email": "recruiter@acevector.demo", "password": "Secret@123", "full_name": "X Y"}).status_code == 409


# ---------- profile ----------
def test_profile_create_read_update(client: TestClient):
    headers = _register(client, "neha@example.com")
    assert client.get("/me/profile", headers=headers).status_code == 404

    created = client.put("/me/profile", headers=headers, json=PROFILE)
    assert created.status_code == 200
    assert created.json()["candidate_code"] == "CAND-011"
    assert created.json()["email"] == "neha@example.com"  # taken from the login, not the form
    assert created.json()["is_complete"] is True

    updated = client.put("/me/profile", headers=headers, json={**PROFILE, "location": "Pune"})
    assert updated.json()["location"] == "Pune"
    assert updated.json()["candidate_code"] == "CAND-011"
    assert client.get("/me/profile", headers=headers).json()["location"] == "Pune"


def test_incomplete_profile_cannot_apply(client: TestClient):
    headers = _register(client, "incomplete@example.com")
    no_profile = client.post("/me/applications", headers=headers, json={"job_id": 1})
    assert no_profile.status_code == 400

    client.put("/me/profile", headers=headers, json={**PROFILE, "skills": [], "education": {"degree": ""}})
    profile = client.get("/me/profile", headers=headers).json()
    assert profile["is_complete"] is False
    assert set(profile["missing_fields"]) == {"skills", "degree"}
    response = client.post("/me/applications", headers=headers, json={"job_id": 1})
    assert response.status_code == 400
    assert "complete your profile" in response.json()["detail"]


# ---------- applying ----------
def test_apply_success_duplicate_and_unknown_job(client: TestClient):
    headers = _register(client, "applicant@example.com")
    client.put("/me/profile", headers=headers, json=PROFILE)

    jobs = client.get("/me/jobs", headers=headers).json()
    assert [j["already_applied"] for j in jobs] == [False, False]

    applied = client.post("/me/applications", headers=headers, json={"job_id": 1})
    assert applied.status_code == 201
    assert applied.json()["status"] == "New"
    assert "being reviewed" in applied.json()["status_message"]

    assert client.post("/me/applications", headers=headers, json={"job_id": 1}).status_code == 409
    assert client.post("/me/applications", headers=headers, json={"job_id": 999}).status_code == 404
    assert [j["already_applied"] for j in client.get("/me/jobs", headers=headers).json()] == [True, False]


def test_my_applications_never_expose_scores(client: TestClient, candidate_headers, recruiter_headers):
    # Give the seeded candidate (CAND-004) cached questions and a status change first.
    client.post("/applications/4/questions", headers=recruiter_headers)
    client.patch("/applications/4/status", headers=recruiter_headers, json={"status": "Shortlisted"})

    apps = client.get("/me/applications", headers=candidate_headers).json()
    assert {a["job_title"] for a in apps} == {"Backend Engineer (Python)", "Data Analyst"}
    # The seeded Data Analyst application has an accepted offer (see seed_data.json "offers").
    assert {"Shortlisted", "Offered"} == {a["status"] for a in apps}
    for path in ("/me/applications", "/me/jobs", "/me/profile", "/me/offers"):
        body = client.get(path, headers=candidate_headers).json()
        assert not (_all_keys(body) & FORBIDDEN_KEYS), path


# ---------- role separation ----------
def test_candidate_cannot_reach_recruiter_endpoints(client: TestClient, candidate_headers):
    for method, path in [
        ("get", "/candidates"),
        ("get", "/jobs/1/ranking"),
        ("get", "/jobs/1/admin"),
        ("get", "/applications/1"),
        ("patch", "/applications/1/status"),
        ("post", "/applications/1/questions"),
        ("post", "/candidates"),
    ]:
        assert getattr(client, method)(path, headers=candidate_headers, **({"json": {"status": "New"}} if method == "patch" else {})).status_code == 403, path


def test_recruiter_cannot_use_candidate_portal(client: TestClient, recruiter_headers):
    assert client.post("/me/applications", headers=recruiter_headers, json={"job_id": 1}).status_code == 403
    assert client.get("/me/applications", headers=recruiter_headers).status_code == 403
    assert client.put("/me/profile", headers=recruiter_headers, json=PROFILE).status_code == 403


def test_profile_update_clears_cached_questions(client: TestClient, recruiter_headers):
    headers = _register(client, "stale@example.com")
    assert client.put("/me/profile", headers=headers, json=PROFILE).status_code == 200
    app_id = client.post("/me/applications", headers=headers, json={"job_id": 1}).json()["application_id"]
    client.post(f"/applications/{app_id}/questions", headers=recruiter_headers)
    assert client.get(f"/applications/{app_id}", headers=recruiter_headers).json()["interview_questions"]

    updated = {**PROFILE, "skills": [*PROFILE["skills"], "Docker"]}
    assert client.put("/me/profile", headers=headers, json=updated).status_code == 200
    assert client.get(f"/applications/{app_id}", headers=recruiter_headers).json()["interview_questions"] is None
