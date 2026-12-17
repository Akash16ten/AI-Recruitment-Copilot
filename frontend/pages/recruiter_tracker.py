"""Onboarding Tracker: every offer sent, and how each new hire's onboarding is going."""

import pandas as pd
import streamlit as st

from api_client import ApiError, get_tracker
from labels import nice_date
from session_utils import render_recruiter_notice, render_sidebar, require_role, sign_out

user = require_role("recruiter")
render_sidebar(user)
token = st.session_state.token

st.title("Onboarding Tracker")
st.caption("Offers you've sent, who has accepted, and what's still to do before each person joins.")
render_recruiter_notice()

try:
    data = get_tracker(token)
except ApiError as err:
    if err.status_code == 401:
        sign_out()
    st.error(err.message)
    st.stop()

m = data["metrics"]
row1 = st.columns(4)
row1[0].metric("Offers sent", m["offers_sent"])
row1[1].metric("Accepted", m["accepted"])
row1[2].metric("Declined", m["declined"])
row1[3].metric("Acceptance rate", f"{m['acceptance_rate']}%" if m["acceptance_rate"] is not None else "–",
               help="Accepted, out of the offers people have answered")
row2 = st.columns(4)
row2[0].metric("Joining this month", m["joining_this_month"])
row2[1].metric("Waiting for your review", m["awaiting_verification"], help="Documents candidates have submitted")
row2[2].metric("Overdue tasks", m["overdue_tasks"])

rows = data["rows"]
if not rows:
    st.info("No offers have been sent yet. Send one from Candidate Review → Offer.", icon=":material/contract:")
    st.page_link("pages/recruiter_home.py", label="Go to Candidate Review", icon=":material/groups:")
    st.stop()

left, right = st.columns(2)
offer_filter = left.multiselect("Offer status", sorted({r["offer_status"] for r in rows}))
job_filter = right.multiselect("Job", sorted({r["job_title"] for r in rows}))
visible = [r for r in rows if (not offer_filter or r["offer_status"] in offer_filter) and (not job_filter or r["job_title"] in job_filter)]

table = pd.DataFrame([
    {
        "Candidate": f"{r['candidate_name']} ({r['candidate_code']})",
        "Job": r["job_title"],
        "Offer": r["offer_status"],
        "Joining date": nice_date(r["joining_date"]),
        "Days to join": r["days_to_join"] if r["status"] != "Hired" else None,
        "Pre-onboarding": r["pre_onboarding_percent"],
        "Overdue": r["overdue_tasks"],
        "To review": r["pending_verifications"],
        "Status": r["status"],
    }
    for r in visible
])
st.caption("Click a row to open that candidate in Candidate Review.")
event = st.dataframe(
    table, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
    key=f"tracker_{hash(tuple(r['application_id'] for r in visible))}",
    column_config={"Pre-onboarding": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%d%%")},
)
if event.selection.rows:
    chosen = visible[event.selection.rows[0]]
    st.session_state.review_job_id = chosen["job_id"]
    st.session_state.review_focus = chosen["application_id"]
    st.switch_page("pages/recruiter_home.py")
