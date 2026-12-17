"""My Onboarding: the candidate's pre-joining checklist (and, once ready, their first days)."""

import json
from datetime import date
from typing import Any

import streamlit as st

from api_client import ApiError, get_my_onboarding, submit_my_task
from labels import nice_date
from session_utils import render_sidebar, require_role, sign_out

CATEGORY_ORDER = ["Documents", "Forms", "Policies", "IT Setup", "Learning", "Day 1"]
CATEGORY_ICONS = {"Documents": "📄", "Forms": "📝", "Policies": "📜", "IT Setup": "💻", "Learning": "🎓", "Day 1": "🚀"}
STATUS = {
    "pending": ("To do", "gray"),
    "submitted": ("Sent for review", "blue"),
    "verified": ("Verified ✓", "green"),
    "needs_changes": ("Please update", "orange"),
    "done": ("Done ✓", "green"),
}

user = require_role("candidate")
render_sidebar(user)
token = st.session_state.token

if flash := st.session_state.pop("onboarding_flash", None):
    st.toast(flash, icon=":material/check_circle:")


def submit(task: dict[str, Any], **kwargs: Any) -> None:
    try:
        result = submit_my_task(token, task["id"], **kwargs)
    except ApiError as err:
        if err.status_code == 401:
            sign_out()
        st.error(err.message)
        return
    st.session_state.onboarding_flash = (
        f"Sent “{task['title']}” to HR for review." if result["status"] == "submitted" else f"“{task['title']}” is done."
    )
    st.rerun()


def task_action(task: dict[str, Any]) -> None:
    """The control that completes the task, depending on its kind."""
    tid, action = task["id"], task["action"]
    if action == "checkbox":
        if st.button("Mark as done", key=f"done_{tid}", icon=":material/check:"):
            submit(task)
    elif action == "upload":
        st.caption("Demo app: please upload **fictional sample documents only** (PDF, JPG or PNG, up to 5 MB).")
        upload = st.file_uploader("Choose a file", type=["pdf", "jpg", "jpeg", "png"], key=f"file_{tid}")
        note = st.text_input(
            "Note for HR" + ("" if task["requires_upload"] else " (or explain why it doesn't apply)"),
            key=f"note_{tid}",
        )
        if st.button("Submit", key=f"submit_{tid}", type="primary"):
            if not upload and (task["requires_upload"] or not note.strip()):
                st.warning("Please choose a file" + ("." if task["requires_upload"] else " or add a note."))
            else:
                file = (upload.name, upload.getvalue(), upload.type or "application/octet-stream") if upload else None
                submit(task, note=note, file=file)
    elif action == "form":
        try:
            saved = json.loads(task["candidate_note"] or "{}")
        except ValueError:
            saved = {}
        with st.form(f"form_{tid}"):
            answers = {}
            for field in task["details"].get("form_fields", []):
                label = field["label"] + ("" if field.get("required") else " (optional)")
                if field.get("type") == "select":
                    options = field["options"]
                    index = options.index(saved[field["key"]]) if saved.get(field["key"]) in options else None
                    answers[field["key"]] = st.selectbox(label, options, index=index, placeholder="Choose…") or ""
                else:
                    answers[field["key"]] = st.text_input(label, saved.get(field["key"], ""))
            st.caption("Please don't enter bank or ID numbers.")
            if st.form_submit_button("Save", type="primary"):
                submit(task, form_answers=answers)
    elif action == "acknowledge":
        with st.container(border=True):
            st.markdown(task["details"].get("policy_text", ""))
        agreed = st.checkbox(task["details"].get("confirm_label", "I acknowledge"), key=f"ack_{tid}")
        if st.button("I acknowledge", key=f"ack_btn_{tid}", type="primary"):
            if agreed:
                submit(task, acknowledged=True)
            else:
                st.warning("Please tick the box first.")


