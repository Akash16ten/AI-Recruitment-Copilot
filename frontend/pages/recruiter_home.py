"""Candidate Review: pick a job, review ranked candidates, open one, record a decision."""

from collections.abc import Callable
from datetime import datetime
from typing import Any

import pandas as pd
import streamlit as st

from api_client import (
    ApiError,
    export_csv,
    generate_questions,
    get_application,
    get_events,
    get_job_ranking,
    list_jobs,
    update_application_status,
)
from recruiter_offer_ui import render_offer_tab
from recruiter_onboarding_ui import render_onboarding_tab
from session_utils import render_recruiter_notice, render_sidebar, require_role, sign_out

REVIEW_STATUSES = ["New", "Shortlisted", "Hold", "Rejected"]  # set by hand in "Your decision"
OFFER_STATUSES = ["Offered", "Offer Declined", "Hired"]  # set by the offer process
STATUSES = REVIEW_STATUSES + OFFER_STATUSES
FIT_ICONS = {"Strong": "🟢 Strong", "Moderate": "🟡 Moderate", "Low": "🔴 Low"}
FIT_BADGE_COLORS = {"Strong": "green", "Moderate": "orange", "Low": "red"}
CRITERIA_HELP = {
    "required_skills": ("Required skills", "Share of the must-have skills the candidate shows"),
    "preferred_skills": ("Preferred skills", "Share of the nice-to-have skills the candidate shows"),
    "experience": ("Experience", "Full points once the minimum years are met; partial below it"),
    "education": ("Education", "Full points if the level is met; half if one level below"),
}


def call_api(fn: Callable[..., Any], *args: Any) -> Any:
    """Run an API call; on failure show a friendly message and stop the page."""
    try:
        return fn(*args)
    except ApiError as err:
        if err.status_code == 401:
            sign_out()
        st.error(err.message)
        st.stop()


def badges(items: list[str], color: str = "gray") -> str:
    safe = [i.replace("[", "(").replace("]", ")") for i in items]
    return " ".join(f":{color}-badge[{item}]" for item in safe)


def years(value: float) -> str:
    return f"{value:g} year" if value == 1 else f"{value:g} years"


def format_time(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime("%d %b %Y, %H:%M UTC")


# ---------- Step 1: job ----------
def render_about_job(job: dict[str, Any]) -> None:
    labels = job["skill_labels"]
    with st.expander("About this job"):
        st.markdown(f"**Must-have skills:** {badges([labels[s] for s in job['required_skills']], 'blue')}")
        if job["preferred_skills"]:
            st.markdown(f"**Nice-to-have skills:** {badges([labels[s] for s in job['preferred_skills']])}")
        st.markdown(
            f"**Minimum experience:** {years(job['min_experience_years'])}  \n"
            f"**Education:** {job['education_label']} degree or higher"
        )
        st.markdown("**How candidates are scored** (out of 100 points)")
        st.dataframe(
            pd.DataFrame(
                [
                    {"What we look at": name, "Points": job["weights"][key], "How it's measured": how}
                    for key, (name, how) in CRITERIA_HELP.items()
                ]
            ),
            hide_index=True,
            width="stretch",
        )


def render_summary(rows: list[dict[str, Any]]) -> None:
    cols = st.columns(5)
    cols[0].metric("Total applicants", len(rows))
    cols[1].metric("Strong fits", sum(r["fit_label"] == "Strong" for r in rows))
    cols[2].metric("Shortlisted", sum(r["status"] == "Shortlisted" for r in rows))
    cols[3].metric("Offers out", sum(r["status"] == "Offered" for r in rows), help="Offers sent or accepted, not yet joined")
    cols[4].metric("Pending review (New)", sum(r["status"] == "New" for r in rows))


# ---------- Step 2: ranked table ----------
def render_ranking_table(rows: list[dict[str, Any]], job_id: int) -> dict[str, Any] | None:
    """Show the ranked table and return the row the recruiter selected (if any)."""
    status_filter = st.multiselect("Show candidates with status", STATUSES, default=STATUSES)
    visible = [r for r in rows if r["status"] in status_filter]
    if not visible:
        st.info("No candidates match the chosen statuses.")
        return None

    table = pd.DataFrame(
        [
            {
                "Rank": r["rank"],
                "Candidate": f"{r['name']} ({r['candidate_code']})",
                "Match score": r["total_score"],
                "Fit": FIT_ICONS.get(r["fit_label"], r["fit_label"]),
                "Required skills": f"{r['matched_required_count']}/{r['total_required']}",
                "Experience (yrs)": r["years_experience"],
                "Education": r["education_degree"],
                "Status": r["status"],
            }
            for r in visible
        ]
    )
    # The key changes whenever the visible rows change, so a stale selection never
    # points at a different candidate.
    visible_ids = tuple(r["application_id"] for r in visible)
    event = st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        on_select="rerun",
        selection_mode="single-row",
        key=f"ranking_{job_id}_{hash(visible_ids)}",
        column_config={
            "Rank": st.column_config.NumberColumn(width="small"),
            "Match score": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.1f"),
            "Experience (yrs)": st.column_config.NumberColumn(format="%.1f"),
        },
    )
    selected_rows = event.selection.rows
    return visible[selected_rows[0]] if selected_rows else None


