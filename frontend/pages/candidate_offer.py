"""My Offer: read the offer letter, download the PDF, and accept or decline it."""

from typing import Any

import streamlit as st

from api_client import ApiError, accept_my_offer, decline_my_offer, list_my_offers, offer_pdf
from labels import OFFER_COLORS, days_until, nice_date
from session_utils import render_sidebar, require_role, sign_out

ONBOARDING_PAGE = "pages/candidate_onboarding.py"

user = require_role("candidate")
render_sidebar(user)
token = st.session_state.token


def call(fn, *args) -> Any:
    try:
        return fn(*args)
    except ApiError as err:
        if err.status_code == 401:
            sign_out()
        st.error(err.message)
        return None


@st.dialog("Accept this offer?")
def confirm_accept(offer: dict[str, Any]) -> None:
    st.write(
        f"You're accepting the **{offer['designation']}** offer at {offer['company_name']}, "
        f"joining on **{nice_date(offer['joining_date'])}**."
    )
    st.caption("Next, you'll get a short checklist to complete before your first day.")
    left, right = st.columns(2)
    if left.button("Yes, accept", type="primary", width="stretch"):
        if call(accept_my_offer, token, offer["id"]):
            st.session_state.offer_flash = "accepted"
            st.rerun()
    if right.button("Not yet", width="stretch"):
        st.rerun()


@st.dialog("Decline this offer?")
def confirm_decline(offer: dict[str, Any]) -> None:
    st.write(f"You're declining the **{offer['designation']}** offer. This can't be undone in the app.")
    reason = st.text_area("Would you like to tell us why? (optional)", placeholder="e.g. I've accepted another role")
    left, right = st.columns(2)
    if left.button("Decline offer", type="primary", width="stretch"):
        if call(decline_my_offer, token, offer["id"], reason):
            st.session_state.offer_flash = "declined"
            st.rerun()
    if right.button("Go back", width="stretch"):
        st.rerun()


st.title("My Offer")
st.caption("Read your offer letter and let us know your decision.")

match st.session_state.pop("offer_flash", None):
    case "accepted":
        st.success("You've accepted the offer. Welcome aboard! 🎉", icon=":material/celebration:")
        st.page_link(ONBOARDING_PAGE, label="Start your onboarding checklist", icon=":material/checklist:")
    case "declined":
        st.info("You've declined the offer. Thank you for letting us know.", icon=":material/check:")

offers = call(list_my_offers, token)
if offers is None:
    st.stop()
if not offers:
    st.info("You don't have an offer yet. When a recruiter sends you one, it will appear here.", icon=":material/mail:")
    st.page_link("pages/candidate_applications.py", label="See my applications", icon=":material/inbox:")
    st.stop()

for offer in offers:
    status = offer["status"]
    with st.container(border=True):
        title_col, badge_col = st.columns([4, 1], vertical_alignment="center")
        title_col.subheader(f"{offer['designation']} at {offer['company_name']}", anchor=False)
        badge_col.markdown(f"### :{OFFER_COLORS.get(status, 'gray')}-badge[{status}]")

        facts = st.columns(4)
        facts[0].metric("Annual CTC", offer["annual_ctc_text"])
        facts[1].metric("Joining date", nice_date(offer["joining_date"]))
        facts[2].metric("Location", offer["work_location"] or "—")
        facts[3].metric("Reporting to", offer["reporting_manager"] or "To be confirmed")

        if status == "Sent":
            left = days_until(offer["offer_expiry_date"])
            when = "today" if left == 0 else f"in {left} day{'' if left == 1 else 's'}"
            st.warning(f"Respond by **{nice_date(offer['offer_expiry_date'])}** ({when}).", icon=":material/schedule:")
        elif status == "Expired":
            st.error("This offer has expired. Please contact the recruiter if you're still interested.")
        elif status == "Accepted":
            st.success(f"You accepted this offer on {nice_date(offer['responded_at'])}.", icon=":material/check_circle:")
            st.page_link(ONBOARDING_PAGE, label="Go to My Onboarding", icon=":material/checklist:")
        elif status == "Declined":
            st.info(f"You declined this offer on {nice_date(offer['responded_at'])}.")
        elif status == "Withdrawn":
            st.info("This offer was withdrawn by the company.")

        with st.expander("Read the offer letter", expanded=status == "Sent"):
            st.markdown(offer["letter_text"])

        actions = st.columns([1, 1, 1, 2])
        pdf = call(offer_pdf, token, offer["application_id"], offer["updated_at"])
        if pdf:
            actions[0].download_button(
                "Download PDF", pdf, file_name=f"offer_letter_{offer['id']}.pdf", mime="application/pdf",
                icon=":material/download:", on_click="ignore", width="stretch", key=f"pdf_{offer['id']}",
            )
        if status == "Sent":
            if actions[1].button("Accept offer", type="primary", icon=":material/check:", width="stretch", key=f"accept_{offer['id']}"):
                confirm_accept(offer)
            if actions[2].button("Decline", icon=":material/close:", width="stretch", key=f"decline_{offer['id']}"):
                confirm_decline(offer)
        st.caption("This is a prototype document with fictional data, not a legal offer.")
