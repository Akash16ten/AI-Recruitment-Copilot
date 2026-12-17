"""Entry point: sign in / create account, then the pages for the signed-in role."""

import time

import streamlit as st

from api_client import ApiError, get_demo_credentials, login, register, start_wake_up
from session_utils import ROLE_LABELS, sign_in

st.set_page_config(page_title="AI Recruitment Copilot", page_icon=":material/work:", layout="wide")

# (page file, title, icon); the first page is the role's home.
ROLE_PAGES = {
    "recruiter": [
        ("pages/recruiter_home.py", "Candidate Review", ":material/groups:"),
        ("pages/recruiter_tracker.py", "Onboarding Tracker", ":material/timeline:"),
        ("pages/recruiter_add_candidate.py", "Add Candidate", ":material/person_add:"),
        ("pages/recruiter_jobs.py", "Manage Jobs", ":material/work:"),
    ],
    "candidate": [
        ("pages/candidate_jobs.py", "Open Positions", ":material/work:"),
        ("pages/candidate_profile.py", "My Profile", ":material/badge:"),
        ("pages/candidate_applications.py", "My Applications", ":material/inbox:"),
        ("pages/candidate_offer.py", "My Offer", ":material/contract:"),
        ("pages/candidate_onboarding.py", "My Onboarding", ":material/checklist:"),
    ],
}
MIN_PASSWORD_LENGTH = 8
SLOW_SERVER_SECONDS = 2


@st.fragment(run_every=SLOW_SERVER_SECONDS)
def _server_status_and_demo_logins() -> None:
    """Re-checks every few seconds (only this small part of the page) until the server answers.

    The wake-up ping runs in the background, so the page never waits for a sleeping server.
    """
    wake = st.session_state.backend_wake
    if not wake["done"]:
        if time.monotonic() - wake["started"] > SLOW_SERVER_SECONDS:
            st.info("Connecting to server… (first load can take up to a minute)", icon=":material/hourglass_top:")
        return
    _demo_credentials_box()


def _demo_credentials_box() -> None:
    """Demo logins from GET /auth/demo-credentials. Only a successful answer is cached:
    after a failure we try again on the next rerun (or when "Load demo logins" is clicked)."""
    credentials = st.session_state.get("demo_credentials")
    if credentials is None:
        try:
            credentials = get_demo_credentials()
        except ApiError as err:
            credentials = [] if err.status_code == 404 else None  # 404 = turned off on the server
        if credentials is not None:
            st.session_state.demo_credentials = credentials
    with st.expander("Demo credentials"):
        if credentials is None:
            st.caption("Couldn't load the demo logins yet. The server may still be waking up.")
            if st.button("Load demo logins", icon=":material/refresh:", key="load_demo_logins"):
                st.rerun(scope="fragment")
            return
        if not credentials:
            st.caption("Demo logins are turned off on this server. See the project README.")
            return
        st.caption("All accounts and data in this demo are fictional.")
        for cred in credentials:
            st.markdown(
                f"**{ROLE_LABELS.get(cred['role'], cred['role'])}** — "
                f"`{cred['email']}` / `{cred['password']}`"
            )


def login_page() -> None:
    if "backend_wake" not in st.session_state:  # once per session
        st.session_state.backend_wake = start_wake_up()
    _, center, _ = st.columns([1, 2, 1])
    with center:
        st.title("AI Recruitment Copilot")
        st.caption(
            "Clear, explainable candidate matching that helps recruiters review faster "
            "— while people stay in charge of every decision."
        )
        sign_in_tab, register_tab = st.tabs(["Sign in", "New here? Create an account"])
        with sign_in_tab:
            _sign_in_form()
            _server_status_and_demo_logins()
        with register_tab:
            _register_form()


def _sign_in_form() -> None:
    with st.form("login_form"):
        email = st.text_input("Email", placeholder="you@company.com")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Sign in", type="primary", width="stretch")
    if not submitted:
        return
    if not email or not password:
        st.warning("Please enter both your email and password.")
        return
    try:
        with st.spinner("Signing in…"):
            result = login(email.strip(), password)
    except ApiError as err:
        st.error(err.message)
    else:
        sign_in(result["access_token"], result["user"])
        st.rerun()


def _register_form() -> None:
    st.caption("Job seekers can create an account to apply for open positions.")
    with st.form("register_form"):
        full_name = st.text_input("Your full name")
        email = st.text_input("Your email")
        password = st.text_input("Choose a password", type="password", help="At least 8 characters.")
        confirm = st.text_input("Repeat the password", type="password")
        submitted = st.form_submit_button("Create my account", type="primary", width="stretch")
    if not submitted:
        return
    if not (full_name.strip() and email.strip() and password):
        st.warning("Please fill in your name, email and a password.")
    elif len(password) < MIN_PASSWORD_LENGTH:
        st.warning(f"Your password needs at least {MIN_PASSWORD_LENGTH} characters.")
    elif password != confirm:
        st.warning("The two passwords don't match.")
    else:
        try:
            with st.spinner("Creating your account…"):
                result = register(email.strip(), password, full_name.strip())
        except ApiError as err:
            st.error(err.message)
        else:
            sign_in(result["access_token"], result["user"])
            st.rerun()


def main() -> None:
    role_pages = ROLE_PAGES.get(st.session_state.get("role", "")) if st.session_state.get("token") else None
    if role_pages:
        pages = [
            st.Page(path, title=title, icon=icon, default=(i == 0))
            for i, (path, title, icon) in enumerate(role_pages)
        ]
        st.navigation(pages, position="sidebar").run()
    else:
        page = st.Page(login_page, title="Sign in", icon=":material/login:", default=True)
        st.navigation([page], position="hidden").run()


main()
