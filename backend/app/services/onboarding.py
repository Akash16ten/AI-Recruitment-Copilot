"""Pre-onboarding checklist and onboarding helpers.

Tasks come from backend/config/pre_onboarding_tasks.json; the Day-1 schedule, after-joining
tasks and the fallback 30-60-90 plan from backend/config/onboarding_plan_template.json. Uploaded files are fictional demo
documents only; they are stored under UPLOAD_DIR and served only to the owner's recruiters.
"""

import json
import uuid
from collections.abc import Iterable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings, load_json_config
from app.labels import skill_label
from app.models import COMPLETE_TASK_STATUSES, Application, OnboardingPlan, OnboardingTask, TaskStatus
from app.schemas import Plan306090, Progress
from app.services.scoring import score_records

PRE = "pre_onboarding"
ONBOARDING = "onboarding"

# Accepted upload types, recognised by their first bytes (never by file name).
_SIGNATURES = {
    b"%PDF-": ("pdf", "application/pdf"),
    b"\xff\xd8\xff": ("jpg", "image/jpeg"),
    b"\x89PNG\r\n\x1a\n": ("png", "image/png"),
}


class UploadRejected(ValueError):
    """The file can't be accepted; the message is written for the candidate."""


# ---------- Checklist ----------
def _task_from_spec(application: Application, spec: dict[str, Any], stage: str, order: int, joining: date) -> OnboardingTask:
    task = OnboardingTask(
        application_id=application.id,
        title=spec["title"],
        description=spec.get("description", ""),
        category=spec["category"],
        owner=spec["owner"],
        stage=stage,
        action=spec.get("action", "checkbox"),
        details=spec.get("details", {}),
        due_date=joining + timedelta(days=spec.get("due_offset_days", 0)),
        requires_upload=spec.get("requires_upload", False),
        requires_verification=spec.get("requires_verification", False),
        source="template",
        sort_order=order,
    )
    if task.action == "auto":
        task.status = TaskStatus.DONE
        task.completed_at = datetime.now(timezone.utc)
    return task


def generate_checklist(db: Session, application: Application) -> list[OnboardingTask]:
    """Create the pre-onboarding tasks once (idempotent). Due date = joining date + offset."""
    existing = [t for t in application.onboarding_tasks if t.stage == PRE]
    if existing or application.offer is None:
        return existing
    joining = application.offer.joining_date
    tasks = [
        _task_from_spec(application, spec, PRE, order, joining)
        for order, spec in enumerate(load_json_config("pre_onboarding_tasks.json")["tasks"], start=1)
    ]
    db.add_all(tasks)
    db.flush()
    db.refresh(application, ["onboarding_tasks"])
    return tasks


def generate_after_joining_tasks(db: Session, application: Application) -> list[OnboardingTask]:
    """Onboarding-stage tasks (HR setup + the new hire's first days). Idempotent."""
    existing = [t for t in application.onboarding_tasks if t.stage == ONBOARDING]
    if existing or application.offer is None:
        return existing
    start = next_sort_order(application)
    tasks = [
        _task_from_spec(application, spec, ONBOARDING, start + i, application.offer.joining_date)
        for i, spec in enumerate(plan_template()["onboarding_tasks"])
    ]
    db.add_all(tasks)
    db.flush()
    db.refresh(application, ["onboarding_tasks"])
    return tasks


def start_onboarding(db: Session, application: Application) -> None:
    """Called when a candidate accepts an offer. Safe to call more than once."""
    generate_checklist(db, application)
    generate_after_joining_tasks(db, application)
    create_plan(db, application)


# ---------- First days: Day-1 schedule and 30-60-90 plan ----------
def plan_template() -> dict[str, Any]:
    return load_json_config("onboarding_plan_template.json")


