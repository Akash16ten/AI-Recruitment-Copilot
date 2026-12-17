"""Manage Jobs: create and edit jobs (skills, experience, education, scoring weights), open/close."""

from collections.abc import Callable
from typing import Any

import streamlit as st

from api_client import (
    ApiError,
    create_job,
    get_job_form_options,
    list_jobs_for_management,
    set_job_open,
    update_job,
)
from session_utils import render_recruiter_notice, render_sidebar, require_role, sign_out

REVIEW_PAGE = "pages/recruiter_home.py"
PREFIX = "job_form_"
WEIGHT_STEP = 5
CRITERIA_HELP = {
    "required_skills": "How much the must-have skills count.",
    "preferred_skills": "How much the nice-to-have skills count.",
    "experience": "How much meeting the minimum years of experience counts.",
    "education": "How much meeting the education level counts.",
}


def call_api(fn: Callable[..., Any], *args: Any) -> Any:
    try:
        return fn(*args)
    except ApiError as err:
        if err.status_code == 401:
            sign_out()
        st.error(err.message)
        st.stop()


def _key(name: str) -> str:
    return PREFIX + name


# ---------- Form state (set in callbacks, before the widgets are drawn) ----------
def _load_form(job: dict[str, Any] | None, options: dict[str, Any]) -> None:
    job = job or {}
    state = st.session_state
    state[_key("mode")] = job.get("id", "new")
    state[_key("title")] = job.get("title", "")
    state[_key("department")] = job.get("department", "")
    state[_key("location")] = job.get("location", "")
    state[_key("description")] = job.get("description", "")
    state[_key("required")] = list(job.get("required_skills", []))
    state[_key("preferred")] = list(job.get("preferred_skills", []))
    state[_key("min_years")] = float(job.get("min_experience_years", 0.0))
    state[_key("education")] = job.get("education_level", "bachelor")
    _load_weights(job.get("weights") or options["default_weights"])


def _load_weights(weights: dict[str, int]) -> None:
    for criterion, value in weights.items():
        st.session_state[_key(f"weight_{criterion}")] = int(value)


def _close_form() -> None:
    st.session_state.pop(_key("mode"), None)


def _open_review(job_id: int) -> None:
    st.session_state.review_job_id = job_id


# ---------- Job list ----------
def render_job_list(jobs: list[dict[str, Any]], options: dict[str, Any], token: str) -> None:
    if not jobs:
        st.info("You haven't created any jobs yet. Use “Create a job” to add your first one.")
        return
    for job in jobs:
        with st.container(border=True):
            info_col, edit_col, toggle_col, review_col = st.columns([4, 1, 1, 1.3], vertical_alignment="center")
            badge = ":green-badge[Open]" if job["is_active"] else ":gray-badge[Closed]"
            info_col.markdown(f"**{job['title']}** &nbsp; {badge}")
            count = job["applicant_count"]
            info_col.caption(
                f"{job['department'] or 'No department'} · {job['location'] or 'No location'} · "
                f"{count} applicant{'' if count == 1 else 's'}"
            )
            edit_col.button(
                "Edit", key=f"edit_{job['id']}", icon=":material/edit:", width="stretch",
                on_click=_load_form, args=(job, options),
            )
            label = "Close" if job["is_active"] else "Reopen"
            if toggle_col.button(
                label, key=f"toggle_{job['id']}", width="stretch",
                icon=":material/lock:" if job["is_active"] else ":material/lock_open:",
                help="Closed jobs are hidden from candidates and can't receive new applications.",
            ):
                call_api(set_job_open, token, job["id"], not job["is_active"])
                st.session_state.jobs_flash = (
                    f"“{job['title']}” is now {'closed' if job['is_active'] else 'open'}."
                )
                st.rerun()
            if review_col.button(
                "Review candidates", key=f"review_{job['id']}", width="stretch",
                on_click=_open_review, args=(job["id"],),
            ):
                st.switch_page(REVIEW_PAGE)


# ---------- Create / edit form ----------
def _skill_picker(label: str, name: str, labels: dict[str, str], help_text: str) -> list[str]:
    chosen = st.session_state.get(_key(name), [])
    options = list(dict.fromkeys([*labels, *chosen]))
    return st.multiselect(
        label,
        options,
        key=_key(name),
        format_func=lambda value: labels.get(value, value),
        accept_new_options=True,
        placeholder="Pick from the list or type a new skill",
        help=help_text,
    )


