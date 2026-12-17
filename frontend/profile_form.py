"""Profile editor shared by "My Profile" (candidate) and "Add Candidate" (recruiter).

The editable draft lives in st.session_state[f"{key}_draft"]. Widget keys include a
version number, so loading a new draft (e.g. after resume autofill) refreshes every field.
"""

from typing import Any

import streamlit as st

from api_client import ApiError, parse_resume

EMPTY_PROJECT = {"title": "", "description": "", "tech": []}


def _empty_draft() -> dict[str, Any]:
    return {
        "name": "",
        "email": "",
        "location": "",
        "years_experience": 0.0,
        "education": {"degree": "", "field": "", "institution": "", "year": None},
        "skills": [],
        "projects": [],
    }


def _version(key: str) -> int:
    return st.session_state.get(f"{key}_version", 0)


def load_draft(key: str, draft: dict[str, Any] | None) -> None:
    """Replace the draft and refresh all fields."""
    merged = _empty_draft()
    for field, value in (draft or {}).items():
        if field == "education":
            merged["education"].update({k: v for k, v in (value or {}).items() if v is not None})
        elif value is not None and field in merged:
            merged[field] = value
    st.session_state[f"{key}_draft"] = merged
    st.session_state[f"{key}_version"] = _version(key) + 1


def ensure_draft(key: str, initial: dict[str, Any] | None) -> None:
    if f"{key}_draft" not in st.session_state:
        load_draft(key, initial)


def reset_draft(key: str) -> None:
    for suffix in ("draft", "autofill_source", "resume_text"):
        st.session_state.pop(f"{key}_{suffix}", None)
    st.session_state[f"{key}_version"] = _version(key) + 1


def _split(text: str) -> list[str]:
    return [part.strip() for part in text.replace("\n", ",").split(",") if part.strip()]


def _widget(key: str, name: str) -> str:
    return f"{key}_{name}_{_version(key)}"


def collect(key: str) -> dict[str, Any]:
    """Read the current widget values back into a draft dict."""
    state, draft = st.session_state, st.session_state[f"{key}_draft"]
    get = lambda name, default="": state.get(_widget(key, name), default)  # noqa: E731
    year_text = str(get("year", "")).strip()
    projects = [
        {
            "title": get(f"p{i}_title").strip(),
            "description": get(f"p{i}_description").strip(),
            "tech": _split(get(f"p{i}_tech")),
        }
        for i in range(len(draft["projects"]))
    ]
    return {
        "name": get("name").strip(),
        "email": get("email", draft["email"]).strip(),
        "location": get("location").strip(),
        "years_experience": float(get("years", draft["years_experience"]) or 0),
        "education": {
            "degree": get("degree").strip(),
            "field": get("field").strip(),
            "institution": get("institution").strip(),
            "year": int(year_text) if year_text.isdigit() else None,
        },
        "skills": _split(get("skills")),
        "projects": projects,
    }


def to_payload(draft: dict[str, Any], resume_text: str | None = None) -> dict[str, Any]:
    """API body for PUT /me/profile and POST /candidates (empty projects dropped)."""
    payload = {
        "name": draft["name"],
        "location": draft["location"],
        "years_experience": draft["years_experience"],
        "education": draft["education"],
        "skills": draft["skills"],
        "projects": [p for p in draft["projects"] if p["title"]],
    }
    if resume_text:
        payload["resume_text"] = resume_text
    return payload


def render_resume_autofill(key: str, token: str, keep_email: bool) -> None:
    """Upload a PDF, parse it (AI or keywords) and load the result into the form."""
    uploaded = st.file_uploader("Autofill from resume (PDF)", type=["pdf"], key=f"{key}_upload")
    if uploaded and st.button("Fill the form from this resume", icon=":material/auto_fix_high:"):
        with st.spinner("Reading the resume…"):
            try:
                result = parse_resume(token, uploaded.name, uploaded.getvalue())
            except ApiError as err:
                st.error(err.message)
                return
        current = collect(key) if f"{key}_draft" in st.session_state else _empty_draft()
        parsed = result["draft"]
        if keep_email or not parsed.get("email"):
            parsed["email"] = current["email"]
        if not parsed.get("name"):
            parsed["name"] = current["name"]
        load_draft(key, parsed)
        st.session_state[f"{key}_autofill_source"] = result["source"]
        st.session_state[f"{key}_resume_text"] = result["raw_text"]
        st.rerun()

    source = st.session_state.get(f"{key}_autofill_source")
    if source == "ai":
        st.info("Autofilled by AI — please check everything before saving.", icon=":material/auto_awesome:")
    elif source == "template":
        st.info(
            "Autofilled from keywords (email, skills, years). Please fill in the rest.",
            icon=":material/manage_search:",
        )


def render_profile_fields(key: str, email_editable: bool) -> None:
    """All profile inputs. Values are read with collect(key)."""
    draft = st.session_state[f"{key}_draft"]
    edu = draft["education"]

    col1, col2 = st.columns(2)
    col1.text_input("Full name", value=draft["name"], key=_widget(key, "name"))
    col2.text_input(
        "Email",
        value=draft["email"],
        key=_widget(key, "email"),
        disabled=not email_editable,
        help=None if email_editable else "This is the email you sign in with.",
    )
    col1.text_input("Location (city)", value=draft["location"], key=_widget(key, "location"))
    col2.number_input(
        "Years of experience", min_value=0.0, max_value=60.0, step=0.5,
        value=float(draft["years_experience"] or 0), key=_widget(key, "years"),
    )

    st.markdown("**Education** (highest degree)")
    e1, e2, e3, e4 = st.columns([1, 1.4, 2, 0.8])
    e1.text_input("Degree", value=edu["degree"], key=_widget(key, "degree"), placeholder="e.g. B.Tech")
    e2.text_input("Field of study", value=edu["field"], key=_widget(key, "field"))
    e3.text_input("College / university", value=edu["institution"], key=_widget(key, "institution"))
    e4.text_input("Year", value=str(edu["year"] or ""), key=_widget(key, "year"), placeholder="2021")

    st.text_area(
        "Skills (separate with commas)",
        value=", ".join(draft["skills"]),
        key=_widget(key, "skills"),
        placeholder="Python, SQL, Excel",
        height=80,
    )

    st.markdown("**Projects**")
    if not draft["projects"]:
        st.caption("No projects yet. Projects help show your skills in action.")
    for i, project in enumerate(draft["projects"]):
        with st.container(border=True):
            top, remove = st.columns([6, 1], vertical_alignment="bottom")
            top.text_input("Project title", value=project["title"], key=_widget(key, f"p{i}_title"))
            if remove.button("Remove", key=_widget(key, f"p{i}_remove")):
                current = collect(key)
                current["projects"].pop(i)
                load_draft(key, current)
                st.rerun()
            st.text_area(
                "What did you build?", value=project["description"],
                key=_widget(key, f"p{i}_description"), height=70,
            )
            st.text_input(
                "Tools / tech used (commas)", value=", ".join(project.get("tech") or []),
                key=_widget(key, f"p{i}_tech"),
            )
    if st.button("Add a project", icon=":material/add:", key=_widget(key, "add_project")):
        current = collect(key)
        current["projects"].append(dict(EMPTY_PROJECT))
        load_draft(key, current)
        st.rerun()
