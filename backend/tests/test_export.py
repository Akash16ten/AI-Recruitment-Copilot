"""Shortlist CSV export."""

import csv
import io

from fastapi.testclient import TestClient

from app.services.jobs import EXPORT_COLUMNS


def _rows(response) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(response.text)))


def _set_status(client: TestClient, headers, job_id: int, code: str, status: str) -> None:
    rows = client.get(f"/jobs/{job_id}/ranking", headers=headers).json()["rows"]
    app_id = next(r["application_id"] for r in rows if r["candidate_code"] == code)
    assert client.patch(f"/applications/{app_id}/status", headers=headers, json={"status": status}).status_code == 200


def test_empty_export_has_only_the_header(client: TestClient, recruiter_headers):
    response = client.get("/jobs/1/export.csv", headers=recruiter_headers)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    disposition = response.headers["content-disposition"]
    assert "attachment" in disposition and "backend-engineer-python_shortlisted_" in disposition
    assert response.text.splitlines() == [",".join(EXPORT_COLUMNS)]


def test_shortlisted_rows_and_columns(client: TestClient, recruiter_headers):
    _set_status(client, recruiter_headers, 1, "CAND-003", "Shortlisted")
    _set_status(client, recruiter_headers, 1, "CAND-001", "Shortlisted")
    _set_status(client, recruiter_headers, 1, "CAND-009", "Hold")

    response = client.get("/jobs/1/export.csv", headers=recruiter_headers)
    rows = _rows(response)
    assert list(rows[0]) == EXPORT_COLUMNS
    assert [r["candidate_code"] for r in rows] == ["CAND-001", "CAND-003"]  # rank order
    first = rows[0]
    assert first["rank"] == "2" and first["total_score"] == "100.0" and first["fit_label"] == "Strong"
    assert first["status"] == "Shortlisted" and first["updated_by"] == "Riya Kapoor"
    assert first["missing_required"] == "" and "Python" in first["matched_required"]
    assert first["education"].startswith("B.Tech")
    assert first["updated_at"]


def test_status_filter_is_repeatable(client: TestClient, recruiter_headers):
    response = client.get("/jobs/1/export.csv", headers=recruiter_headers, params=[("status", "Shortlisted"), ("status", "Hold")])
    assert {r["candidate_code"] for r in _rows(response)} == {"CAND-001", "CAND-003", "CAND-009"}
    assert "shortlisted-hold" in response.headers["content-disposition"]

    new_only = _rows(client.get("/jobs/1/export.csv", headers=recruiter_headers, params={"status": "New"}))
    assert len(new_only) == 7 and all(r["status"] == "New" for r in new_only)
    assert client.get("/jobs/1/export.csv", headers=recruiter_headers, params={"status": "Maybe"}).status_code == 422


def test_formula_like_names_are_neutralised(client: TestClient, recruiter_headers):
    created = client.post("/candidates", headers=recruiter_headers, json={
        "name": "=HYPERLINK(\"x\")", "email": "formula@example.com", "location": "Pune", "years_experience": 2,
        "education": {"degree": "B.Tech"}, "skills": ["Python"], "job_id": 2,
    })
    assert created.status_code == 201
    _set_status(client, recruiter_headers, 2, created.json()["candidate"]["candidate_code"], "Shortlisted")
    rows = _rows(client.get("/jobs/2/export.csv", headers=recruiter_headers))
    assert rows[0]["name"].startswith("'=")


def test_export_is_recruiter_only(client: TestClient, candidate_headers, recruiter_headers):
    assert client.get("/jobs/1/export.csv", headers=candidate_headers).status_code == 403
    assert client.get("/jobs/1/export.csv").status_code == 401
    assert client.get("/jobs/9999/export.csv", headers=recruiter_headers).status_code == 404