def render_weights(options: dict[str, Any]) -> int:
    st.markdown("**Scoring weights**")
    st.caption("Higher weight = matters more in the match score. The four weights must add up to 100.")
    cols = st.columns(4)
    for col, (criterion, name) in zip(cols, options["criteria"].items()):
        col.number_input(
            name, min_value=0, max_value=100, step=WEIGHT_STEP,
            key=_key(f"weight_{criterion}"), help=CRITERIA_HELP.get(criterion),
        )
    total = sum(int(st.session_state.get(_key(f"weight_{c}"), 0)) for c in options["criteria"])
    total_col, reset_col = st.columns([3, 1], vertical_alignment="center")
    if total == 100:
        total_col.markdown(f":green-badge[Total: {total} / 100 ✓]")
    else:
        total_col.markdown(
            f":red-badge[Total: {total} / 100] &nbsp; :gray[Adjust the weights so they add up to exactly 100.]"
        )
    reset_col.button(
        "Reset to default weights", width="stretch", on_click=_load_weights, args=(options["default_weights"],)
    )
    return total


def render_form(options: dict[str, Any], jobs: list[dict[str, Any]], token: str) -> None:
    mode = st.session_state[_key("mode")]
    editing = next((j for j in jobs if j["id"] == mode), None)
    if _key("title") not in st.session_state:  # fields were cleared after leaving the page
        _load_form(editing, options)
    skill_labels = {o["value"]: o["label"] for o in options["skills"]}
    education = {o["value"]: o["label"] for o in options["education_levels"]}

    with st.container(border=True):
        if editing:
            st.markdown(f"#### Edit “{editing['title']}”")
            if editing["applicant_count"]:
                st.caption(
                    f"Changes apply straight away: the {editing['applicant_count']} current applicant(s) "
                    "are re-scored and re-ranked. Saved interview questions are cleared if the skills change."
                )
        else:
            st.markdown("#### Create a job")
            st.caption("New jobs are open to candidates as soon as you save them.")

        st.text_input("Job title", key=_key("title"), placeholder="e.g. Backend Engineer (Python)")
        dept_col, loc_col = st.columns(2)
        dept_col.text_input("Department", key=_key("department"), placeholder="e.g. Engineering")
        loc_col.text_input("Location", key=_key("location"), placeholder="e.g. Bengaluru (Hybrid)")
        st.text_area("Description", key=_key("description"), height=120,
                     placeholder="What the role is about and what the person will do.")

        _skill_picker("Required skills (must-have)", "required", skill_labels,
                      "Candidates are scored mostly on these. Add at least one.")
        _skill_picker("Preferred skills (nice-to-have)", "preferred", skill_labels,
                      "Extra points if the candidate has them.")
        years_col, edu_col = st.columns(2)
        years_col.number_input("Minimum experience (years)", min_value=0.0, max_value=60.0, step=0.5,
                               format="%.1f", key=_key("min_years"))
        edu_col.selectbox("Minimum education level", list(education), format_func=education.get,
                          key=_key("education"))

        total = render_weights(options)

        state = st.session_state
        missing = [label for label, ok in (
            ("a job title", state[_key("title")].strip()),
            ("at least one required skill", state[_key("required")]),
        ) if not ok]
        if missing:
            st.caption(f"To save, please add {' and '.join(missing)}.")
        save_col, cancel_col, _ = st.columns([1, 1, 3])
        save = save_col.button(
            "Save job", type="primary", icon=":material/save:", width="stretch",
            disabled=total != 100 or bool(missing),
        )
        cancel_col.button("Cancel", width="stretch", on_click=_close_form)

    if save:
        payload = {
            "title": state[_key("title")].strip(),
            "department": state[_key("department")].strip(),
            "location": state[_key("location")].strip(),
            "description": state[_key("description")].strip(),
            "required_skills": state[_key("required")],
            "preferred_skills": state[_key("preferred")],
            "min_experience_years": state[_key("min_years")],
            "education_level": state[_key("education")],
            "weights": {c: int(state[_key(f"weight_{c}")]) for c in options["criteria"]},
        }
        try:
            saved = update_job(token, editing["id"], payload) if editing else create_job(token, payload)
        except ApiError as err:
            if err.status_code == 401:
                sign_out()
            st.error(err.message)
            return
        _close_form()
        st.session_state.jobs_flash = f"Saved “{saved['title']}”."
        st.session_state.jobs_show_review_link = True
        st.session_state.review_job_id = saved["id"]  # Candidate Review opens on this job
        st.rerun()


# ---------- Page ----------
user = require_role("recruiter")
render_sidebar(user)
token = st.session_state.token

st.title("Manage Jobs")
st.caption("Create jobs, choose what matters in the match score, and open or close them to candidates.")
render_recruiter_notice()

options = call_api(get_job_form_options, token)
jobs = call_api(list_jobs_for_management, token)

if message := st.session_state.pop("jobs_flash", None):
    st.success(message, icon=":material/check_circle:")
    if st.session_state.pop("jobs_show_review_link", False):
        st.page_link(REVIEW_PAGE, label="See the ranked candidates for this job", icon=":material/groups:")

if _key("mode") in st.session_state:
    render_form(options, jobs, token)
else:
    st.button("Create a job", type="primary", icon=":material/add:", on_click=_load_form, args=(None, options))

st.subheader("Your jobs")
st.caption("Open jobs are visible to candidates. Closed jobs stay here and in Candidate Review.")
render_job_list(jobs, options, token)
