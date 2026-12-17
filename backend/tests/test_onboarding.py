"""Pre-onboarding checklist: generation, candidate submissions, uploads, HR review, AI suggestions."""

import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.models import Application
from app.services import ai
from app.services.onboarding import start_onboarding

PDF = b"%PDF-1.4\n% fictional demo document\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


@pytest.fixture(scope="module")
def meera_headers(client: TestClient) -> dict[str, str]:
    token = client.post("/auth/login", json={"email": "candidate2@demo.com", "password": "Candidate@123"}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def meera_app(client: TestClient, recruiter_headers, meera_headers) -> int:
    """Meera (CAND-010) gets and accepts a Data Analyst offer."""
    rows = client.get("/jobs/2/ranking", headers=recruiter_headers).json()["rows"]
    app_id = next(r["application_id"] for r in rows if r["candidate_code"] == "CAND-010")
    client.patch(f"/applications/{app_id}/status", headers=recruiter_headers, json={"status": "Shortlisted"})
    client.post(f"/applications/{app_id}/offer", headers=recruiter_headers, json={"designation": "Data Analyst", "annual_ctc": 1000000})
    client.post(f"/applications/{app_id}/offer/send", headers=recruiter_headers)
    offer_id = client.get("/me/offers", headers=meera_headers).json()[0]["id"]
    assert client.post(f"/me/offers/{offer_id}/accept", headers=meera_headers).status_code == 200
    return app_id


def _task(tasks, title):
    return next(t for t in tasks if t["title"].startswith(title))


def _my_tasks(client, headers):
    return client.get("/me/onboarding", headers=headers).json()["tasks"]


def _submit(client, headers, task_id, files=None, **data):
    return client.post(f"/me/onboarding/tasks/{task_id}/submit", headers=headers, data=data, files=files)


def test_seeded_checklist_is_partly_done(client: TestClient, candidate_headers):
    body = client.get("/me/onboarding", headers=candidate_headers).json()
    assert body["job_title"] == "Data Analyst" and body["days_to_join"] == 21
    assert all(t["owner"] == "candidate" for t in body["tasks"])  # HR tasks are hidden
    assert len(body["tasks"]) == 10
    assert body["progress"] == {"total": 10, "complete": 4, "percent": 40}
    assert _task(body["tasks"], "Upload address proof")["status"] == "submitted"
    assert "verified_by" not in body["tasks"][0]


def test_checklist_generated_on_accept_idempotent(client: TestClient, recruiter_headers, meera_app):
    body = client.get(f"/applications/{meera_app}/onboarding", headers=recruiter_headers).json()
    joining = date.fromisoformat(body["offer"]["joining_date"])
    pre = [t for t in body["tasks"] if t["stage"] == "pre_onboarding"]
    later = [t for t in body["tasks"] if t["stage"] == "onboarding"]
    assert len(pre) == 12 and sum(t["owner"] == "hr" for t in pre) == 2
    assert len(later) == 6 and _task(later, "Create company email account")["due_date"] == joining.isoformat()
    assert body["plan"]["day1_schedule"][0]["activity"] == "Welcome and HR induction"
    assert _task(body["tasks"], "Upload ID proof")["due_date"] == (joining - timedelta(days=14)).isoformat()
    accept = _task(body["tasks"], "Accept your offer")
    assert accept["status"] == "done"
    assert body["pre_onboarding_progress"] == {"total": 12, "complete": 1, "percent": 8}

    with SessionLocal() as db:  # calling it again doesn't duplicate anything
        application = db.get(Application, meera_app)
        start_onboarding(db, application)
        db.commit()
    assert len(client.get(f"/applications/{meera_app}/onboarding", headers=recruiter_headers).json()["tasks"]) == 18


def test_simple_tasks_forms_and_acknowledgements(client: TestClient, meera_headers, meera_app):
    tasks = _my_tasks(client, meera_headers)
    elearning = _task(tasks, "Complete the pre-joining")
    assert _submit(client, meera_headers, elearning["id"]).json()["status"] == "done"
    assert _submit(client, meera_headers, elearning["id"]).status_code == 409  # already complete
    assert _submit(client, meera_headers, _task(tasks, "Accept your offer")["id"]).status_code == 409

    form = _task(tasks, "Fill in your personal")
    missing = _submit(client, meera_headers, form["id"], form_answers=json.dumps({"preferred_name": "Meera"}))
    assert missing.status_code == 422 and "Please fill in" in missing.json()["detail"]
    bad_option = {"preferred_name": "Meera", "personal_phone": "1", "emergency_contact_name": "A", "relationship": "Boss", "emergency_phone": "2"}
    assert _submit(client, meera_headers, form["id"], form_answers=json.dumps(bad_option)).status_code == 422
    good = {**bad_option, "relationship": "Parent", "unexpected": "ignored"}
    saved = _submit(client, meera_headers, form["id"], form_answers=json.dumps(good)).json()
    assert saved["status"] == "done" and json.loads(saved["candidate_note"])["relationship"] == "Parent"
    assert "unexpected" not in json.loads(saved["candidate_note"])

    policy = _task(tasks, "Acknowledge the code")
    assert _submit(client, meera_headers, policy["id"]).status_code == 422
    assert _submit(client, meera_headers, policy["id"], acknowledged="true").json()["status"] == "done"


def test_upload_review_cycle(client: TestClient, recruiter_headers, meera_headers, meera_app):
    task_id = _task(_my_tasks(client, meera_headers), "Upload ID proof")["id"]
    assert _submit(client, meera_headers, task_id).status_code == 422  # file required
    wrong = _submit(client, meera_headers, task_id, files={"file": ("id.txt", b"hello there", "text/plain")})
    assert wrong.status_code == 422 and "PDF, JPG or PNG" in wrong.json()["detail"]
    disguised = _submit(client, meera_headers, task_id, files={"file": ("id.pdf", b"MZ not really a pdf", "application/pdf")})
    assert disguised.status_code == 422
    big = _submit(client, meera_headers, task_id, files={"file": ("id.pdf", PDF + b"0" * (5 * 1024 * 1024), "application/pdf")})
    assert big.status_code == 422 and "too large" in big.json()["detail"]

    submitted = _submit(client, meera_headers, task_id, files={"file": ("my_id.pdf", PDF, "application/pdf")}).json()
    assert submitted["status"] == "submitted" and submitted["file_name"] == "my_id.pdf"
    file = client.get(f"/onboarding/tasks/{task_id}/file", headers=recruiter_headers)
    assert file.status_code == 200 and file.content == PDF and file.headers["content-type"] == "application/pdf"
    assert client.get(f"/onboarding/tasks/{task_id}/file", headers=meera_headers).status_code == 403

    changes = client.post(f"/onboarding/tasks/{task_id}/request-changes", headers=recruiter_headers, json={"comment": "Photo is blurry, please re-upload."})
    assert changes.json()["status"] == "needs_changes"
    mine = _task(_my_tasks(client, meera_headers), "Upload ID proof")
    assert mine["status"] == "needs_changes" and mine["hr_comment"] == "Photo is blurry, please re-upload."
    assert _submit(client, meera_headers, task_id).status_code == 422  # needs a new file
    again = _submit(client, meera_headers, task_id, files={"file": ("my_id.png", PNG, "image/png")}).json()
    assert again["status"] == "submitted" and again["hr_comment"] is None

    verified = client.post(f"/onboarding/tasks/{task_id}/verify", headers=recruiter_headers).json()
    assert verified["status"] == "verified"
    assert client.post(f"/onboarding/tasks/{task_id}/verify", headers=recruiter_headers).status_code == 409

    relieving = _task(_my_tasks(client, meera_headers), "Upload previous employment")
    assert _submit(client, meera_headers, relieving["id"], note="This is my first job.").json()["status"] == "submitted"

    events = [e for e in client.get(f"/applications/{meera_app}/onboarding", headers=recruiter_headers).json()["tasks"]]
    assert _task(events, "Upload ID proof")["status"] == "verified"


def test_candidates_cannot_touch_hr_or_others_tasks(client: TestClient, recruiter_headers, candidate_headers, meera_headers, meera_app):
    tasks = client.get(f"/applications/{meera_app}/onboarding", headers=recruiter_headers).json()["tasks"]
    hr_task = next(t for t in tasks if t["owner"] == "hr")
    meera_task = _task(tasks, "Upload address proof")
    assert _submit(client, meera_headers, hr_task["id"]).status_code == 404
    assert _submit(client, candidate_headers, meera_task["id"], note="x").status_code == 404
    for method, path in (
        ("get", f"/applications/{meera_app}/onboarding"),
        ("post", f"/onboarding/tasks/{meera_task['id']}/verify"),
        ("post", f"/applications/{meera_app}/onboarding/suggestions"),
        ("delete", f"/onboarding/tasks/{meera_task['id']}"),
    ):
        assert getattr(client, method)(path, headers=meera_headers).status_code == 403, path
    assert client.get("/me/onboarding", headers=recruiter_headers).status_code == 403


def test_recruiter_task_management(client: TestClient, recruiter_headers, meera_headers, meera_app):
    joining = date.fromisoformat(client.get(f"/applications/{meera_app}/onboarding", headers=recruiter_headers).json()["offer"]["joining_date"])
    created = client.post(f"/applications/{meera_app}/onboarding/tasks", headers=recruiter_headers, json={
        "title": "Install Tableau Desktop", "category": "IT Setup", "due_date": (joining - timedelta(days=2)).isoformat(),
    })
    assert created.status_code == 201 and created.json()["source"] == "custom"
    task_id = created.json()["id"]
    assert any(t["id"] == task_id for t in _my_tasks(client, meera_headers))

    moved = client.patch(f"/onboarding/tasks/{task_id}", headers=recruiter_headers, json={"due_date": (joining - timedelta(days=5)).isoformat()})
    assert moved.json()["due_date"] == (joining - timedelta(days=5)).isoformat()
    assert client.delete(f"/onboarding/tasks/{task_id}", headers=recruiter_headers).status_code == 204
    done_task = _task(_my_tasks(client, meera_headers), "Accept your offer")
    assert client.delete(f"/onboarding/tasks/{done_task['id']}", headers=recruiter_headers).status_code == 409

    tasks = client.get(f"/applications/{meera_app}/onboarding", headers=recruiter_headers).json()["tasks"]
    hr_task = next(t for t in tasks if t["owner"] == "hr")
    assert client.post(f"/onboarding/tasks/{hr_task['id']}/complete", headers=recruiter_headers).json()["status"] == "done"
    assert client.post(f"/onboarding/tasks/{done_task['id']}/complete", headers=recruiter_headers).status_code == 409

    # No accepted offer -> no onboarding actions
    rows = client.get("/jobs/1/ranking", headers=recruiter_headers).json()["rows"]
    assert client.post(f"/applications/{rows[0]['application_id']}/onboarding/tasks", headers=recruiter_headers,
                       json={"title": "Anything", "category": "Forms"}).status_code == 409


def test_task_suggestions_fallback_and_ai(client: TestClient, recruiter_headers, meera_app, monkeypatch):
    fallback = client.post(f"/applications/{meera_app}/onboarding/suggestions", headers=recruiter_headers).json()
    assert fallback["source"] == "template"
    assert [s["title"] for s in fallback["suggestions"]][0] == "Share your preferred SQL client"  # data/analyst rule
    assert len(fallback["suggestions"]) <= 3 and all(s["due_date"] for s in fallback["suggestions"])

    good = {"tasks": [{"title": "Request read access to the sales dashboard", "description": "So you can explore it before Day 1.",
                       "category": "IT Setup", "owner": "hr", "due_offset_days": -3}]}
    prompts = []
    monkeypatch.setattr(ai, "generate_json", lambda prompt, schema: prompts.append(prompt) or good)
    result = client.post(f"/applications/{meera_app}/onboarding/suggestions", headers=recruiter_headers).json()
    assert result["source"] == "ai" and result["suggestions"][0]["owner"] == "hr"
    assert "Upload ID proof" in prompts[0] and "never ask for bank" in prompts[0]

    duplicate = {"tasks": [{"title": "Upload ID proof", "category": "Documents", "owner": "candidate", "due_offset_days": -3}]}
    monkeypatch.setattr(ai, "generate_json", lambda prompt, schema: duplicate)
    assert client.post(f"/applications/{meera_app}/onboarding/suggestions", headers=recruiter_headers).json()["source"] == "template"

    # Ticking a suggestion adds it as an AI-sourced task
    added = client.post(f"/applications/{meera_app}/onboarding/tasks", headers=recruiter_headers,
                        json={"title": good["tasks"][0]["title"], "category": "IT Setup", "owner": "hr", "source": "ai"})
    assert added.json()["source"] == "ai"


def test_no_onboarding_before_acceptance(client: TestClient):
    token = client.post("/auth/register", json={"email": "fresh.onboarding@example.com", "password": "Secret@123", "full_name": "Fresh Person"}).json()["access_token"]
    response = client.get("/me/onboarding", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200 and response.json() is None
