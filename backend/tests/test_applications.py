"""API tests for ranking, application detail and status updates (uses the seeded test DB)."""

from fastapi.testclient import TestClient
from sqlalchemy import event

from app.database import engine
from app.schemas import ScoreResult
from app.services.scoring import ranking_sort_key

BACKEND_JOB_ID = 1


def _ranking(client: TestClient, headers, job_id: int = BACKEND_JOB_ID, **params):
    response = client.get(f"/jobs/{job_id}/ranking", headers=headers, params=params)
    assert response.status_code == 200
    return response.json()


def _application_id(client: TestClient, headers, code: str, job_id: int = BACKEND_JOB_ID) -> int:
    rows = _ranking(client, headers, job_id)["rows"]
    return next(r["application_id"] for r in rows if r["candidate_code"] == code)


# ---------- ranking ----------
def test_ranking_puts_strong_candidates_top_and_weak_bottom(client: TestClient, recruiter_headers):
    data = _ranking(client, recruiter_headers)
    codes = [r["candidate_code"] for r in data["rows"]]

    assert len(codes) == 10
    assert set(codes[:3]) == {"CAND-001", "CAND-002", "CAND-003"}
    assert set(codes[-3:]) == {"CAND-008", "CAND-009", "CAND-010"}
    assert [r["rank"] for r in data["rows"]] == list(range(1, 11))
    assert data["job"]["weights"] == {
        "required_skills": 50, "preferred_skills": 20, "experience": 20, "education": 10,
    }


def test_ranking_rows_follow_tie_break_order(client: TestClient, recruiter_headers):
    rows = _ranking(client, recruiter_headers)["rows"]
    keys = [
        (-r["total_score"], -r["matched_required_count"], -r["years_experience"], r["candidate_code"])
        for r in rows
    ]
    assert keys == sorted(keys)
    # CAND-001 and CAND-002 tie on 100 with 5/5 required: more experience (CAND-002, 6 yrs) wins.
    assert [r["candidate_code"] for r in rows[:2]] == ["CAND-002", "CAND-001"]


def test_tie_break_key_falls_back_to_experience_then_code():
    result = ScoreResult(
        total_score=80, fit_label="Strong", breakdown=[], matched_required=[], missing_required=[],
        matched_preferred=[], missing_preferred=[], rationale="",
    )
    candidates = [("CAND-B", 3.0), ("CAND-A", 3.0), ("CAND-C", 5.0)]
    ordered = sorted(candidates, key=lambda c: ranking_sort_key(result, c[1], c[0]))
    assert [code for code, _ in ordered] == ["CAND-C", "CAND-A", "CAND-B"]


def test_ranking_status_filter_keeps_overall_rank(client: TestClient, recruiter_headers):
    app_id = _application_id(client, recruiter_headers, "CAND-003")
    client.patch(f"/applications/{app_id}/status", headers=recruiter_headers, json={"status": "Hold"})

    rows = _ranking(client, recruiter_headers, status="Hold")["rows"]
    assert [r["candidate_code"] for r in rows] == ["CAND-003"]
    assert rows[0]["rank"] == 3


def test_ranking_uses_a_constant_number_of_queries(client: TestClient, recruiter_headers):
    statements: list[str] = []

    def _count(*_args) -> None:
        statements.append("q")

    event.listen(engine, "before_cursor_execute", _count)
    try:
        _ranking(client, recruiter_headers)
    finally:
        event.remove(engine, "before_cursor_execute", _count)
    assert len(statements) <= 2  # current user + one joined job/applications/candidates query


def test_ranking_permissions_and_404(client: TestClient, recruiter_headers, candidate_headers):
    assert client.get("/jobs/1/ranking", headers=candidate_headers).status_code == 403
    assert client.get("/jobs/9999/ranking", headers=recruiter_headers).status_code == 404


# ---------- job admin view ----------
def test_job_admin_view_is_recruiter_only(client: TestClient, recruiter_headers, candidate_headers):
    response = client.get("/jobs/1/admin", headers=recruiter_headers)
    assert response.status_code == 200
    assert sum(response.json()["weights"].values()) == 100
    assert response.json()["education_label"] == "Bachelor's"
    assert client.get("/jobs/1/admin", headers=candidate_headers).status_code == 403


# ---------- application detail ----------
def test_application_detail_includes_full_score(client: TestClient, recruiter_headers):
    app_id = _application_id(client, recruiter_headers, "CAND-008")
    detail = client.get(f"/applications/{app_id}", headers=recruiter_headers).json()

    assert detail["candidate"]["candidate_code"] == "CAND-008"
    assert detail["job"]["id"] == BACKEND_JOB_ID
    sql = next(m for m in detail["score"]["matched_required"] if m["skill"] == "sql")
    assert (sql["evidence_type"], sql["source"]) == ("inferred", "MySQL")
    assert len(detail["score"]["breakdown"]) == 4


def test_application_detail_404_and_403(client: TestClient, recruiter_headers, candidate_headers):
    assert client.get("/applications/9999", headers=recruiter_headers).status_code == 404
    assert client.get("/applications/1", headers=candidate_headers).status_code == 403


# ---------- status updates ----------
def test_status_update_sets_updated_by(client: TestClient, recruiter_headers):
    app_id = _application_id(client, recruiter_headers, "CAND-001")
    response = client.patch(
        f"/applications/{app_id}/status", headers=recruiter_headers, json={"status": "Shortlisted"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "Shortlisted"
    assert body["updated_by_name"] == "Riya Kapoor"
    assert body["updated_at"].endswith("Z")

    detail = client.get(f"/applications/{app_id}", headers=recruiter_headers).json()
    assert detail["status"] == "Shortlisted"
    assert detail["updated_by_name"] == "Riya Kapoor"


def test_invalid_status_returns_422(client: TestClient, recruiter_headers):
    response = client.patch("/applications/1/status", headers=recruiter_headers, json={"status": "Hired"})
    assert response.status_code == 422


def test_candidate_cannot_update_status(client: TestClient, candidate_headers):
    response = client.patch("/applications/1/status", headers=candidate_headers, json={"status": "Shortlisted"})
    assert response.status_code == 403


def test_status_update_missing_application_returns_404(client: TestClient, recruiter_headers):
    response = client.patch("/applications/9999/status", headers=recruiter_headers, json={"status": "Hold"})
    assert response.status_code == 404
