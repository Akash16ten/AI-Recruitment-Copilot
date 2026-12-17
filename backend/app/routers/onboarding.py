"""Onboarding: the pre-onboarding checklist, the first-days plan and "Mark as joined".

Candidates only see and change their OWN candidate-owned tasks. HR tasks, other candidates'
tasks and uploaded files are never exposed to them.
"""

from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.auth import require_role
from app.config import get_settings
from app.database import get_db
from app.models import (
    Application,
    ApplicationStatus,
    Candidate,
    Offer,
    OfferStatus,
    OnboardingTask,
    Role,
    TaskStatus,
    User,
)
from app.routers.applications import _load_application
from app.schemas import (
    ChangesRequest,
    JoinRequest,
    MyOnboardingOut,
    OfferOut,
    OnboardingOut,
    Plan306090,
    PlanDraftOut,
    PlanIn,
    PlanOut,
    SuggestedTask,
    TaskIn,
    TaskOut,
    TaskSuggestionsOut,
    TaskUpdate,
)
from app.services import activity
from app.services.ai import draft_30_60_90_plan, suggest_onboarding_tasks
from app.services.offers import settings as offer_settings
from app.services.onboarding import (
    ONBOARDING,
    PRE,
    UploadRejected,
    check_upload,
    clean_form_answers,
    create_plan,
    media_type_for,
    missing_skills,
    next_sort_order,
    progress,
    resolve_upload,
    store_upload,
    template_plan,
)

router = APIRouter(tags=["onboarding"])
require_recruiter = require_role(Role.RECRUITER)
require_candidate = require_role(Role.CANDIDATE)
EDITABLE_BY_CANDIDATE = (TaskStatus.PENDING, TaskStatus.SUBMITTED, TaskStatus.NEEDS_CHANGES)


def _not_found(what: str = "Task") -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{what} not found.")


def _conflict(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)


def _accepted_application(db: Session, application_id: int) -> Application:
    application = _load_application(db, application_id)
    if application.offer is None or application.offer.status != OfferStatus.ACCEPTED:
        raise _conflict("Onboarding starts once the candidate has accepted an offer.")
    return application


def _task(db: Session, task_id: int) -> OnboardingTask:
    task = db.get(
        OnboardingTask, task_id,
        options=[joinedload(OnboardingTask.application).joinedload(Application.candidate)],
    )
    if task is None:
        raise _not_found()
    return task


def _plan_out(application: Application) -> PlanOut | None:
    plan = application.onboarding_plan
    if plan is None:
        return None
    return PlanOut(
        buddy_name=plan.buddy_name,
        day1_schedule=plan.day1_schedule,
        plan_30_60_90=Plan306090(**plan.plan_30_60_90) if plan.plan_30_60_90 else None,
        source=plan.source,
        updated_at=plan.updated_at,
    )


def _onboarding_out(application: Application) -> OnboardingOut:
    tasks = application.onboarding_tasks
    accepted = application.offer if application.offer and application.offer.status == OfferStatus.ACCEPTED else None
    return OnboardingOut(
        application_id=application.id,
        candidate_name=application.candidate.name,
        job_title=application.job.title,
        application_status=application.status.value,
        offer=OfferOut.model_validate(accepted) if accepted else None,
        tasks=[TaskOut.model_validate(t) for t in tasks],
        pre_onboarding_progress=progress(t for t in tasks if t.stage == PRE),
        candidate_progress=progress(t for t in tasks if t.owner == "candidate" and t.stage == PRE),
        plan=_plan_out(application),
    )


# ---------- Recruiter ----------
@router.get("/applications/{application_id}/onboarding", response_model=OnboardingOut, dependencies=[Depends(require_recruiter)])
def get_onboarding(application_id: int, db: Session = Depends(get_db)) -> OnboardingOut:
    return _onboarding_out(_load_application(db, application_id))


