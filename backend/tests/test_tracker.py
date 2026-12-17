"""Onboarding tracker metrics, notification isolation, history events, new statuses in compare."""

from datetime import date

from fastapi.testclient import TestClient


def _meera_app(client: TestClient, headers) -> int:
    rows = client.get("/jobs/2/ranking", headers=headers).json()["rows"]
    return next(r["application_id"] for r in rows if r["candidate_code"] == "CAND-010")


def test_tracker_metrics_and_rows(client: TestClient, recruiter_headers, candidate_headers):
    assert client.get("/onboarding/tracker", headers=candidate_headers).status_code == 403
    body = client.get("/onboarding/tracker", headers=recruiter_headers).json()
    assert len(body["rows"]) == 1
    sneha = body["rows"][0]
    assert sneha["candidate_code"] == "CAND-004" and sneha["offer_status"] == "Accepted" and sneha["status"] == "Offered"
    assert sneha["days_to_join"] == 21 and sneha["pending_verifications"] == 1
    assert sneha["pre_onboarding_percent"] == 33  # 4 of 12 pre-onboarding tasks (incl. HR)
    joining = date.fromisoformat(sneha["joining_date"])
    this_month = int((joining.year, joining.month) == (date.today().year, date.today().month))
    assert body["metrics"] == {
        "offers_sent": 1, "accepted": 1, "declined": 0, "joining_this_month": this_month,
        "awaiting_verification": 1, "overdue_tasks": 0, "acceptance_rate": 100,
    }

    # A second offer that is declined: rate drops to 50%. Drafts are not counted.
    app_id = _meera_app(client, recruiter_headers)
    client.patch(f"/applications/{app_id}/status", headers=recruiter_headers, json={"status": "Shortlisted"})
    client.post(f"/applications/{app_id}/offer", headers=recruiter_headers, json={"designation": "Data Analyst", "annual_ctc": 1000000})
    assert client.get("/onboarding/tracker", headers=recruiter_headers).json()["metrics"]["offers_sent"] == 1
    client.post(f"/applications/{app_id}/offer/send", headers=recruiter_headers)
    token = client.post("/auth/login", json={"email": "candidate2@demo.com", "password": "Candidate@123"}).json()["access_token"]
    meera = {"Authorization": f"Bearer {token}"}
    offer_id = client.get("/me/offers", headers=meera).json()[0]["id"]
    assert client.post(f"/me/offers/{offer_id}/decline", headers=meera, json={"reason": "Accepted another role"}).status_code == 200
    metrics = client.get("/onboarding/tracker", headers=recruiter_headers).json()["metrics"]
    assert metrics["offers_sent"] == 2 and metrics["declined"] == 1 and metrics["acceptance_rate"] == 50


def test_notifications_are_private(client: TestClient, recruiter_headers, candidate_headers):
    token = client.post("/auth/login", json={"email": "candidate2@demo.com", "password": "Candidate@123"}).json()["access_token"]
    meera = {"Authorization": f"Bearer {token}"}
    mine = client.get("/me/notifications", headers=meera).json()
    assert mine["unread"] >= 1 and any("offer" in n["message"].lower() for n in mine["items"])
    recruiter = client.get("/me/notifications", headers=recruiter_headers).json()
    assert any("declined" in n["message"] for n in recruiter["items"])
    sneha_ids = {n["id"] for n in client.get("/me/notifications", headers=candidate_headers).json()["items"]}
    assert sneha_ids.isdisjoint({n["id"] for n in mine["items"]})

    other = recruiter["items"][0]["id"]
    assert client.post(f"/notifications/{other}/read", headers=meera).status_code == 404  # not hers
    first = mine["items"][0]["id"]
    assert client.post(f"/notifications/{first}/read", headers=meera).json()["is_read"] is True
    assert client.post("/notifications/read-all", headers=meera).status_code == 204
    assert client.get("/me/notifications", headers=meera).json()["unread"] == 0
    assert client.get("/me/notifications", headers=recruiter_headers).json()["unread"] == recruiter["unread"]
    assert client.get("/me/notifications").status_code == 401


def test_history_events_newest_first(client: TestClient, recruiter_headers, candidate_headers):
    app_id = _meera_app(client, recruiter_headers)
    events = client.get(f"/applications/{app_id}/events", headers=recruiter_headers).json()
    types = [e["event_type"] for e in events]
    assert types[:3] == ["offer_declined", "offer_sent", "offer_created"]
    assert "status_changed" in types and events[-1]["event_type"] == "status_changed"
    assert events[1]["actor_name"] == "Riya Kapoor"
    assert client.get(f"/applications/{app_id}/events", headers=candidate_headers).status_code == 403
    assert client.get("/applications/9999/events", headers=recruiter_headers).status_code == 404


def test_compare_handles_offer_statuses(client: TestClient, recruiter_headers):
    """Compare is built from the ranking rows and each application's detail: both must work."""
    rows = client.get("/jobs/2/ranking", headers=recruiter_headers).json()["rows"]
    assert {"Offered", "Offer Declined"} <= {r["status"] for r in rows}
    for row in rows:
        detail = client.get(f"/applications/{row['application_id']}", headers=recruiter_headers)
        assert detail.status_code == 200 and detail.json()["status"] == row["status"]
