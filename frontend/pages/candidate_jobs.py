"""Open Positions: browse active jobs and apply."""

import streamlit as st

from api_client import ApiError, apply_to_job, list_open_jobs
from session_utils import render_sidebar, require_role, sign_out

PROFILE_PAGE = "pages/candidate_profile.py"
SUMMARY_CHARS = 280

user = require_role("candidate")
render_sidebar(user)
token = st.session_state.token

if flash := st.session_state.pop("flash", None):
    st.toast(flash, icon=":material/check_circle:")

st.title("Open Positions")
st.caption("Find a role that suits you and apply in one click. Your profile is shared with the recruiter.")

try:
    jobs = list_open_jobs(token)
except ApiError as err:
    if err.status_code == 401:
        sign_out()
    st.error(err.message)
    st.stop()

if not jobs:
    st.info("There are no open positions right now. Please check back soon.")
    st.stop()

for job in jobs:
    labels = job["skill_labels"]
    with st.container(border=True):
        title_col, action_col = st.columns([4, 1], vertical_alignment="center")
        title_col.subheader(job["title"], anchor=False)
        title_col.caption(f"{job['department']} · {job['location']}")

        if job["already_applied"]:
            action_col.button("Applied ✓", key=f"applied_{job['id']}", disabled=True, width="stretch")
        elif action_col.button("Apply", key=f"apply_{job['id']}", type="primary", width="stretch"):
            try:
                apply_to_job(token, job["id"])
            except ApiError as err:
                if err.status_code == 400:  # profile incomplete
                    st.warning(err.message)
                    st.page_link(PROFILE_PAGE, label="Go to My Profile", icon=":material/badge:")
                else:
                    st.error(err.message)
            else:
                st.session_state.flash = f"Application sent for {job['title']}. Good luck!"
                st.rerun()

        summary = job["description"].split("\n")[0]
        st.write(summary if len(summary) <= SUMMARY_CHARS else summary[:SUMMARY_CHARS].rsplit(" ", 1)[0] + "…")
        st.markdown(
            "**Must-have skills:** "
            + " ".join(f":blue-badge[{labels.get(s, s)}]" for s in job["required_skills"])
        )
        years = job["min_experience_years"]
        st.caption(f"Minimum experience: {years:g} year{'' if years == 1 else 's'}")
        with st.expander("Read the full description"):
            st.write(job["description"])
