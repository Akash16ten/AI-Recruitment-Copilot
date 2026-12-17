"""Recruiter "Onboarding" tab: checklist progress, review submissions, add/suggest tasks."""

import json
from collections.abc import Callable
from datetime import date
from typing import Any

import streamlit as st

from api_client import (
    ApiError,
    add_onboarding_task,
    complete_hr_task,
    delete_onboarding_task,
    get_onboarding,
    onboarding_task_file,
    request_task_changes,
    suggest_onboarding_tasks,
    update_onboarding_task,
    verify_onboarding_task,
)
from labels import nice_date
from session_utils import sign_out

CATEGORIES = ["Documents", "Forms", "Policies", "IT Setup", "Learning", "Day 1"]
TASK_STATUS = {
    "pending": ("Not started", "gray"),
    "submitted": ("Waiting for review", "blue"),
    "verified": ("Verified", "green"),
    "needs_changes": ("Changes requested", "orange"),
    "done": ("Done", "green"),
}


def _call(fn: Callable[..., Any], *args: Any) -> Any:
    try:
        return fn(*args)
    except ApiError as err:
        if err.status_code == 401:
            sign_out()
        st.error(err.message)
        return None


def _done(message: str) -> None:
    st.session_state.flash = message
    st.rerun()


def is_overdue(task: dict[str, Any]) -> bool:
    return bool(task["due_date"]) and task["status"] not in ("verified", "done") and date.fromisoformat(task["due_date"]) < date.today()


def status_badge(task: dict[str, Any]) -> str:
    label, color = TASK_STATUS.get(task["status"], (task["status"], "gray"))
    return f":{color}-badge[{label}]"


def _answers_text(task: dict[str, Any]) -> str:
    if not task["candidate_note"]:
        return ""
    if task["action"] != "form":
        return f"Note: “{task['candidate_note']}”"
    try:
        answers = json.loads(task["candidate_note"])
    except ValueError:
        return task["candidate_note"]
    labels = {f["key"]: f["label"] for f in task["details"].get("form_fields", [])}
    return " · ".join(f"{labels.get(k, k)}: {v}" for k, v in answers.items() if v)


def _task_row(task: dict[str, Any], token: str, hired: bool) -> None:
    with st.container(border=True):
        info, due, state, actions = st.columns([4, 1.4, 1.5, 2.6], vertical_alignment="center")
        owner = ":violet-badge[HR]" if task["owner"] == "hr" else ":blue-badge[Candidate]"
        source = " :orange-badge[AI suggestion]" if task["source"] == "ai" else ""
        info.markdown(f"**{task['title']}** &nbsp; {owner}{source}")
        details = _answers_text(task)
        if details:
            info.caption(details)
        if task["hr_comment"]:
            info.caption(f"You asked: “{task['hr_comment']}”")
        when = nice_date(task["due_date"]) if task["due_date"] else "No due date"
        due.markdown(f":red[**{when}** · overdue]" if is_overdue(task) else when)
        state.markdown(status_badge(task))

        tid = task["id"]
        if task["file_name"]:
            data = None
            try:
                data = onboarding_task_file(token, tid, f"{task['file_name']}:{task['status']}")
            except ApiError:
                info.caption(f"📎 {task['file_name']} (demo placeholder, no file stored)")
            if data:
                info.download_button(
                    f"📎 {task['file_name']}", data, file_name=task["file_name"], key=f"file_{tid}",
                    on_click="ignore", type="tertiary",
                )

        if task["owner"] == "candidate" and task["status"] == "submitted":
            a, b = actions.columns(2)
            if a.button("Verify", key=f"verify_{tid}", type="primary", width="stretch"):
                if _call(verify_onboarding_task, token, tid):
                    _done(f"Verified “{task['title']}”.")
            with b.popover("Request changes", width="stretch"):
                comment = st.text_area("What needs to change?", key=f"comment_{tid}", placeholder="e.g. The photo is blurry, please re-upload.")
                if st.button("Send to candidate", key=f"send_comment_{tid}", type="primary"):
                    if len(comment.strip()) < 3:
                        st.warning("Please say what needs to change.")
                    elif _call(request_task_changes, token, tid, comment.strip()):
                        _done(f"Asked the candidate to update “{task['title']}”.")
        elif task["owner"] == "hr" and task["status"] == "pending":
            waiting = task["stage"] == "onboarding" and not hired
            if actions.button("Mark done", key=f"complete_{tid}", width="stretch", disabled=waiting,
                              help="Available once the candidate has joined." if waiting else None):
                if _call(complete_hr_task, token, tid):
                    _done(f"Marked “{task['title']}” as done.")
        if task["status"] == "pending":
            with actions.popover("Edit", width="stretch"):
                new_due = st.date_input("Due date", date.fromisoformat(task["due_date"]) if task["due_date"] else date.today(),
                                        key=f"due_{tid}", format="DD/MM/YYYY")
                if st.button("Save due date", key=f"save_due_{tid}"):
                    if _call(update_onboarding_task, token, tid, {"due_date": new_due.isoformat()}):
                        _done("Due date updated.")
                if st.button("Delete task", key=f"delete_{tid}", type="tertiary", icon=":material/delete:"):
                    try:
                        delete_onboarding_task(token, tid)
                    except ApiError as err:
                        st.error(err.message)
                    else:
                        _done(f"Removed “{task['title']}”.")