# ---------- Step 3: candidate detail ----------
def evidence_text(match: dict[str, Any]) -> str:
    credit = match.get("credit", 1.0)
    credit_note = "" if credit >= 1 else (" · half credit" if credit == 0.5 else f" · {credit:.0%} credit")
    if match["evidence_type"] == "project":
        return f":blue-badge[in project: {match['source']}{credit_note}]"
    if match["evidence_type"] == "inferred":
        return f":orange-badge[inferred from {match['source']}{credit_note}]"
    return f":green-badge[in skills list{credit_note}]"


def render_profile(candidate: dict[str, Any]) -> None:
    edu = candidate["education"]
    edu_text = ", ".join(str(p) for p in (edu.get("field"), edu.get("institution"), edu.get("year")) if p)
    with st.container(border=True):
        st.markdown(f"#### {candidate['name']}")
        st.caption(f"{candidate['candidate_code']} · {candidate['location']}")
        st.markdown(
            f"**Experience:** {years(candidate['years_experience'])}  \n"
            f"**Education:** {edu['degree']}" + (f" — {edu_text}" if edu_text else "")
        )
        st.markdown(f"**Skills listed:** {badges(candidate['skills'])}")
        st.markdown("**Projects**")
        for project in candidate["projects"]:
            st.markdown(f"**{project['title']}** — {project['description']}")
            if project["tech"]:
                st.markdown(badges(project["tech"], "violet"))


def render_score(score: dict[str, Any]) -> None:
    with st.container(border=True):
        left, right = st.columns([1, 1], vertical_alignment="center")
        left.metric("Match score", f"{score['total_score']:.1f} / 100")
        color = FIT_BADGE_COLORS.get(score["fit_label"], "gray")
        right.markdown(f"### :{color}-badge[{score['fit_label']} fit]")
        # st.table (not st.dataframe) so the "Why" text wraps instead of being cut off.
        st.table(
            pd.DataFrame(
                [
                    {
                        "Criterion": item["criterion"],
                        "Weight": item["weight"],
                        "Points earned": f"{item['points']:g}",
                        "Why": item["explanation"],
                    }
                    for item in score["breakdown"]
                ]
            ),
            hide_index=True,
            border="horizontal",
        )


def render_skill_lists(score: dict[str, Any]) -> None:
    matched_col, missing_col = st.columns(2)
    with matched_col, st.container(border=True):
        st.markdown("#### ✅ Matched skills")
        for title, items in (("Required", score["matched_required"]), ("Preferred", score["matched_preferred"])):
            st.markdown(f"**{title}**")
            if not items:
                st.caption("None")
            for m in items:
                st.markdown(f"{m['label']} &nbsp; {evidence_text(m)}")
    with missing_col, st.container(border=True):
        st.markdown("#### ❌ Missing skills")
        for title, items in (("Required", score["missing_required"]), ("Preferred", score["missing_preferred"])):
            st.markdown(f"**{title}**")
            st.markdown(badges([m["label"] for m in items], "red") if items else ":gray[Nothing missing]")


