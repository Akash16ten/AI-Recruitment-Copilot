"""First days: Day-1 schedule, 30-60-90 plan (AI draft + template fallback) and Mark as joined."""

import csv
import io

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.database import SessionLocal
from app.models import ActivityEvent, Application, Notification, User
from app.services import ai
from app.services.onboarding import missing_skills, template_plan

GOOD_PLAN = {
    "days_30": ["Learn the sales data model.", "Meet the analytics team.", "Start a Power BI course."],
    "days_60": ["Build a first dashboard with review.", "Practise Power BI on real data.", "Present findings to the manager."],
    "days_90": ["Own the weekly sales report.", "Suggest one reporting improvement.", "Set next-quarter goals."],
}


def _sneha_app(client: TestClient, headers) -> int:
    return client.get("/me/onboarding", headers=headers).json()["application_id"]


def _notifications(email: str) -> list[str]:
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        return [n.message for n in db.scalars(select(Notification).where(Notification.user_id == user.id))]


def _events(app_id: int) -> list[str]:
    with SessionLocal() as db:
        return [e.event_type for e in db.scalars(select(ActivityEvent).where(ActivityEvent.application_id == app_id))]


def test_plan_created_from_template_on_accept(client: TestClient, recruiter_headers, candidate_headers):
    app_id = _sneha_app(client, candidate_headers)
    body = client.get(f"/applications/{app_id}/onboarding", headers=recruiter_headers).json()
    plan = body["plan"]
    assert plan["buddy_name"] == "Karan Mehta" and plan["source"] == "template"
    day1 = [item["activity"] for item in plan["day1_schedule"]]
    assert day1[0] == "Welcome and HR induction" and any("Laptop handover" in a for a in day1)
    assert any(item["host"] == "Arvind Menon" for item in plan["day1_schedule"])  # manager 1:1
    assert all(3 <= len(plan["plan_30_60_90"][stage]) <= 4 for stage in ("days_30", "days_60", "days_90"))
    after = [t for t in body["tasks"] if t["stage"] == "onboarding"]
    assert {t["title"] for t in after if t["owner"] == "hr"} == {
        "Create company email account", "Assign laptop", "Add to Slack and GitHub", "Assign onboarding buddy"}


def test_template_plan_targets_missing_skills(client: TestClient, candidate_headers):
    app_id = _sneha_app(client, candidate_headers)
    with SessionLocal() as db:
        application = db.get(Application, app_id)
        gaps = missing_skills(application)
        assert gaps, "the seeded candidate has at least one missing skill"
        plan = template_plan(application)
        assert gaps[0] in plan.days_30[1] and gaps[0] in plan.days_60[1]
        no_gaps = template_plan(application, gaps=[])
        assert len(no_gaps.days_30) == 3 and "Data Analyst" in no_gaps.days_30[1]


def test_draft_plan_fallback_and_ai(client: TestClient, recruiter_headers, candidate_headers, monkeypatch):
    app_id = _sneha_app(client, candidate_headers)
    url = f"/applications/{app_id}/onboarding/plan/draft"
    fallback = client.post(url, headers=recruiter_headers).json()
    assert fallback["source"] == "template" and fallback["missing_skills"]

    prompts = []
    monkeypatch.setattr(ai, "generate_json", lambda prompt, schema: prompts.append(prompt) or GOOD_PLAN)
    drafted = client.post(url, headers=recruiter_headers).json()
    assert drafted["source"] == "ai" and drafted["plan"] == GOOD_PLAN
    assert fallback["missing_skills"][0] in prompts[0] and "Never mention scores" in prompts[0]

    too_short = {**GOOD_PLAN, "days_90": ["Only one point."]}
    monkeypatch.setattr(ai, "generate_json", lambda prompt, schema: too_short)
    assert client.post(url, headers=recruiter_headers).json()["source"] == "template"

    # Drafting never saves anything
    assert client.get(f"/applications/{app_id}/onboarding", headers=recruiter_headers).json()["plan"]["source"] == "template"


