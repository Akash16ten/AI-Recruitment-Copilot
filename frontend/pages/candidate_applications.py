"""My Applications: where each application stands, in friendly words (never scores)."""

from datetime import datetime

import streamlit as st

from api_client import ApiError, list_my_applications
from labels import STATUS_COLORS, STATUS_LABELS
from session_utils import render_sidebar, require_role, sign_out

user = require_role("candidate")
render_sidebar(user)
token = st.session_state.token

st.title("My Applications")
st.caption("Here's where each of your applications stands.")

try:
    applications = list_my_applications(token)
except ApiError as err:
    if err.status_code == 401:
        sign_out()
    st.error(err.message)
    st.stop()

if not applications:
    st.info("You haven't applied for any jobs yet.")
    st.page_link("pages/candidate_jobs.py", label="Browse open positions", icon=":material/work:")
    st.stop()

for application in applications:
    status = application["status"]
    applied = datetime.fromisoformat(application["applied_at"]).strftime("%d %b %Y")
    with st.container(border=True):
        left, right = st.columns([3, 1], vertical_alignment="center")
        left.markdown(f"**{application['job_title']}**")
        left.caption(f"Applied on {applied}")
        right.markdown(f"### :{STATUS_COLORS.get(status, 'gray')}-badge[{STATUS_LABELS.get(status, status)}]")
        st.write(application["status_message"])
        if status == "Offered":
            st.page_link("pages/candidate_offer.py", label="View my offer", icon=":material/contract:")
            st.page_link("pages/candidate_onboarding.py", label="My onboarding checklist", icon=":material/checklist:")
        elif status == "Hired":
            st.page_link("pages/candidate_onboarding.py", label="Your first days", icon=":material/rocket_launch:")
