from fastapi.testclient import TestClient


def test_login_success_returns_token_and_role(client: TestClient, recruiter_credentials):
    response = client.post("/auth/login", json=recruiter_credentials)

    assert response.status_code == 200
    body = response.json()
    assert body["access_token"]
    assert body["token_type"] == "bearer"
    assert body["user"]["role"] == "recruiter"
    assert body["user"]["email"] == recruiter_credentials["email"]


def test_login_is_case_insensitive_on_email(client: TestClient, candidate_credentials):
    credentials = {**candidate_credentials, "email": candidate_credentials["email"].upper()}
    assert client.post("/auth/login", json=credentials).status_code == 200


def test_login_wrong_password_returns_401(client: TestClient, recruiter_credentials):
    response = client.post(
        "/auth/login", json={**recruiter_credentials, "password": "not-the-password"}
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Incorrect email or password."


def test_login_unknown_email_returns_401(client: TestClient):
    response = client.post("/auth/login", json={"email": "nobody@demo.com", "password": "x"})
    assert response.status_code == 401


def test_me_returns_current_user(client: TestClient, candidate_headers, candidate_credentials):
    response = client.get("/auth/me", headers=candidate_headers)

    assert response.status_code == 200
    assert response.json()["role"] == "candidate"
    assert response.json()["email"] == candidate_credentials["email"]


def test_missing_or_invalid_token_returns_401(client: TestClient):
    assert client.get("/candidates").status_code == 401
    assert client.get("/jobs", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_candidate_blocked_from_candidates_list(client: TestClient, candidate_headers):
    response = client.get("/candidates", headers=candidate_headers)
    assert response.status_code == 403


def test_recruiter_can_list_candidates(client: TestClient, recruiter_headers):
    response = client.get("/candidates", headers=recruiter_headers)

    assert response.status_code == 200
    candidates = response.json()
    assert len(candidates) == 10
    assert candidates[0]["candidate_code"] == "CAND-001"
    assert "resume_text" not in candidates[0]


def test_recruiter_candidate_detail_and_404(client: TestClient, recruiter_headers):
    detail = client.get("/candidates/10", headers=recruiter_headers)
    assert detail.status_code == 200
    assert detail.json()["candidate_code"] == "CAND-010"  # IDs follow seed order
    assert {a["job_title"] for a in detail.json()["applications"]} == {
        "Backend Engineer (Python)",
        "Data Analyst",
    }
    assert all(a["status"] == "New" for a in detail.json()["applications"])

    assert client.get("/candidates/9999", headers=recruiter_headers).status_code == 404


def test_any_logged_in_user_can_list_jobs(client: TestClient, candidate_headers):
    response = client.get("/jobs", headers=candidate_headers)

    assert response.status_code == 200
    assert {job["title"] for job in response.json()} == {"Backend Engineer (Python)", "Data Analyst"}
    assert "weights" not in response.json()[0]
    assert client.get("/jobs/9999", headers=candidate_headers).status_code == 404
