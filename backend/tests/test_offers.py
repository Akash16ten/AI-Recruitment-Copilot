"""Offer letters: draft/validate/render/send/withdraw, candidate accept/decline, PDF, access."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.database import SessionLocal
from app.models import ActivityEvent, Notification, Offer, User
from app.services.offers import format_inr

DATA_ANALYST = 2


@pytest.fixture(scope="module")
def meera_headers(client: TestClient) -> dict[str, str]:  # candidate2 -> CAND-010
    token = client.post("/auth/login", json={"email": "candidate2@demo.com", "password": "Candidate@123"}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _app_id(client, headers, code, job_id=DATA_ANALYST):
    rows = client.get(f"/jobs/{job_id}/ranking", headers=headers).json()["rows"]
    return next(r["application_id"] for r in rows if r["candidate_code"] == code)


def _shortlist(client, headers, app_id):
    assert client.patch(f"/applications/{app_id}/status", headers=headers, json={"status": "Shortlisted"}).status_code == 200


def _offer(client, headers, app_id, **overrides):
    body = {"designation": "Data Analyst", "annual_ctc": 1200000, "reporting_manager": "Arvind Menon",
            "additional_terms": "Hybrid, 3 days in office.", **overrides}
    return client.post(f"/applications/{app_id}/offer", headers=headers, json=body)


def _events(app_id):
    with SessionLocal() as db:
        return [e.event_type for e in db.scalars(select(ActivityEvent).where(ActivityEvent.application_id == app_id))]


def _notifications(email):
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        return [n.message for n in db.scalars(select(Notification).where(Notification.user_id == user.id))]


def test_format_inr():
    assert format_inr(1200000) == "₹12,00,000"
    assert format_inr(950000) == "₹9,50,000"
    assert format_inr(12345678.4) == "₹1,23,45,678"
    assert format_inr(999) == "₹999"


def test_offer_needs_shortlist_and_validates(client: TestClient, recruiter_headers):
    app_id = _app_id(client, recruiter_headers, "CAND-005")
    panel = client.get(f"/applications/{app_id}/offer", headers=recruiter_headers).json()
    assert panel["offer"] is None and panel["can_edit"] is False and "Shortlist" in panel["reason"]
    assert panel["defaults"]["designation"] == "Data Analyst"
    assert panel["defaults"]["joining_date"] == (date.today() + timedelta(days=30)).isoformat()
    assert panel["defaults"]["offer_expiry_date"] == (date.today() + timedelta(days=7)).isoformat()
    assert _offer(client, recruiter_headers, app_id).status_code == 409

    _shortlist(client, recruiter_headers, app_id)
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    bad = {
        "ctc": ({"annual_ctc": 0}, "CTC"),
        "joining": ({"joining_date": date.today().isoformat()}, "joining date must be in the future"),
        "expiry": ({"joining_date": tomorrow, "offer_expiry_date": tomorrow}, "expire before the joining date"),
    }
    for name, (override, message) in bad.items():
        response = _offer(client, recruiter_headers, app_id, **override)
        assert response.status_code == 422 and message in response.json()["detail"], name


def test_draft_renders_template_and_can_be_edited(client: TestClient, recruiter_headers):
    app_id = _app_id(client, recruiter_headers, "CAND-005")  # shortlisted above
    offer = _offer(client, recruiter_headers, app_id).json()
    letter = offer["letter_text"]
    assert offer["status"] == "Draft" and offer["probation_months"] == 6
    assert "{" not in letter and "}" not in letter
    for text in ("Vikram Singh", "Data Analyst", "₹12,00,000", "Arvind Menon", "AceVector (Prototype)",
                 "Hybrid, 3 days in office.", "6 months"):
        assert text in letter, text
    assert offer["annual_ctc_text"] == "₹12,00,000"

    edited = _offer(client, recruiter_headers, app_id, letter_text=letter + "\nP.S. Welcome!").json()
    assert edited["letter_text"].endswith("P.S. Welcome!")
    assert _events(app_id).count("offer_created") == 1


def test_pdf_send_withdraw(client: TestClient, recruiter_headers, candidate_headers):
    app_id = _app_id(client, recruiter_headers, "CAND-005")
    pdf = client.get(f"/applications/{app_id}/offer/pdf", headers=recruiter_headers)
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")

    sent = client.post(f"/applications/{app_id}/offer/send", headers=recruiter_headers).json()
    assert sent["status"] == "Sent" and sent["sent_at"]
    detail = client.get(f"/applications/{app_id}", headers=recruiter_headers).json()
    assert detail["status"] == "Offered"
    assert client.post(f"/applications/{app_id}/offer/send", headers=recruiter_headers).status_code == 409
    assert _offer(client, recruiter_headers, app_id).status_code == 409  # can't edit a sent offer
    # Manual status changes are blocked while the offer is out, and offer statuses can't be set by hand
    assert client.patch(f"/applications/{app_id}/status", headers=recruiter_headers, json={"status": "Hold"}).status_code == 409
    assert client.patch(f"/applications/{app_id}/status", headers=recruiter_headers, json={"status": "Hired"}).status_code == 422

    withdrawn = client.post(f"/applications/{app_id}/offer/withdraw", headers=recruiter_headers).json()
    assert withdrawn["status"] == "Withdrawn"
    assert client.get(f"/applications/{app_id}", headers=recruiter_headers).json()["status"] == "Shortlisted"
    assert {"offer_created", "offer_sent", "offer_withdrawn", "status_changed"} <= set(_events(app_id))
    # Another candidate never sees this offer or its PDF
    assert all(o["application_id"] != app_id for o in client.get("/me/offers", headers=candidate_headers).json())
    assert client.get(f"/applications/{app_id}/offer/pdf", headers=candidate_headers).status_code == 404


def test_candidate_accepts_own_offer(client: TestClient, recruiter_headers, meera_headers, candidate_headers):
    app_id = _app_id(client, recruiter_headers, "CAND-010")
    _shortlist(client, recruiter_headers, app_id)
    _offer(client, recruiter_headers, app_id)
    # Drafts are invisible to the candidate
    assert client.get("/me/offers", headers=meera_headers).json() == []
    assert client.get(f"/applications/{app_id}/offer/pdf", headers=meera_headers).status_code == 404
    client.post(f"/applications/{app_id}/offer/send", headers=recruiter_headers)

    assert any("You have an offer for Data Analyst" in m for m in _notifications("candidate2@demo.com"))
    offers = client.get("/me/offers", headers=meera_headers).json()
    assert len(offers) == 1 and offers[0]["status"] == "Sent" and offers[0]["company_name"] == "AceVector (Prototype)"
    offer_id = offers[0]["id"]
    assert client.get(f"/applications/{app_id}/offer/pdf", headers=meera_headers).content.startswith(b"%PDF")

    # Someone else can't respond to it
    assert client.post(f"/me/offers/{offer_id}/accept", headers=candidate_headers).status_code == 404
    accepted = client.post(f"/me/offers/{offer_id}/accept", headers=meera_headers)
    assert accepted.status_code == 200 and accepted.json()["status"] == "Accepted"
    assert client.get(f"/applications/{app_id}", headers=recruiter_headers).json()["status"] == "Offered"
    assert client.post(f"/me/offers/{offer_id}/decline", headers=meera_headers, json={}).status_code == 409
    assert any("accepted the offer" in m for m in _notifications("recruiter@acevector.demo"))
    assert "offer_accepted" in _events(app_id)


def test_decline_and_expired(client: TestClient, recruiter_headers, meera_headers):
    app_id = _app_id(client, recruiter_headers, "CAND-010", job_id=1)  # Meera's other application
    _shortlist(client, recruiter_headers, app_id)
    _offer(client, recruiter_headers, app_id, designation="Backend Engineer")
    client.post(f"/applications/{app_id}/offer/send", headers=recruiter_headers)
    offer_id = next(o["id"] for o in client.get("/me/offers", headers=meera_headers).json() if o["application_id"] == app_id)

    declined = client.post(f"/me/offers/{offer_id}/decline", headers=meera_headers, json={"reason": "Accepted another role"})
    assert declined.json()["status"] == "Declined" and declined.json()["decline_reason"] == "Accepted another role"
    assert client.get(f"/applications/{app_id}", headers=recruiter_headers).json()["status"] == "Offer Declined"
    assert any("declined the offer" in m for m in _notifications("recruiter@acevector.demo"))

    # Re-offer after shortlisting again, then let it expire
    _shortlist(client, recruiter_headers, app_id)
    _offer(client, recruiter_headers, app_id, designation="Backend Engineer")
    client.post(f"/applications/{app_id}/offer/send", headers=recruiter_headers)
    with SessionLocal() as db:
        offer = db.get(Offer, offer_id)
        offer.offer_expiry_date = date.today() - timedelta(days=1)
        db.commit()
    mine = next(o for o in client.get("/me/offers", headers=meera_headers).json() if o["id"] == offer_id)
    assert mine["status"] == "Expired"
    response = client.post(f"/me/offers/{offer_id}/accept", headers=meera_headers)
    assert response.status_code == 409 and "expired" in response.json()["detail"]


def test_seeded_accepted_offer_and_permissions(client: TestClient, recruiter_headers, candidate_headers):
    offers = client.get("/me/offers", headers=candidate_headers).json()
    assert [(o["job_title"], o["status"]) for o in offers] == [("Data Analyst", "Accepted")]
    assert "Sneha Reddy" in offers[0]["letter_text"] and "₹9,00,000" in offers[0]["letter_text"]

    assert client.get("/applications/1/offer", headers=candidate_headers).status_code == 403
    assert client.post("/applications/1/offer", headers=candidate_headers, json={"designation": "x", "annual_ctc": 1}).status_code == 403
    assert client.post("/applications/1/offer/send", headers=candidate_headers).status_code == 403
    assert client.get("/me/offers", headers=recruiter_headers).status_code == 403
    assert client.post("/applications/9999/offer/send", headers=recruiter_headers).status_code == 404
