"""Add Candidate: recruiter adds a (fictional/demo) candidate from a resume or by hand."""

import streamlit as st

from api_client import ApiError, create_candidate, list_jobs
from profile_form import (
    collect,
    ensure_draft,
    render_profile_fields,
    render_resume_autofill,
    reset_draft,
    to_payload,
)
from session_utils import render_recruiter_notice, render_sidebar, require_role, sign_out

FORM_KEY = "add_candidate"
REVIEW_PAGE = "pages/recruiter_home.py"
METHODS = ["Upload resume (PDF)", "Enter manually"]

user = require_role("recruiter")
render_sidebar(user)
token = st.session_state.token

st.title("Add Candidate")
st.caption("Add someone to a job's applicant list from their resume or by typing their details.")
render_recruiter_notice()
st.warning("Use fictional/demo data only. Don't upload real people's resumes.", icon=":material/science:")

if created := st.session_state.pop("added_candidate", None):
    st.success(
        f"{created['name']} ({created['code']}) was added and applied to {created['job']} with status New.",
        icon=":material/check_circle:",
    )
    st.page_link(REVIEW_PAGE, label="View in Candidate Review", icon=":material/groups:")

try:
    jobs = list_jobs(token)
except ApiError as err:
    if err.status_code == 401:
        sign_out()
    st.error(err.message)
    st.stop()

titles = {j["id"]: j["title"] for j in jobs if j["is_active"]}
if not titles:
    st.info("There are no open jobs to add candidates to. Create or reopen one first.")
    st.page_link("pages/recruiter_jobs.py", label="Go to Manage Jobs", icon=":material/work:")
    st.stop()

st.subheader("1. Choose the job")
st.caption("Only open jobs are listed.")
job_id = st.selectbox("Job", list(titles), format_func=titles.get, label_visibility="collapsed")

st.subheader("2. Add the candidate's details")
st.caption("Upload a PDF resume to fill the form for you, or type the details in.")
method = st.segmented_control("How would you like to add them?", METHODS, default=METHODS[0])
ensure_draft(FORM_KEY, None)
if method == METHODS[0]:
    render_resume_autofill(FORM_KEY, token, keep_email=False)
    st.caption("Check and complete the details below before saving.")

render_profile_fields(FORM_KEY, email_editable=True)

if st.button("Save candidate", type="primary", icon=":material/person_add:"):
    draft = collect(FORM_KEY)
    missing = [label for label, ok in (
        ("name", draft["name"]),
        ("email", draft["email"]),
        ("degree", draft["education"]["degree"]),
        ("at least one skill", draft["skills"]),
    ) if not ok]
    if missing:
        st.warning(f"Please add: {', '.join(missing)}.")
    else:
        payload = to_payload(draft, st.session_state.get(f"{FORM_KEY}_resume_text"))
        payload |= {"email": draft["email"], "job_id": job_id}
        try:
            result = create_candidate(token, payload)
        except ApiError as err:
            st.error(err.message)
        else:
            st.session_state.added_candidate = {
                "name": result["candidate"]["name"],
                "code": result["candidate"]["candidate_code"],
                "job": titles[job_id],
            }
            st.session_state.review_job_id = job_id  # Candidate Review opens on this job
            reset_draft(FORM_KEY)
            st.rerun()