def _add_task_form(token: str, application_id: int, joining: date) -> None:
    with st.expander("Add a task"):
        with st.form(f"add_task_{application_id}", clear_on_submit=True):
            title = st.text_input("Task title", placeholder="e.g. Install Tableau Desktop")
            description = st.text_input("Short description (optional)")
            c1, c2, c3 = st.columns(3)
            category = c1.selectbox("Category", CATEGORIES)
            owner = c2.selectbox("Who does it?", ["candidate", "hr"], format_func={"candidate": "Candidate", "hr": "HR"}.get)
            due = c3.date_input("Due date", joining, format="DD/MM/YYYY")
            u1, u2 = st.columns(2)
            needs_upload = u1.checkbox("Candidate uploads a document")
            needs_check = u2.checkbox("HR verifies it")
            if st.form_submit_button("Add task", icon=":material/add:"):
                if len(title.strip()) < 3:
                    st.warning("Please give the task a title.")
                elif _call(add_onboarding_task, token, application_id, {
                    "title": title, "description": description, "category": category, "owner": owner,
                    "due_date": due.isoformat(), "requires_upload": needs_upload, "requires_verification": needs_check,
                }):
                    _done(f"Added “{title.strip()}”.")


def _suggestions(token: str, application_id: int) -> None:
    key = f"suggestions_{application_id}"
    with st.container(border=True):
        left, right = st.columns([3, 1.3], vertical_alignment="center")
        left.markdown("**Role-specific tasks**")
        left.caption("Get up to 3 extra task ideas for this role. Nothing is added until you tick and confirm.")
        if right.button("Suggest role-specific tasks", icon=":material/auto_awesome:", width="stretch"):
            with st.spinner("Thinking of useful tasks…"):
                result = _call(suggest_onboarding_tasks, token, application_id)
            if result is not None:
                st.session_state[key] = result
        result = st.session_state.get(key)
        if not result:
            return
        if not result["suggestions"]:
            st.info("No new ideas for this role: the checklist already covers them.")
            return
        st.caption(
            "AI-generated suggestions, review before adding." if result["source"] == "ai"
            else "Standard suggestions for this kind of role (AI was unavailable)."
        )
        picked = []
        for i, s in enumerate(result["suggestions"]):
            who = "HR" if s["owner"] == "hr" else "Candidate"
            if st.checkbox(f"**{s['title']}** · {s['category']} · {who} · due {nice_date(s['due_date'])}",
                           key=f"pick_{application_id}_{i}", help=s["description"] or None):
                picked.append(s)
        if st.button("Add selected tasks", type="primary", disabled=not picked):
            for s in picked:
                _call(add_onboarding_task, token, application_id, {
                    "title": s["title"], "description": s["description"], "category": s["category"],
                    "owner": s["owner"], "due_date": s["due_date"], "source": "ai" if result["source"] == "ai" else "custom",
                })
            st.session_state.pop(key, None)
            _done(f"Added {len(picked)} task{'s' if len(picked) != 1 else ''}.")


def render_onboarding_tab(detail: dict[str, Any], token: str) -> None:
    application_id = detail["id"]
    data = _call(get_onboarding, token, application_id)
    if data is None:
        return
    if data["offer"] is None:
        st.info("Onboarding starts when the candidate accepts the offer.", icon=":material/hourglass_empty:")
        return

    tasks = data["tasks"]
    joining = date.fromisoformat(data["offer"]["joining_date"])
    hired = data["application_status"] == "Hired"
    pre = data["pre_onboarding_progress"]
    days = (joining - date.today()).days
    st.markdown(f"#### Onboarding · joining {nice_date(data['offer']['joining_date'])}"
                + (" &nbsp; :green-badge[Joined]" if hired else f" &nbsp; :gray-badge[{days} days to go]" if days >= 0 else ""))
    cols = st.columns(4)
    cols[0].metric("Pre-onboarding done", f"{pre['percent']}%", help="Verified or done, including HR tasks")
    cols[1].metric("Candidate tasks", f"{data['candidate_progress']['complete']} / {data['candidate_progress']['total']}")
    cols[2].metric("Waiting for your review", sum(t["status"] == "submitted" for t in tasks))
    cols[3].metric("Overdue", sum(is_overdue(t) for t in tasks))
    st.progress(pre["percent"] / 100)

    st.markdown("**Pre-onboarding checklist**")
    for task in (t for t in tasks if t["stage"] == "pre_onboarding"):
        _task_row(task, token, hired)
    later = [t for t in tasks if t["stage"] == "onboarding"]
    if later:
        st.markdown("**After joining**" + ("" if hired else " :gray[(starts when you mark them as joined)]"))
        for task in later:
            _task_row(task, token, hired)

    _add_task_form(token, application_id, joining)
    _suggestions(token, application_id)
