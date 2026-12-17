"""Pre-onboarding checklist and onboarding helpers.

Tasks come from backend/config/pre_onboarding_tasks.json. Uploaded files are fictional demo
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
from app.models import COMPLETE_TASK_STATUSES, Application, OnboardingTask, TaskStatus
from app.schemas import Progress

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


def start_onboarding(db: Session, application: Application) -> None:
    """Called when a candidate accepts an offer. Safe to call more than once."""
    generate_checklist(db, application)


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
