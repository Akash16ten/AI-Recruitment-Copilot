"""Job management rules and the shortlist CSV export (recruiter only)."""

import csv
import io
import re
from collections.abc import Iterable
from datetime import date
from typing import Any

from app.config import load_json_config
from app.labels import education_level_label, skill_label
from app.models import Application, Job
from app.schemas import JobFormOptions, JobIn, LabelledOption, ScoreResult
from app.services.scoring import CRITERIA, InvalidWeightsError, normalize_skill, resolve_weights

MAX_MIN_EXPERIENCE_YEARS = 60
EXPORT_COLUMNS = [
    "rank", "candidate_code", "name", "total_score", "fit_label", "status",
    "matched_required", "missing_required", "matched_preferred", "missing_preferred",
    "years_experience", "education", "updated_by", "updated_at",
]
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


class JobValidationError(ValueError):
    """A job can't be saved; the message is written for the recruiter."""


def _normalized(skills: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(s for s in (normalize_skill(raw) for raw in skills) if s))


def validate_job(body: JobIn) -> dict[str, Any]:
    """Check a job and return the values to store (canonical skills, full weights)."""
    title = body.title.strip()
    if not title:
        raise JobValidationError("Please give the job a title.")
    required = _normalized(body.required_skills)
    if not required:
        raise JobValidationError("Add at least one required skill.")
    preferred = [s for s in _normalized(body.preferred_skills) if s not in required]
    if not 0 <= body.min_experience_years <= MAX_MIN_EXPERIENCE_YEARS:
        raise JobValidationError(
            f"Minimum experience must be between 0 and {MAX_MIN_EXPERIENCE_YEARS} years."
        )
    levels = load_json_config("education_levels.json")["levels"]
    if body.education_level not in levels:
        names = ", ".join(education_level_label(level) for level in levels)
        raise JobValidationError(f"Choose an education level from: {names}.")
    try:
        weights = resolve_weights(body.weights)
    except InvalidWeightsError as err:
        raise JobValidationError(f"Scoring weights: {err}") from None
    return {
        "title": title,
        "department": body.department.strip(),
        "location": body.location.strip(),
        "description": body.description.strip(),
        "required_skills": required,
        "preferred_skills": preferred,
        "min_experience_years": body.min_experience_years,
        "education_level": body.education_level,
        "weights": weights,
    }


# Fields the interview-question prompt is built from; changing any makes cached questions stale.
QUESTION_FIELDS = ("title", "description", "required_skills", "preferred_skills", "min_experience_years")


def apply_job_changes(job: Job, values: dict[str, Any]) -> bool:
    """Write values onto the job. Returns True if cached interview questions became stale."""
    stale = any(getattr(job, field) != values[field] for field in QUESTION_FIELDS)
    for field, value in values.items():
        setattr(job, field, value)
    return stale


def clear_cached_questions(applications: Iterable[Application]) -> None:
    for application in applications:
        application.interview_questions = None


def form_options(existing_jobs: Iterable[Job]) -> JobFormOptions:
    """Known skills (config + skills already used by jobs) and education levels, with labels."""
    known: set[str] = set(load_json_config("skill_display_names.json"))
    known |= set(load_json_config("skill_aliases.json").values())
    for source, implied in load_json_config("skill_implications.json").items():
        known |= {source, *implied}
    for job in existing_jobs:
        known |= {*job.required_skills, *job.preferred_skills}
    skills = sorted((LabelledOption(value=s, label=skill_label(s)) for s in known), key=lambda o: o.label.lower())
    levels = load_json_config("education_levels.json")["levels"]
    return JobFormOptions(
        skills=skills,
        education_levels=[
            LabelledOption(value=level, label=education_level_label(level))
            for level in sorted(levels, key=levels.get)
        ],
        default_weights=dict(load_json_config("default_weights.json")),
        criteria=CRITERIA,
    )


# ---------- CSV export ----------
def _safe_cell(value: Any) -> Any:
    """Stop spreadsheet apps from running text as a formula (names are user-entered)."""
    if isinstance(value, str) and value.startswith(_FORMULA_START):
        return "'" + value
    return value


def _labels(items: Iterable[Any]) -> str:
    return "; ".join(item.label for item in items)


def _education_text(education: dict[str, Any]) -> str:
    return ", ".join(str(part) for part in (education.get("degree"), education.get("field")) if part)


def export_csv(ranked: list[tuple[int, Application, ScoreResult]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(EXPORT_COLUMNS)
    for rank, application, result in ranked:
        candidate = application.candidate
        writer.writerow([
            _safe_cell(cell)
            for cell in (
                rank,
                candidate.candidate_code,
                candidate.name,
                result.total_score,
                result.fit_label,
                application.status.value,
                _labels(result.matched_required),
                _labels(result.missing_required),
                _labels(result.matched_preferred),
                _labels(result.missing_preferred),
                candidate.years_experience,
                _education_text(candidate.education or {}),
                application.updated_by_name or "",
                application.updated_at.isoformat(timespec="seconds"),
            )
        ])
    return buffer.getvalue()


def export_filename(job_title: str, statuses: list[str], today: date) -> str:
    """E.g. backend-engineer-python_shortlisted_2026-12-17.csv"""
    slug = re.sub(r"[^a-z0-9]+", "-", job_title.lower()).strip("-") or "job"
    status_part = "-".join(s.lower() for s in statuses)
    return f"{slug}_{status_part}_{today.isoformat()}.csv"
