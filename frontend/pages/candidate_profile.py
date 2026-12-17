"""My Profile: create or edit the candidate's own profile, optionally autofilled from a resume."""

import streamlit as st

from api_client import ApiError, get_my_profile, save_my_profile
from profile_form import (
    collect,
    ensure_draft,
    load_draft,
    render_profile_fields,
    render_resume_autofill,
    to_payload,
)
from session_utils import render_sidebar, require_role, sign_out

FORM_KEY = "my_profile"

user = require_role("candidate")
render_sidebar(user)
token = st.session_state.token

st.title("My Profile")
st.caption("Recruiters see this profile when you apply. Keep it accurate and up to date.")
st.warning(
    "Use fictional/demo data only. If AI autofill is on, resume text is sent to Google Gemini for extraction.",
    icon=":material/privacy_tip:",
)

try:
    profile = get_my_profile(token)
except ApiError as err:
    if err.status_code == 401:
        sign_out()
    st.error(err.message)
    st.stop()

ensure_draft(FORM_KEY, profile or {"name": user["full_name"], "email": user["email"]})

if profile and not profile["is_complete"]:
    st.warning(f"To apply for jobs, please add: {', '.join(profile['missing_fields'])}.")
elif not profile:
    st.info("You haven't saved a profile yet. Upload your resume to fill it in quickly, or type it in below.")

with st.container(border=True):
    st.markdown("#### Quick start")
    render_resume_autofill(FORM_KEY, token, keep_email=True)

render_profile_fields(FORM_KEY, email_editable=False)

if st.button("Save profile", type="primary", icon=":material/save:"):
    draft = collect(FORM_KEY)
    if not draft["name"]:
        st.warning("Please add your name.")
    else:
        try:
            saved = save_my_profile(token, to_payload(draft, st.session_state.get(f"{FORM_KEY}_resume_text")))
        except ApiError as err:
            st.error(err.message)
        else:
            load_draft(FORM_KEY, saved)
            st.session_state.pop(f"{FORM_KEY}_autofill_source", None)
            st.session_state.profile_flash = (
                "Profile saved. You can now apply for jobs."
                if saved["is_complete"]
                else f"Profile saved. To apply, please also add: {', '.join(saved['missing_fields'])}."
            )
            st.rerun()

if message := st.session_state.pop("profile_flash", None):
    st.success(message, icon=":material/check_circle:")
    st.page_link("pages/candidate_jobs.py", label="See open positions", icon=":material/work:")
