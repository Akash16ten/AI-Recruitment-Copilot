"""The only place the frontend talks HTTP. Every call goes to the FastAPI backend."""

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

import requests
import streamlit as st
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

TIMEOUT_SECONDS = 60  # generous: a sleeping free-tier backend can take up to a minute to wake up
CACHE_TTL_SECONDS = 30

_DEFAULT_MESSAGES = {
    401: "Please sign in again.",
    403: "You don't have access to this.",
    404: "We couldn't find what you were looking for.",
    422: "Some of the details entered are not valid. Please check and try again.",
}


class ApiError(Exception):
    """A user-friendly error message, plus the HTTP status when there was one."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _base_url() -> str:
    url = os.getenv("API_BASE_URL")
    if not url:
        try:
            url = st.secrets.get("API_BASE_URL")
        except FileNotFoundError:  # no secrets.toml present
            url = None
    if not url:
        raise ApiError("The app isn't set up yet (server address missing). Please contact the administrator.")
    return url.rstrip("/")


def _friendly_message(response: requests.Response) -> str:
    detail = None
    if 400 <= response.status_code < 500:
        try:
            detail = response.json().get("detail")
        except ValueError:
            pass
    if isinstance(detail, str):
        return detail
    return _DEFAULT_MESSAGES.get(
        response.status_code, "Something went wrong on our side. Please try again in a moment."
    )


def _request(method: str, path: str, token: str | None = None, raw: bool = False, **kwargs: Any) -> Any:
    """JSON body by default; raw=True returns the Response (e.g. for file downloads)."""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        response = requests.request(
            method, f"{_base_url()}{path}", headers=headers, timeout=TIMEOUT_SECONDS, **kwargs
        )
    except requests.Timeout:
        raise ApiError("The server is taking a while to respond (it may be waking up). Please try again in a minute.") from None
    except requests.RequestException:
        raise ApiError("We couldn't reach the server. Please try again in a moment.") from None
    if not response.ok:
        raise ApiError(_friendly_message(response), response.status_code)
    return response if raw else response.json()


def start_wake_up() -> dict[str, Any]:
    """Ping /health once in a background thread so a sleeping server starts waking up early.

    Returns a status dict ({"done", "started"}) that the thread flips to done; errors are ignored.
    """
    status: dict[str, Any] = {"done": False, "started": time.monotonic()}
    try:
        url = f"{_base_url()}/health"  # read settings here, on the script thread
    except ApiError:
        status["done"] = True
        return status

    def ping() -> None:
        try:
            requests.get(url, timeout=TIMEOUT_SECONDS)
        except requests.RequestException:
            pass
        finally:
            status["done"] = True

    threading.Thread(target=ping, daemon=True).start()
    return status


def login(email: str, password: str) -> dict[str, Any]:
    """Returns {"access_token", "token_type", "user": {id, email, role, full_name}}."""
    return _request("POST", "/auth/login", json={"email": email, "password": password})


def get_me(token: str) -> dict[str, Any]:
    return _request("GET", "/auth/me", token=token)


def get_demo_credentials() -> list[dict[str, str]]:
    return _request("GET", "/auth/demo-credentials")


# ---------- Recruiter (cached briefly; keyed by token + ids) ----------
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def list_jobs(token: str) -> list[dict[str, Any]]:
    return _request("GET", "/jobs", token=token)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def get_job_ranking(token: str, job_id: int) -> dict[str, Any]:
    """Returns {"job": {... weights, education_label, skill_labels}, "rows": [ranked applicants]}."""
    return _request("GET", f"/jobs/{job_id}/ranking", token=token)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def get_application(token: str, application_id: int) -> dict[str, Any]:
    """Returns the candidate profile, job, full score breakdown and status details."""
    return _request("GET", f"/applications/{application_id}", token=token)


def update_application_status(token: str, application_id: int, status: str) -> dict[str, Any]:
    result = _request(
        "PATCH", f"/applications/{application_id}/status", token=token, json={"status": status}
    )
    get_job_ranking.clear()
    get_application.clear()
    export_csv.clear()
    return result


def generate_questions(token: str, application_id: int, regenerate: bool = False) -> dict[str, Any]:
    """3 suggested interview questions; returns {questions, source: "ai"|"template", generated_at}."""
    result = _request(
        "POST",
        f"/applications/{application_id}/questions",
        token=token,
        params={"regenerate": str(regenerate).lower()},
    )
    get_application.clear()
    return result


def create_candidate(token: str, payload: dict[str, Any]) -> dict[str, Any]:
    result = _request("POST", "/candidates", token=token, json=payload)
    get_job_ranking.clear()
    export_csv.clear()
    return result


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def export_csv(token: str, job_id: int, statuses: tuple[str, ...]) -> tuple[bytes, str]:
    """(CSV bytes, suggested filename) for applicants with the given statuses."""
    response = _request(
        "GET", f"/jobs/{job_id}/export.csv", token=token, raw=True, params=[("status", s) for s in statuses]
    )
    disposition = response.headers.get("Content-Disposition", "")
    filename = disposition.split('filename="', 1)[-1].rstrip('"') if 'filename="' in disposition else "shortlist.csv"
    return response.content, filename


# ---------- Job management (recruiter) ----------
def _clear_job_caches() -> None:
    list_jobs.clear()
    get_job_ranking.clear()
    get_application.clear()
    export_csv.clear()


def list_jobs_for_management(token: str) -> list[dict[str, Any]]:
    """Every job (open and closed) with its weights and applicant count."""
    return _request("GET", "/jobs/manage", token=token)


@st.cache_data(ttl=300, show_spinner=False)
def get_job_form_options(token: str) -> dict[str, Any]:
    """{skills: [{value, label}], education_levels: [{value, label}], default_weights, criteria}."""
    return _request("GET", "/jobs/form-options", token=token)


def create_job(token: str, payload: dict[str, Any]) -> dict[str, Any]:
    result = _request("POST", "/jobs", token=token, json=payload)
    _clear_job_caches()
    get_job_form_options.clear()
    return result


def update_job(token: str, job_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    result = _request("PUT", f"/jobs/{job_id}", token=token, json=payload)
    _clear_job_caches()
    get_job_form_options.clear()
    return result


def set_job_open(token: str, job_id: int, is_open: bool) -> dict[str, Any]:
    result = _request("PATCH", f"/jobs/{job_id}/active", token=token, json={"is_active": is_open})
    _clear_job_caches()
    return result


# ---------- Shared ----------
def parse_resume(token: str, filename: str, content: bytes) -> dict[str, Any]:
    """Returns {"draft": {...}, "raw_text": str, "source": "ai"|"template"}. Nothing is saved."""
    return _request(
        "POST", "/resume/parse", token=token, files={"file": (filename, content, "application/pdf")}
    )


# ---------- Candidate portal ----------
def register(email: str, password: str, full_name: str) -> dict[str, Any]:
    """Creates a candidate account; returns the same shape as login()."""
    return _request(
        "POST", "/auth/register", json={"email": email, "password": password, "full_name": full_name}
    )


def get_my_profile(token: str) -> dict[str, Any] | None:
    """The candidate's own profile, or None if they haven't created one yet."""
    try:
        return _request("GET", "/me/profile", token=token)
    except ApiError as err:
        if err.status_code == 404:
            return None
        raise


def save_my_profile(token: str, payload: dict[str, Any]) -> dict[str, Any]:
    return _request("PUT", "/me/profile", token=token, json=payload)


def list_open_jobs(token: str) -> list[dict[str, Any]]:
    return _request("GET", "/me/jobs", token=token)


def apply_to_job(token: str, job_id: int) -> dict[str, Any]:
    return _request("POST", "/me/applications", token=token, json={"job_id": job_id})


def list_my_applications(token: str) -> list[dict[str, Any]]:
    return _request("GET", "/me/applications", token=token)


# ---------- Offers ----------
def _clear_application_caches() -> None:
    get_job_ranking.clear()
    get_application.clear()
    export_csv.clear()


def get_offer_panel(token: str, application_id: int) -> dict[str, Any]:
    """{offer (or None), defaults, can_edit, reason, candidate_has_login} for the recruiter."""
    return _request("GET", f"/applications/{application_id}/offer", token=token)


def save_offer(token: str, application_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    return _request("POST", f"/applications/{application_id}/offer", token=token, json=payload)


def send_offer(token: str, application_id: int) -> dict[str, Any]:
    result = _request("POST", f"/applications/{application_id}/offer/send", token=token)
    _clear_application_caches()
    return result


def withdraw_offer(token: str, application_id: int) -> dict[str, Any]:
    result = _request("POST", f"/applications/{application_id}/offer/withdraw", token=token)
    _clear_application_caches()
    return result


@st.cache_data(ttl=300, show_spinner=False)
def offer_pdf(token: str, application_id: int, version: str) -> bytes:
    """The offer letter as a PDF. `version` (the offer's updated_at) keys the cache."""
    return _request("GET", f"/applications/{application_id}/offer/pdf", token=token, raw=True).content


def list_my_offers(token: str) -> list[dict[str, Any]]:
    return _request("GET", "/me/offers", token=token)


def accept_my_offer(token: str, offer_id: int) -> dict[str, Any]:
    return _request("POST", f"/me/offers/{offer_id}/accept", token=token)


def decline_my_offer(token: str, offer_id: int, reason: str) -> dict[str, Any]:
    return _request("POST", f"/me/offers/{offer_id}/decline", token=token, json={"reason": reason})


# ---------- Onboarding ----------
def get_onboarding(token: str, application_id: int) -> dict[str, Any]:
    """Recruiter view: {offer, tasks, pre_onboarding_progress, candidate_progress, ...}."""
    return _request("GET", f"/applications/{application_id}/onboarding", token=token)


def add_onboarding_task(token: str, application_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    return _request("POST", f"/applications/{application_id}/onboarding/tasks", token=token, json=payload)


def suggest_onboarding_tasks(token: str, application_id: int) -> dict[str, Any]:
    """{suggestions: [...], source: "ai"|"template"}. Nothing is saved."""
    return _request("POST", f"/applications/{application_id}/onboarding/suggestions", token=token)


def draft_onboarding_plan(token: str, application_id: int) -> dict[str, Any]:
    """{plan, source: "ai"|"template", missing_skills}. Nothing is saved."""
    return _request("POST", f"/applications/{application_id}/onboarding/plan/draft", token=token)


def save_onboarding_plan(token: str, application_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    return _request("PUT", f"/applications/{application_id}/onboarding/plan", token=token, json=payload)


def mark_joined(token: str, application_id: int, override: bool = False) -> dict[str, Any]:
    result = _request("POST", f"/applications/{application_id}/joined", token=token, json={"override": override})
    _clear_application_caches()
    return result


def update_onboarding_task(token: str, task_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    return _request("PATCH", f"/onboarding/tasks/{task_id}", token=token, json=payload)


def delete_onboarding_task(token: str, task_id: int) -> None:
    _request("DELETE", f"/onboarding/tasks/{task_id}", token=token, raw=True)


def verify_onboarding_task(token: str, task_id: int) -> dict[str, Any]:
    return _request("POST", f"/onboarding/tasks/{task_id}/verify", token=token)


def request_task_changes(token: str, task_id: int, comment: str) -> dict[str, Any]:
    return _request("POST", f"/onboarding/tasks/{task_id}/request-changes", token=token, json={"comment": comment})


def complete_hr_task(token: str, task_id: int) -> dict[str, Any]:
    return _request("POST", f"/onboarding/tasks/{task_id}/complete", token=token)


@st.cache_data(ttl=300, show_spinner=False)
def onboarding_task_file(token: str, task_id: int, version: str) -> bytes:
    """The candidate's uploaded document. `version` (file name + status) keys the cache."""
    return _request("GET", f"/onboarding/tasks/{task_id}/file", token=token, raw=True).content


def get_my_onboarding(token: str) -> dict[str, Any] | None:
    """The candidate's own checklist, or None before they've accepted an offer."""
    return _request("GET", "/me/onboarding", token=token)


def submit_my_task(
    token: str,
    task_id: int,
    note: str = "",
    form_answers: dict[str, str] | None = None,
    acknowledged: bool = False,
    file: tuple[str, bytes, str] | None = None,
) -> dict[str, Any]:
    data = {"note": note, "acknowledged": str(acknowledged).lower()}
    if form_answers is not None:
        data["form_answers"] = json.dumps(form_answers)
    files = {"file": file} if file else None
    return _request("POST", f"/me/onboarding/tasks/{task_id}/submit", token=token, data=data, files=files)


# ---------- Tracker, notifications, history ----------
def get_tracker(token: str) -> dict[str, Any]:
    return _request("GET", "/onboarding/tracker", token=token)


def get_events(token: str, application_id: int) -> list[dict[str, Any]]:
    return _request("GET", f"/applications/{application_id}/events", token=token)


def my_notifications(token: str) -> dict[str, Any]:
    """{unread, items: latest 10}. Every user only sees their own."""
    return _request("GET", "/me/notifications", token=token)


def read_notification(token: str, notification_id: int) -> dict[str, Any]:
    return _request("POST", f"/notifications/{notification_id}/read", token=token)


def read_all_notifications(token: str) -> None:
    _request("POST", "/notifications/read-all", token=token, raw=True)