def render_decision(detail: dict[str, Any], token: str) -> None:
    application_id = detail["id"]
    current = detail["status"]
    with st.container(border=True):
        st.markdown("#### Your decision")
        if current not in REVIEW_STATUSES:
            st.markdown(f"Status: **{current}**")
            st.caption("This status is managed in the Offer section.")
            return
        pick_col, save_col = st.columns([3, 1], vertical_alignment="bottom")
        new_status = pick_col.selectbox(
            "Status", REVIEW_STATUSES, index=REVIEW_STATUSES.index(current), key=f"status_{application_id}"
        )
        if save_col.button("Save status", type="primary", disabled=new_status == current, width="stretch"):
            call_api(update_application_status, token, application_id, new_status)
            st.session_state.flash = f"Saved: {detail['candidate']['name']} is now “{new_status}”."
            st.rerun()
        if detail["updated_by_name"]:
            st.caption(f"Last updated by {detail['updated_by_name']} on {format_time(detail['updated_at'])}")
        else:
            st.caption("Not reviewed yet — status was set automatically when they applied.")


def render_questions(detail: dict[str, Any], token: str) -> None:
    """AI-suggested (or template) interview questions, cached on the application."""
    stored = detail.get("interview_questions")
    with st.container(border=True):
        title_col, button_col = st.columns([3, 1], vertical_alignment="center")
        title_col.markdown("#### Interview questions")
        label = "Regenerate" if stored else "Generate interview questions"
        if button_col.button(label, icon=":material/quiz:", type="secondary" if stored else "primary", width="stretch"):
            with st.spinner("Preparing questions…"):
                call_api(generate_questions, token, detail["id"], bool(stored))
            st.rerun()
        if not stored:
            st.caption("Get 3 suggested questions based on this candidate's gaps, projects and the role.")
            return

        source_note = (
            "AI-generated suggestions, review before use."
            if stored["source"] == "ai"
            else "Standard questions (AI was unavailable), review before use."
        )
        st.caption(f"{source_note} Created {format_time(stored['generated_at'])}.")
        for number, q in enumerate(stored["questions"], start=1):
            with st.container(border=True):
                st.markdown(f"**{number}. {q['question']}**")
                st.caption(f"Focus: {q['focus_skill']} · Why asked: {q['why_asked']}")
        st.text_area(
            "Copy all",
            "\n\n".join(f"{n}. {q['question']}" for n, q in enumerate(stored["questions"], start=1)),
            height=160,
            key=f"copy_questions_{detail['id']}_{stored['generated_at']}",
        )


def render_candidate_detail(application_id: int, token: str) -> None:
    detail = call_api(get_application, token, application_id)
    score = detail["score"]
    st.subheader(f"3. Review {detail['candidate']['name']}")
    tab_names = ["Match & decision"]
    if detail["status"] in ("Shortlisted", *OFFER_STATUSES):
        tab_names.append("Offer")
    if detail["status"] in ("Offered", "Hired"):
        tab_names.append("Onboarding")
    tab_names.append("History")
    tabs = dict(zip(tab_names, st.tabs(tab_names)))
    with tabs["Match & decision"]:
        profile_col, score_col = st.columns([1, 1])
        with profile_col:
            render_profile(detail["candidate"])
        with score_col:
            render_score(score)
        render_skill_lists(score)
        st.info(f"**Why this score:** {score['rationale']}", icon=":material/lightbulb:")
        render_questions(detail, token)
        render_decision(detail, token)
    if "Offer" in tabs:
        with tabs["Offer"]:
            render_offer_tab(detail, token)
    if "Onboarding" in tabs:
        with tabs["Onboarding"]:
            render_onboarding_tab(detail, token)
    with tabs["History"]:
        render_history(application_id, token)


def render_history(application_id: int, token: str) -> None:
    events = call_api(get_events, token, application_id)
    if not events:
        st.caption("Nothing has happened on this application yet.")
        return
    for event in events:
        who = f" · {event['actor_name']}" if event["actor_name"] else ""
        st.markdown(f"**{format_time(event['created_at'])}**{who}  \n{event['message']}")