def test_recruiter_saves_plan_and_candidate_reads_it(client: TestClient, recruiter_headers, candidate_headers):
    app_id = _sneha_app(client, candidate_headers)
    url = f"/applications/{app_id}/onboarding/plan"
    body = {
        "buddy_name": "Neha Gupta",
        "day1_schedule": [{"time": "10:00", "activity": "Welcome coffee", "host": "Neha Gupta"}],
        "plan_30_60_90": {**GOOD_PLAN, "days_30": ["- Learn the sales data model.", "  ", "Meet the team."]},
        "source": "ai",
    }
    assert client.put(url, headers=candidate_headers, json=body).status_code == 403
    assert client.put(url, headers=recruiter_headers, json={**body, "plan_30_60_90": {**GOOD_PLAN, "days_60": [" "]}}).status_code == 422

    saved = client.put(url, headers=recruiter_headers, json=body).json()
    assert saved["buddy_name"] == "Neha Gupta" and saved["source"] == "ai"
    assert saved["plan_30_60_90"]["days_30"] == ["Learn the sales data model.", "Meet the team."]  # cleaned
    assert "plan_updated" in _events(app_id)
    assert "Your first-days plan has been updated." in _notifications("candidate1@demo.com")

    mine = client.get("/me/onboarding", headers=candidate_headers).json()
    assert mine["plan"]["buddy_name"] == "Neha Gupta"
    assert mine["plan"]["day1_schedule"][0]["activity"] == "Welcome coffee"


def test_mark_joined_makes_hired(client: TestClient, recruiter_headers, candidate_headers):
    app_id = _sneha_app(client, candidate_headers)
    before = client.get("/me/onboarding", headers=candidate_headers).json()
    assert all(t["stage"] == "pre_onboarding" for t in before["tasks"])  # after-joining tasks hidden for now

    email_task = next(t for t in client.get(f"/applications/{app_id}/onboarding", headers=recruiter_headers).json()["tasks"]
                      if t["title"] == "Create company email account")
    assert client.post(f"/onboarding/tasks/{email_task['id']}/complete", headers=recruiter_headers).status_code == 409

    url = f"/applications/{app_id}/joined"
    assert client.post(url, headers=candidate_headers, json={}).status_code == 403
    early = client.post(url, headers=recruiter_headers, json={})
    assert early.status_code == 409 and "joined early" in early.json()["detail"]

    joined = client.post(url, headers=recruiter_headers, json={"override": True})
    assert joined.status_code == 200 and joined.json()["application_status"] == "Hired"
    assert client.post(url, headers=recruiter_headers, json={"override": True}).status_code == 409
    assert any("Welcome aboard" in m for m in _notifications("candidate1@demo.com"))
    assert "status_changed" in _events(app_id)

    after = client.get("/me/onboarding", headers=candidate_headers).json()
    assert after["application_status"] == "Hired"
    assert {"Finish your Day-1 tools setup", "Have your first 1:1 with your manager"} <= {t["title"] for t in after["tasks"]}
    assert all(t["owner"] == "candidate" for t in after["tasks"])
    assert client.post(f"/onboarding/tasks/{email_task['id']}/complete", headers=recruiter_headers).status_code == 200

    my_apps = client.get("/me/applications", headers=candidate_headers).json()
    hired = next(a for a in my_apps if a["status"] == "Hired")
    assert hired["status_message"] == "Welcome aboard! 🎉"


def test_hired_status_keeps_ranking_and_export_working(client: TestClient, recruiter_headers):
    ranking = client.get("/jobs/2/ranking", headers=recruiter_headers)
    assert ranking.status_code == 200 and "Hired" in {r["status"] for r in ranking.json()["rows"]}
    only_hired = client.get("/jobs/2/ranking", headers=recruiter_headers, params={"status": "Hired"}).json()["rows"]
    assert [r["candidate_code"] for r in only_hired] == ["CAND-004"]
    export = client.get("/jobs/2/export.csv", headers=recruiter_headers, params={"status": ["Hired", "Shortlisted"]})
    rows = list(csv.DictReader(io.StringIO(export.text)))
    assert export.status_code == 200 and [r["status"] for r in rows if r["candidate_code"] == "CAND-004"] == ["Hired"]


def test_plan_needs_accepted_offer(client: TestClient, recruiter_headers):
    rows = client.get("/jobs/1/ranking", headers=recruiter_headers).json()["rows"]
    app_id = rows[0]["application_id"]
    assert client.post(f"/applications/{app_id}/onboarding/plan/draft", headers=recruiter_headers).status_code == 409
    assert client.post(f"/applications/{app_id}/joined", headers=recruiter_headers, json={"override": True}).status_code == 409
