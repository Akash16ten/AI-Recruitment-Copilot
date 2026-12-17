"""Recruiter adds a candidate (manual or from a parsed resume) and applies them to a job."""

from fastapi.testclient import TestClient

NEW_CANDIDATE = {
    "name": "Neha Kulkarni",
    "email": "Neha.Kulkarni@Example.com",
    "location": "Nagpur",
    "years_experience": 3,
    "education": {"degree": "B.Tech", "field": "Computer Science", "institution": "Vidarbha Institute", "year": 2021},
    "skills": ["Python", "FastAPI", "SQL", "REST API", "Git", "Docker", "PostgreSQL", "pytest"],
    "projects": [{"title": "Invoice Service", "description": "FastAPI invoices on PostgreSQL.", "tech": ["FastAPI", "PostgreSQL"]}],
    "resume_text": "Neha Kulkarni ... 3 years of experience",
    "job_id": 1,
}


def test_create_candidate_with_application_appears_in_ranking(client: TestClient, recruiter_headers):
    response = client.post("/candidates", headers=recruiter_headers, json=NEW_CANDIDATE)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["candidate"]["candidate_code"] == "CAND-011"
    assert body["candidate"]["email"] == "neha.kulkarni@example.com"
    assert body["application_id"] is not None

    rows = client.get("/jobs/1/ranking", headers=recruiter_headers).json()["rows"]
    new_row = next(r for r in rows if r["candidate_code"] == "CAND-011")
    assert new_row["status"] == "New"
    assert new_row["application_id"] == body["application_id"]
    assert new_row["fit_label"] == "Strong"  # 5/5 required, strong preferred
    assert len(rows) == 11


def test_create_candidate_without_job_and_sequential_codes(client: TestClient, recruiter_headers):
    body = {**NEW_CANDIDATE, "email": "second@example.com", "job_id": None}
    response = client.post("/candidates", headers=recruiter_headers, json=body)
    assert response.status_code == 201
    assert response.json()["candidate"]["candidate_code"] == "CAND-012"
    assert response.json()["application_id"] is None


def test_create_candidate_validation(client: TestClient, recruiter_headers, candidate_headers):
    assert client.post("/candidates", headers=recruiter_headers, json=NEW_CANDIDATE).status_code == 409  # same email
    fresh = {**NEW_CANDIDATE, "email": "x@example.com"}
    assert client.post("/candidates", headers=recruiter_headers, json={**fresh, "skills": []}).status_code == 422
    assert client.post("/candidates", headers=recruiter_headers, json={**fresh, "education": {"degree": " "}}).status_code == 422
    assert client.post("/candidates", headers=recruiter_headers, json={**fresh, "email": "bad"}).status_code == 422
    assert client.post("/candidates", headers=recruiter_headers, json={**fresh, "job_id": 999}).status_code == 404
    assert client.post("/candidates", headers=candidate_headers, json=fresh).status_code == 403
