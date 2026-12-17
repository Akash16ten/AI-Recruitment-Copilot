"""Recruiter "Offer" tab on the candidate detail: draft -> preview/edit letter -> PDF -> send."""

from collections.abc import Callable
from datetime import date
from typing import Any

import streamlit as st

from api_client import (
    ApiError,
    get_offer_panel,
    offer_pdf,
    save_offer,
    send_offer,
    withdraw_offer,
)
from labels import OFFER_COLORS, nice_date
from session_utils import sign_out


def _call(fn: Callable[..., Any], *args: Any) -> Any:
    try:
        return fn(*args)
    except ApiError as err:
        if err.status_code == 401:
            sign_out()
        st.error(err.message)
        return None


@st.dialog("Withdraw this offer?")
def _confirm_withdraw(token: str, application_id: int, name: str) -> None:
    st.write(f"{name} will go back to **Shortlisted**. If the offer was already sent, they'll be told it was withdrawn.")
    left, right = st.columns(2)
    if left.button("Yes, withdraw", type="primary", width="stretch"):
        if _call(withdraw_offer, token, application_id):
            st.session_state.flash = "Offer withdrawn."
            st.rerun()
    if right.button("Cancel", width="stretch"):
        st.rerun()


def _offer_form(token: str, application_id: int, panel: dict[str, Any]) -> None:
    offer = panel["offer"]
    source = offer if offer else panel["defaults"]
    version = offer["updated_at"] if offer else "new"
    with st.form(f"offer_form_{application_id}_{version}"):
        st.markdown("**Offer details**")
        c1, c2 = st.columns(2)
        designation = c1.text_input("Designation", source["designation"])
        department = c2.text_input("Department", source["department"])
        location = c1.text_input("Work location", source["work_location"])
        manager = c2.text_input("Reporting manager", source["reporting_manager"], placeholder="e.g. Arvind Menon")
        ctc = c1.number_input(
            "Annual CTC (₹)", min_value=0, step=50_000, value=int(offer["annual_ctc"]) if offer else 0,
            help="Total yearly cost to company, in rupees.",
        )
        probation = c2.number_input("Probation (months)", min_value=0, max_value=24, value=int(source["probation_months"]))
        joining = c1.date_input("Joining date", date.fromisoformat(source["joining_date"]), format="DD/MM/YYYY")
        expiry = c2.date_input(
            "Respond by (offer expiry)", date.fromisoformat(source["offer_expiry_date"]), format="DD/MM/YYYY",
            help="Must be before the joining date.",
        )
        terms = st.text_area("Additional terms (optional)", source["additional_terms"], height=80)
        label = "Update & preview letter" if offer and offer["status"] == "Draft" else "Preview letter"
        submitted = st.form_submit_button(label, type="primary", icon=":material/description:")
    st.caption("The letter is written from the company template. Changing these details re-creates the letter text.")
    if submitted:
        payload = {
            "designation": designation, "department": department, "work_location": location,
            "annual_ctc": ctc, "probation_months": probation, "reporting_manager": manager,
            "joining_date": joining.isoformat(), "offer_expiry_date": expiry.isoformat(), "additional_terms": terms,
        }
        if _call(save_offer, token, application_id, payload):
            st.rerun()


def _letter_and_actions(token: str, application_id: int, offer: dict[str, Any], name: str, editable: bool) -> None:
    st.markdown("**Offer letter**")
    if editable:
        text = st.text_area(
            "Letter text (you can edit it before sending)", offer["letter_text"], height=380,
            key=f"letter_{application_id}_{offer['updated_at']}",
        )
        if text != offer["letter_text"] and st.button("Save letter changes", icon=":material/save:"):
            payload = {k: offer[k] for k in (
                "designation", "department", "work_location", "annual_ctc", "probation_months",
                "reporting_manager", "joining_date", "offer_expiry_date", "additional_terms")}
            if _call(save_offer, token, application_id, payload | {"letter_text": text}):
                st.session_state.flash = "Letter changes saved."
                st.rerun()
    else:
        with st.expander("Read the letter"):
            st.markdown(offer["letter_text"])

    pdf = _call(offer_pdf, token, application_id, offer["updated_at"])
    buttons = st.columns([1, 1, 1, 2])
    if pdf:
        buttons[0].download_button(
            "Download PDF", pdf, file_name=f"offer_letter_{application_id}.pdf", mime="application/pdf",
            icon=":material/download:", on_click="ignore", width="stretch",
        )
    if offer["status"] == "Draft" and buttons[1].button("Send offer", type="primary", icon=":material/send:", width="stretch"):
        if _call(send_offer, token, application_id):
            st.session_state.flash = f"Offer sent to {name}."
            st.rerun()
    if offer["status"] in ("Draft", "Sent") and buttons[2].button("Withdraw", icon=":material/undo:", width="stretch"):
        _confirm_withdraw(token, application_id, name)


def render_offer_tab(detail: dict[str, Any], token: str) -> None:
    application_id = detail["id"]
    name = detail["candidate"]["name"]
    panel = _call(get_offer_panel, token, application_id)
    if panel is None:
        return
    offer = panel["offer"]

    if offer:
        status = offer["status"]
        line = f"#### Offer &nbsp; :{OFFER_COLORS.get(status, 'gray')}-badge[{status}]"
        st.markdown(line)
        facts = [f"{offer['designation']} · {offer['annual_ctc_text']} a year · joining {nice_date(offer['joining_date'])}"]
        if offer["sent_at"]:
            facts.append(f"Sent {nice_date(offer['sent_at'])} · respond by {nice_date(offer['offer_expiry_date'])}")
        if offer["responded_at"]:
            facts.append(f"{status} on {nice_date(offer['responded_at'])}")
        st.caption("  \n".join(facts))
        if offer["decline_reason"]:
            st.info(f"**Reason given:** {offer['decline_reason']}", icon=":material/chat:")
    else:
        st.markdown("#### Offer")

    if not panel["candidate_has_login"]:
        st.warning(
            "This candidate was added by a recruiter and has no account, so they can't accept the offer in the app.",
            icon=":material/no_accounts:",
        )
    if panel["can_edit"]:
        if not offer:
            st.caption("Fill in the details, preview the letter, then send it to the candidate.")
        _offer_form(token, application_id, panel)
    elif not offer:
        st.info(panel["reason"], icon=":material/info:")
        return

    if offer and offer["status"] != "Withdrawn":
        _letter_and_actions(token, application_id, offer, name, editable=offer["status"] == "Draft")