# ---------- Compare (reuses the application detail; no new scoring) ----------
ROW_RULE = '<hr style="margin: 0; border: none; border-top: 1px solid rgba(49, 51, 63, 0.15);">'


def _plain(text: str) -> str:
    return str(text).replace("[", "(").replace("]", ")")


def _best_indexes(values: list[float], higher_is_better: bool = True) -> set[int]:
    """Indexes holding the best value; empty when everyone ties (nothing to point out)."""
    if len(set(values)) <= 1:
        return set()
    best = max(values) if higher_is_better else min(values)
    return {i for i, v in enumerate(values) if v == best}


def _comparison_rows(details: list[dict[str, Any]]) -> list[tuple[str, list[str], set[int], list[str]]]:
    """(row label, headline per candidate, best indexes, extra markdown per candidate)."""
    scores = [d["score"] for d in details]
    rows = []

    totals = [s["total_score"] for s in scores]
    rows.append((
        "Match score",
        [f"{t:.1f} / 100" for t in totals],
        _best_indexes(totals),
        [f":{FIT_BADGE_COLORS.get(s['fit_label'], 'gray')}-badge[{s['fit_label']} fit]" for s in scores],
    ))
    for position, item in enumerate(scores[0]["breakdown"]):
        points = [s["breakdown"][position]["points"] for s in scores]
        rows.append((
            f"{item['criterion']} (of {item['weight']})",
            [f"{p:g} points" for p in points],
            _best_indexes(points),
            ["" for _ in scores],
        ))

    matched = [len(s["matched_required"]) for s in scores]
    total_required = [len(s["matched_required"]) + len(s["missing_required"]) for s in scores]
    rows.append((
        "Matched required skills",
        [f"{m} of {t}" for m, t in zip(matched, total_required)],
        _best_indexes([sum(x["credit"] for x in s["matched_required"]) for s in scores]),
        ["  \n".join(f"{_plain(x['label'])} {evidence_text(x)}" for x in s["matched_required"]) for s in scores],
    ))
    for key, label in (("missing_required", "Missing required skills"), ("missing_preferred", "Missing preferred skills")):
        counts = [len(s[key]) for s in scores]
        rows.append((
            label,
            [", ".join(_plain(x["label"]) for x in s[key]) or "Nothing missing" for s in scores],
            _best_indexes(counts, higher_is_better=False),
            ["" for _ in scores],
        ))

    experience = [d["candidate"]["years_experience"] for d in details]
    rows.append(("Experience", [years(y) for y in experience], _best_indexes(experience), ["" for _ in scores]))
    education_points = [
        next(i["points"] for i in s["breakdown"] if i["key"] == "education") for s in scores
    ]
    rows.append((
        "Education",
        [_plain(d["candidate"]["education"].get("degree") or "Not given") for d in details],
        _best_indexes(education_points),
        ["" for _ in scores],
    ))
    rows.append(("Status", [d["status"] for d in details], set(), ["" for _ in scores]))
    return rows


def render_compare(rows: list[dict[str, Any]], token: str, job_id: int) -> None:
    st.caption("Pick 2 or 3 applicants to see them side by side. The best value in each row is highlighted.")
    if len(rows) < 2:
        st.info("At least two people need to apply before you can compare them.")
        return
    names = {r["application_id"]: f"#{r['rank']} {r['name']} ({r['candidate_code']})" for r in rows}
    chosen = st.multiselect(
        "Candidates to compare",
        list(names),
        format_func=names.get,
        max_selections=3,
        key=f"compare_{job_id}",
        placeholder="Choose 2 or 3 candidates",
    )
    if len(chosen) < 2:
        st.caption("Choose at least two candidates to start comparing.")
        return

    details = [call_api(get_application, token, application_id) for application_id in chosen]
    widths = [1.2] + [2] * len(details)
    with st.container(border=True):
        header = st.columns(widths)
        header[0].markdown("**Candidate**")
        for col, detail in zip(header[1:], details):
            col.markdown(f"**{_plain(detail['candidate']['name'])}**  \n:gray[{detail['candidate']['candidate_code']}]")
        for label, headlines, best, extras in _comparison_rows(details):
            st.html(ROW_RULE)
            cols = st.columns(widths)
            cols[0].markdown(f"**{label}**")
            for i, (col, headline, extra) in enumerate(zip(cols[1:], headlines, extras)):
                text = f":green-background[**{headline}**] ⭐" if i in best else headline
                col.markdown(text + (f"  \n{extra}" if extra else ""))
    st.caption("⭐ = best in that row. Scores support your judgement; they don't replace it.")


