"""Session helpers shared by every page: role guard, sidebar, sign-out, recruiter notice."""

from typing import Any

import streamlit as st

from api_client import ApiError, get_me

SESSION_KEYS = ("token", "role", "full_name")
ROLE_LABELS = {"recruiter": "Recruiter", "candidate": "Candidate"}
RECRUITER_NOTICE = "Scores assist review. Final hiring decisions are made by the recruiter."


def sign_in(token: str, user: dict[str, Any]) -> None:
    st.session_state.token = token
    st.session_state.role = user["role"]
    st.session_state.full_name = user["full_name"]


def sign_out() -> None:
    """Clear the session and send the user back to the login page."""
    for key in SESSION_KEYS:
        st.session_state.pop(key, None)
    st.rerun()


def require_role(role: str) -> dict[str, Any]:
    """Stop the page unless a valid session with `role` exists; returns the current user."""
    token = st.session_state.get("token")
    if not token or st.session_state.get("role") != role:
        sign_out()
    try:
        user = get_me(token)
    except ApiError as err:
        if err.status_code == 401:
            sign_out()
        st.error(err.message)
        st.stop()
    if user["role"] != role:
        sign_out()
    return user


def render_sidebar(user: dict[str, Any]) -> None:
    with st.sidebar:
        st.markdown(f"**{user['full_name']}**")
        st.caption(f"{ROLE_LABELS.get(user['role'], '')} · {user['email']}")
        if st.button("Log out", icon=":material/logout:", width="stretch"):
            sign_out()


def render_recruiter_notice() -> None:
    """Persistent reminder on every recruiter page: humans make the decision."""
    st.sidebar.divider()
    st.sidebar.caption(f":material/gavel: {RECRUITER_NOTICE}")
    st.info(RECRUITER_NOTICE, icon=":material/gavel:")