def task_card(task: dict[str, Any]) -> None:
    label, color = STATUS.get(task["status"], (task["status"], "gray"))
    overdue = task["due_date"] and task["status"] not in ("done", "verified") and date.fromisoformat(task["due_date"]) < date.today()
    with st.container(border=True):
        top, badge = st.columns([4, 1.2], vertical_alignment="center")
        top.markdown(f"**{task['title']}**")
        badge.markdown(f":{color}-badge[{label}]")
        if task["description"]:
            st.caption(task["description"])
        if task["due_date"]:
            due = f"Due {nice_date(task['due_date'])}"
            st.markdown(f":red[**{due} · overdue**]" if overdue else f":gray[{due}]")
        if task["status"] == "needs_changes" and task["hr_comment"]:
            st.warning(f"**HR asked:** {task['hr_comment']}", icon=":material/feedback:")
        if task["file_name"] and task["status"] != "pending":
            st.caption(f"📎 Sent: {task['file_name']}")
        if task["status"] in ("pending", "needs_changes"):
            task_action(task)
        elif task["status"] == "submitted":
            st.caption("Thanks! HR will review this soon.")


st.title("My Onboarding")
st.caption("Everything to get ready before your first day, in one place.")

try:
    data = get_my_onboarding(token)
except ApiError as err:
    if err.status_code == 401:
        sign_out()
    st.error(err.message)
    st.stop()

if not data:
    st.info(
        "Your onboarding checklist will appear here once you've accepted a job offer.",
        icon=":material/checklist:",
    )
    st.page_link("pages/candidate_offer.py", label="See my offers", icon=":material/contract:")
    st.stop()

days = data["days_to_join"]
with st.container(border=True):
    head, count = st.columns([3, 1], vertical_alignment="center")
    head.subheader(f"{data['designation']} at {data['company_name']}", anchor=False)
    head.caption(f"Joining on **{nice_date(data['joining_date'])}** · {data['work_location']}")
    if data["application_status"] == "Hired":
        count.metric("Status", "Joined 🎉")
    else:
        count.metric("Days to go", days if days >= 0 else 0)
    progress = data["progress"]
    st.progress(progress["percent"] / 100, text=f"{progress['complete']} of {progress['total']} tasks complete ({progress['percent']}%)")

def first_days(data: dict[str, Any]) -> None:
    """Read-only: joining details, buddy, Day-1 schedule and the 30-60-90 plan."""
    plan = data["plan"]
    hired = data["application_status"] == "Hired"
    with st.expander("🚀 Your first days", expanded=hired or data["days_to_join"] <= 7):
        cols = st.columns(4)
        cols[0].metric("Joining date", nice_date(data["joining_date"]))
        cols[1].metric("Location", data["work_location"] or "To be confirmed")
        cols[2].metric("Your manager", data["reporting_manager"] or "To be confirmed")
        cols[3].metric("Your buddy", (plan or {}).get("buddy_name") or "To be confirmed")
        if not plan:
            st.caption("HR is still preparing your first-days plan.")
            return
        if plan["day1_schedule"]:
            st.markdown("**Day 1**")
            for item in plan["day1_schedule"]:
                host = f" · with {item['host']}" if item["host"] else ""
                st.markdown(f"- **{item['time'] or '—'}** · {item['activity']}{host}")
        if stages := plan["plan_30_60_90"]:
            st.markdown("**Your 30-60-90 day plan**")
            for column, (key, label) in zip(st.columns(3), [("days_30", "First 30 days"), ("days_60", "Days 31-60"), ("days_90", "Days 61-90")]):
                with column.container(border=True):
                    st.markdown(f"**{label}**")
                    st.markdown("\n".join(f"- {point}" for point in stages[key]))
            st.caption("Your manager will go through this with you. It's a guide, not a test.")


first_days(data)

tasks = data["tasks"]
categories = sorted({t["category"] for t in tasks}, key=lambda c: CATEGORY_ORDER.index(c) if c in CATEGORY_ORDER else 99)
for category in categories:
    group = [t for t in tasks if t["category"] == category]
    complete = sum(t["status"] in ("done", "verified") for t in group)
    st.subheader(f"{CATEGORY_ICONS.get(category, '•')} {category}  ·  {complete}/{len(group)}", anchor=False)
    for task in group:
        task_card(task)