class _Blank(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def _fill(text: str, values: dict[str, str]) -> str:
    return text.format_map(_Blank(values))


def missing_skills(application: Application) -> list[str]:
    """Required (then preferred) skills the rule-based score found missing: what to learn first."""
    score = score_records(application.job, application.candidate)
    return [m.label for m in [*score.missing_required, *score.missing_preferred]]


def _plan_values(application: Application, buddy: str = "") -> dict[str, str]:
    offer = application.offer
    job = application.job
    return {
        "role": offer.designation if offer else job.title,
        "department": offer.department if offer else job.department,
        "manager": (offer.reporting_manager if offer else "") or "your manager",
        "buddy": buddy or "your buddy",
        "skills": ", ".join(skill_label(s) for s in job.required_skills[:3]) or "the team's core tools",
    }


def template_plan(application: Application, gaps: list[str] | None = None) -> Plan306090:
    """Fallback plan built from the role and the candidate's missing skills (no AI)."""
    config = plan_template()
    values = _plan_values(application)
    gaps = missing_skills(application) if gaps is None else gaps
    stages: dict[str, list[str]] = {}
    for stage, lines in config["plan"].items():
        bullets = [_fill(line, values) for line in lines]
        if gaps:
            bullets.insert(1, _fill(config["gap_lines"][stage], {**values, "gap": ", ".join(gaps[:2])}))
        stages[stage] = bullets[:4]
    return Plan306090(**stages)


def default_day1(application: Application, buddy: str = "") -> list[dict[str, str]]:
    values = _plan_values(application, buddy)
    return [{k: _fill(v, values) for k, v in item.items()} for item in plan_template()["day1_schedule"]]


def create_plan(db: Session, application: Application, buddy: str = "") -> OnboardingPlan:
    """The first-days plan from the template. Idempotent: an existing plan is kept."""
    if application.onboarding_plan is not None:
        return application.onboarding_plan
    plan = OnboardingPlan(
        application_id=application.id,
        buddy_name=buddy,
        day1_schedule=default_day1(application, buddy),
        plan_30_60_90=template_plan(application).model_dump(),
        source="template",
    )
    db.add(plan)
    db.flush()
    db.refresh(application, ["onboarding_plan"])
    return plan


def next_sort_order(application: Application) -> int:
    return max((t.sort_order for t in application.onboarding_tasks), default=0) + 1


def progress(tasks: Iterable[OnboardingTask]) -> Progress:
    tasks = list(tasks)
    complete = sum(t.status in COMPLETE_TASK_STATUSES for t in tasks)
    return Progress(total=len(tasks), complete=complete, percent=round(100 * complete / len(tasks)) if tasks else 0)


def is_overdue(task: OnboardingTask, today: date | None = None) -> bool:
    return (
        task.due_date is not None
        and task.status not in COMPLETE_TASK_STATUSES
        and task.due_date < (today or date.today())
    )


# ---------- Candidate submissions ----------
def check_upload(content: bytes, max_mb: float | None = None) -> tuple[str, str]:
    """(extension, media type) if the bytes are a PDF/JPG/PNG within the size limit."""
    limit = (max_mb or get_settings().upload_max_mb) * 1024 * 1024
    if len(content) > limit:
        raise UploadRejected(f"That file is too large. The limit is {max_mb or get_settings().upload_max_mb:g} MB.")
    for signature, kind in _SIGNATURES.items():
        if content.startswith(signature):
            return kind
    raise UploadRejected("Please upload a PDF, JPG or PNG file.")


def store_upload(application_id: int, task_id: int, content: bytes, extension: str) -> str:
    """Save under UPLOAD_DIR/app<id>/ with a random name. Returns the path relative to UPLOAD_DIR."""
    relative = Path(f"app{application_id}") / f"task{task_id}_{uuid.uuid4().hex[:12]}.{extension}"
    target = upload_root() / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return relative.as_posix()


def upload_root() -> Path:
    return Path(get_settings().upload_dir).resolve()


def resolve_upload(relative: str) -> Path | None:
    """Absolute path of a stored upload, refusing anything outside UPLOAD_DIR."""
    root = upload_root()
    path = (root / relative).resolve()
    return path if path.is_relative_to(root) and path.is_file() else None


def media_type_for(path: Path) -> str:
    return {"pdf": "application/pdf", "jpg": "image/jpeg", "png": "image/png"}.get(path.suffix.lstrip("."), "application/octet-stream")


def clean_form_answers(task: OnboardingTask, raw: str) -> str:
    """Validate the mini-form against the task's fields; returns the answers as JSON text."""
    try:
        answers = json.loads(raw or "{}")
    except ValueError:
        raise UploadRejected("We couldn't read the form. Please try again.") from None
    if not isinstance(answers, dict):
        raise UploadRejected("We couldn't read the form. Please try again.")
    fields = task.details.get("form_fields", [])
    cleaned: dict[str, str] = {}
    missing = []
    for field in fields:
        value = str(answers.get(field["key"], "") or "").strip()[:200]
        if field.get("type") == "select" and value and value not in field.get("options", []):
            raise UploadRejected(f"Please choose a valid option for “{field['label']}”.")
        if field.get("required") and not value:
            missing.append(field["label"])
        cleaned[field["key"]] = value
    if missing:
        raise UploadRejected(f"Please fill in: {', '.join(missing)}.")
    return json.dumps(cleaned, ensure_ascii=False)


# ---------- Demo seed ----------
def seed_progress(db: Session, application: Application, spec: dict[str, Any]) -> None:
    """Demo only: mark some checklist tasks as done/submitted so the tracker isn't empty."""
    now = datetime.now(timezone.utc)
    answers = spec.get("task_answers", {})
    for task in application.onboarding_tasks:
        if task.title in answers:
            task.candidate_note = json.dumps(answers[task.title], ensure_ascii=False)
        if task.title in spec.get("completed_tasks", []):
            task.status = TaskStatus.VERIFIED if task.requires_verification else TaskStatus.DONE
            task.completed_at = now
        elif task.title in spec.get("submitted_tasks", []):
            task.status = TaskStatus.SUBMITTED
        if task.requires_upload and task.status != TaskStatus.PENDING:
            task.file_name = "sample_document.pdf"  # placeholder: no file stored for seed data
    if spec.get("buddy_name") and application.onboarding_plan is not None:
        plan = application.onboarding_plan
        plan.buddy_name = spec["buddy_name"]
        plan.day1_schedule = default_day1(application, spec["buddy_name"])