@router.post("/applications/{application_id}/onboarding/tasks", response_model=TaskOut, status_code=status.HTTP_201_CREATED)
def add_task(
    application_id: int, body: TaskIn, user: User = Depends(require_recruiter), db: Session = Depends(get_db)
) -> OnboardingTask:
    application = _accepted_application(db, application_id)
    task = OnboardingTask(
        application_id=application.id,
        title=body.title.strip(),
        description=body.description.strip(),
        category=body.category,
        owner=body.owner,
        stage=body.stage,
        action="upload" if body.requires_upload else "checkbox",
        details={},
        due_date=body.due_date,
        requires_upload=body.requires_upload,
        requires_verification=body.requires_verification,
        source=body.source,
        sort_order=next_sort_order(application),
    )
    db.add(task)
    activity.log_event(db, application, "task_added", f"Task added: “{task.title}” ({body.source}).", user)
    if body.owner == "candidate":
        activity.notify_candidate(db, application, f"New onboarding task: {task.title}", activity.PAGE_MY_ONBOARDING)
    db.commit()
    return task


@router.post(
    "/applications/{application_id}/onboarding/suggestions",
    response_model=TaskSuggestionsOut,
    dependencies=[Depends(require_recruiter)],
)
def suggest_tasks(application_id: int, db: Session = Depends(get_db)) -> TaskSuggestionsOut:
    """Up to 3 role-specific task ideas (AI, or the keyword fallback). Nothing is saved."""
    application = _accepted_application(db, application_id)
    offer = application.offer
    existing = [t.title for t in application.onboarding_tasks]
    result, source = suggest_onboarding_tasks(application.job, offer.designation, existing)
    return TaskSuggestionsOut(
        suggestions=[
            SuggestedTask(**s.model_dump(), due_date=offer.joining_date + timedelta(days=s.due_offset_days))
            for s in result.tasks
        ],
        source=source,
    )


# ---------- First days: plan and joining ----------
@router.put("/applications/{application_id}/onboarding/plan", response_model=PlanOut)
def save_plan(
    application_id: int, body: PlanIn, user: User = Depends(require_recruiter), db: Session = Depends(get_db)
) -> PlanOut:
    """Save the buddy, Day-1 schedule and 30-60-90 plan the recruiter has reviewed."""
    application = _accepted_application(db, application_id)
    plan = create_plan(db, application)
    plan.buddy_name = body.buddy_name.strip()
    plan.day1_schedule = [item.model_dump() for item in body.day1_schedule]
    plan.plan_30_60_90 = body.plan_30_60_90.model_dump()
    plan.source = body.source
    plan.updated_by = user.id
    activity.log_event(db, application, "plan_updated", "First-days plan updated" + (" (AI draft, reviewed)." if body.source == "ai" else "."), user)
    activity.notify_candidate(db, application, "Your first-days plan has been updated.", activity.PAGE_MY_ONBOARDING)
    db.commit()
    db.refresh(application, ["onboarding_plan"])
    return _plan_out(application)


@router.post(
    "/applications/{application_id}/onboarding/plan/draft",
    response_model=PlanDraftOut,
    dependencies=[Depends(require_recruiter)],
)
def draft_plan(application_id: int, db: Session = Depends(get_db)) -> PlanDraftOut:
    """A 30-60-90 draft (AI, or the role template). Nothing is saved until the recruiter saves it."""
    application = _accepted_application(db, application_id)
    gaps = missing_skills(application)
    plan, source = draft_30_60_90_plan(application, gaps, fallback=lambda: template_plan(application, gaps))
    return PlanDraftOut(plan=plan, source=source, missing_skills=gaps)


@router.post("/applications/{application_id}/joined", response_model=OnboardingOut)
def mark_joined(
    application_id: int, body: JoinRequest, user: User = Depends(require_recruiter), db: Session = Depends(get_db)
) -> OnboardingOut:
    """HR confirms the new hire has joined: the application becomes Hired."""
    application = _accepted_application(db, application_id)
    if application.status == ApplicationStatus.HIRED:
        raise _conflict("This candidate is already marked as joined.")
    joining = application.offer.joining_date
    if date.today() < joining and not body.override:
        raise _conflict(f"The joining date is {joining:%d %b %Y}. Confirm if they joined early.")
    application.status = ApplicationStatus.HIRED
    application.updated_by = user.id
    activity.log_event(db, application, "status_changed", "Marked as joined: status is now Hired.", user)
    activity.notify_candidate(db, application, "Welcome aboard! 🎉 Your first-days plan is ready.", activity.PAGE_MY_ONBOARDING)
    db.commit()
    db.refresh(application)
    return _onboarding_out(application)