# ---------- Export ----------
def render_export(rows: list[dict[str, Any]], token: str, job_id: int) -> None:
    st.caption("Download a spreadsheet of candidates, in ranked order, to share with the hiring team.")
    chosen = st.multiselect(
        "Include candidates whose status is", STATUSES, default=["Shortlisted"], key=f"export_status_{job_id}"
    )
    if not chosen:
        st.info("Choose at least one status to export.")
        return
    count = sum(r["status"] in chosen for r in rows)
    if count == 0:
        st.info(f"Nothing to export yet: no candidates are {' or '.join(chosen)} for this job.")
        return
    data, filename = call_api(export_csv, token, job_id, tuple(chosen))
    st.download_button(
        "Download shortlist (CSV)",
        data,
        file_name=filename,
        mime="text/csv",
        type="primary",
        icon=":material/download:",
        on_click="ignore",
    )
    st.caption(f"{count} candidate{'' if count == 1 else 's'} · opens in Excel or Google Sheets.")


# ---------- Page ----------
user = require_role("recruiter")
render_sidebar(user)
token = st.session_state.token

if flash := st.session_state.pop("flash", None):
    st.toast(flash, icon=":material/check_circle:")

st.title("Candidate Review")
st.caption("See who applied, how well each person matches the job, and record your decisions.")
render_recruiter_notice()

jobs = call_api(list_jobs, token)
if not jobs:
    st.info("There are no jobs yet. Create one on the Manage Jobs page.")
    st.page_link("pages/recruiter_jobs.py", label="Go to Manage Jobs", icon=":material/work:")
    st.stop()

st.subheader("1. Choose a job")
st.caption("Closed jobs are still listed here so you can finish reviewing them.")
titles = {j["id"]: j["title"] + ("" if j["is_active"] else " (closed)") for j in jobs}
job_ids = list(titles)
if (preselected := st.session_state.pop("review_job_id", None)) in job_ids:
    st.session_state.review_job = preselected  # set by "Add Candidate" / "Manage Jobs"
job_id = st.selectbox("Job", job_ids, key="review_job", format_func=titles.get, label_visibility="collapsed")
ranking = call_api(get_job_ranking, token, job_id)
render_about_job(ranking["job"])
render_summary(ranking["rows"])

st.subheader("2. Review ranked candidates")
if not ranking["rows"]:
    st.info("No one has applied for this job yet. You can add a candidate yourself on the Add Candidate page.")
    st.page_link("pages/recruiter_add_candidate.py", label="Add a candidate", icon=":material/person_add:")
    st.stop()

ranked_tab, compare_tab, export_tab = st.tabs(["Ranked list", "Compare candidates", "Download shortlist"])
with ranked_tab:
    st.caption("Highest match first. Click a row to see the full picture for that candidate.")
    selected = render_ranking_table(ranking["rows"], job_id)
with compare_tab:
    render_compare(ranking["rows"], token, job_id)
with export_tab:
    render_export(ranking["rows"], token, job_id)

focus = st.session_state.get("review_focus")  # set by the Onboarding Tracker
if selected:
    st.session_state.pop("review_focus", None)
elif focus in {r["application_id"] for r in ranking["rows"]}:
    selected = next(r for r in ranking["rows"] if r["application_id"] == focus)
if selected:
    render_candidate_detail(selected["application_id"], token)
else:
    st.caption("👆 Select a candidate in the Ranked list to see their details and record a decision.")