@router.patch("/onboarding/tasks/{task_id}", response_model=TaskOut, dependencies=[Depends(require_recruiter)])
def update_task(task_id: int, body: TaskUpdate, db: Session = Depends(get_db)) -> OnboardingTask:
    task = _task(db, task_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        if value is not None or field == "due_date":
            setattr(task, field, value.strip() if isinstance(value, str) else value)
    db.commit()
    return task


@router.delete("/onboarding/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task(task_id: int, user: User = Depends(require_recruiter), db: Session = Depends(get_db)) -> None:
    task = _task(db, task_id)
    if task.status != TaskStatus.PENDING:
        raise _conflict("Only tasks that haven't been started can be deleted.")
    activity.log_event(db, task.application, "task_deleted", f"Task removed: “{task.title}”.", user)
    db.delete(task)
    db.commit()


@router.post("/onboarding/tasks/{task_id}/verify", response_model=TaskOut)
def verify_task(task_id: int, user: User = Depends(require_recruiter), db: Session = Depends(get_db)) -> OnboardingTask:
    task = _task(db, task_id)
    if task.owner != "candidate" or task.status != TaskStatus.SUBMITTED:
        raise _conflict("Only tasks the candidate has submitted can be verified.")
    task.status = TaskStatus.VERIFIED
    task.verified_by = user.id
    task.hr_comment = None
    task.completed_at = datetime.now(timezone.utc)
    activity.log_event(db, task.application, "task_verified", f"Verified “{task.title}”.", user)
    activity.notify_candidate(db, task.application, f"“{task.title}” has been verified ✓", activity.PAGE_MY_ONBOARDING)
    db.commit()
    return task


@router.post("/onboarding/tasks/{task_id}/request-changes", response_model=TaskOut)
def request_changes(
    task_id: int, body: ChangesRequest, user: User = Depends(require_recruiter), db: Session = Depends(get_db)
) -> OnboardingTask:
    task = _task(db, task_id)
    if task.owner != "candidate" or task.status not in (TaskStatus.SUBMITTED, TaskStatus.VERIFIED, TaskStatus.DONE):
        raise _conflict("Changes can only be requested on something the candidate has submitted.")
    task.status = TaskStatus.NEEDS_CHANGES
    task.hr_comment = body.comment.strip()
    task.completed_at = None
    activity.log_event(db, task.application, "task_needs_changes", f"Asked for changes on “{task.title}”: {task.hr_comment}", user)
    activity.notify_candidate(
        db, task.application, f"Please update “{task.title}”: {task.hr_comment}", activity.PAGE_MY_ONBOARDING
    )
    db.commit()
    return task


@router.post("/onboarding/tasks/{task_id}/complete", response_model=TaskOut)
def complete_hr_task(task_id: int, user: User = Depends(require_recruiter), db: Session = Depends(get_db)) -> OnboardingTask:
    """HR marks one of its own tasks as done (onboarding-stage tasks only after joining)."""
    task = _task(db, task_id)
    if task.owner != "hr":
        raise _conflict("Candidate tasks are completed by the candidate, then verified.")
    if task.stage == ONBOARDING and task.application.status.value != "Hired":
        raise _conflict("These tasks start once the candidate has joined.")
    task.status = TaskStatus.DONE
    task.verified_by = user.id
    task.completed_at = datetime.now(timezone.utc)
    activity.log_event(db, task.application, "task_done", f"HR completed “{task.title}”.", user)
    db.commit()
    return task


@router.get("/onboarding/tasks/{task_id}/file", dependencies=[Depends(require_recruiter)])
def task_file(task_id: int, db: Session = Depends(get_db)) -> FileResponse:
    task = _task(db, task_id)
    path = resolve_upload(task.file_path) if task.file_path else None
    if path is None:
        raise _not_found("File")
    return FileResponse(path, media_type=media_type_for(path), filename=task.file_name or path.name)


# ---------- Candidate ----------
def _my_onboarding_application(db: Session, user: User) -> Application | None:
    """The candidate's most recent application with an accepted offer."""
    return db.scalar(
        select(Application)
        .join(Application.candidate)
        .join(Application.offer)
        .where(Candidate.user_id == user.id, Offer.status == OfferStatus.ACCEPTED)
        .options(joinedload(Application.job), joinedload(Application.offer))
        .order_by(Offer.responded_at.desc(), Application.id.desc())
        .limit(1)
    )


def my_visible_tasks(application: Application) -> list[OnboardingTask]:
    """Candidate-owned tasks only; onboarding-stage ones appear once they've joined."""
    hired = application.status.value == "Hired"
    return [t for t in application.onboarding_tasks if t.owner == "candidate" and (t.stage == PRE or hired)]


@router.get("/me/onboarding", response_model=MyOnboardingOut | None)
def my_onboarding(user: User = Depends(require_candidate), db: Session = Depends(get_db)) -> MyOnboardingOut | None:
    application = _my_onboarding_application(db, user)
    if application is None:
        return None
    offer = application.offer
    tasks = my_visible_tasks(application)
    return MyOnboardingOut(
        application_id=application.id,
        job_title=application.job.title,
        designation=offer.designation,
        company_name=offer_settings()["company_name"],
        joining_date=offer.joining_date,
        days_to_join=(offer.joining_date - date.today()).days,
        work_location=offer.work_location,
        reporting_manager=offer.reporting_manager,
        application_status=application.status.value,
        tasks=[TaskOut.model_validate(t) for t in tasks],
        progress=progress(tasks),
        plan=_plan_out(application),
    )


@router.post("/me/onboarding/tasks/{task_id}/submit", response_model=TaskOut)
async def submit_task(
    task_id: int,
    note: str = Form("", max_length=2000),
    form_answers: str = Form("", max_length=10_000),
    acknowledged: bool = Form(False),
    file: UploadFile | None = File(None),
    user: User = Depends(require_candidate),
    db: Session = Depends(get_db),
) -> OnboardingTask:
    task = db.scalar(
        select(OnboardingTask)
        .join(OnboardingTask.application)
        .join(Application.candidate)
        .where(OnboardingTask.id == task_id, Candidate.user_id == user.id, OnboardingTask.owner == "candidate")
        .options(joinedload(OnboardingTask.application).joinedload(Application.candidate))
    )
    if task is None or task not in my_visible_tasks(task.application):
        raise _not_found()  # HR tasks and other people's tasks look like they don't exist
    if task.action == "auto" or task.status not in EDITABLE_BY_CANDIDATE:
        raise _conflict("This task is already complete.")

    try:
        limit = int(get_settings().upload_max_mb * 1024 * 1024) + 1  # +1 so "too large" is detectable
        content = await file.read(limit) if file is not None and file.filename else b""
        if task.action == "form":
            task.candidate_note = clean_form_answers(task, form_answers)
        elif task.action == "acknowledge" and not acknowledged:
            raise UploadRejected("Please tick the box to confirm.")
        else:
            task.candidate_note = note.strip() or task.candidate_note
        needs_new_file = task.requires_upload and (task.file_path is None or task.status == TaskStatus.NEEDS_CHANGES)
        if content:
            extension, _ = check_upload(content)
            task.file_path = store_upload(task.application_id, task.id, content, extension)
            task.file_name = (file.filename or f"document.{extension}")[-200:]
        elif needs_new_file:
            raise UploadRejected("Please choose a file to upload.")
        elif task.action == "upload" and not task.file_path and not note.strip():
            raise UploadRejected("Please upload a file or add a short note.")
    except UploadRejected as err:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(err)) from None

    application = task.application
    if task.requires_verification:
        task.status = TaskStatus.SUBMITTED
        task.completed_at = None
        activity.log_event(db, application, "task_submitted", f"Submitted “{task.title}” for review.", user)
        activity.notify_recruiters(
            db, f"{application.candidate.name} submitted “{task.title}” for review.", activity.PAGE_TRACKER
        )
    else:
        task.status = TaskStatus.DONE
        task.completed_at = datetime.now(timezone.utc)
        activity.log_event(db, application, "task_done", f"Completed “{task.title}”.", user)
    task.hr_comment = None  # the request for changes has been answered
    db.commit()
    return task

