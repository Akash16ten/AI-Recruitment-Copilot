"""Candidate self-service portal.

STRICT: nothing here ever returns scores, fit labels, ranks, interview questions or
any other candidate's data. Responses use dedicated schemas with no such fields.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.auth import require_role
from app.config import load_json_config
from app.database import get_db
from app.models import Application, Candidate, Job, Role, User
from app.schemas import ApplyRequest, JobOut, MyApplicationOut, MyJobOut, ProfileIn, ProfileOut
from app.services.candidates import (
    apply_profile,
    email_in_use,
    missing_profile_fields,
    next_candidate_code,
)
from app.services.jobs import clear_cached_questions

router = APIRouter(prefix="/me", tags=["candidate portal"])
require_candidate = require_role(Role.CANDIDATE)


def _own_profile(db: Session, user: User) -> Candidate | None:
    return db.scalar(select(Candidate).where(Candidate.user_id == user.id))


def _profile_out(candidate: Candidate) -> ProfileOut:
    missing = missing_profile_fields(candidate)
    return ProfileOut(
        candidate_code=candidate.candidate_code,
        name=candidate.name,
        email=candidate.email,
        location=candidate.location,
        years_experience=candidate.years_experience,
        education=candidate.education,
        skills=candidate.skills,
        projects=candidate.projects,
        is_complete=not missing,
        missing_fields=missing,
    )


def _application_out(application: Application) -> MyApplicationOut:
    messages = load_json_config("status_messages.json")
    return MyApplicationOut(
        application_id=application.id,
        job_id=application.job_id,
        job_title=application.job.title,
        applied_at=application.created_at,
        status=application.status,
        status_message=messages.get(application.status.value, ""),
    )


@router.get("/profile", response_model=ProfileOut)
def get_profile(user: User = Depends(require_candidate), db: Session = Depends(get_db)) -> ProfileOut:
    candidate = _own_profile(db, user)
    if candidate is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="You haven't created your profile yet.")
    return _profile_out(candidate)


@router.put("/profile", response_model=ProfileOut)
def save_profile(
    body: ProfileIn, user: User = Depends(require_candidate), db: Session = Depends(get_db)
) -> ProfileOut:
    """Create the profile on first save (linked to this login), update it afterwards."""
    candidate = _own_profile(db, user)
    if candidate is None:
        if email_in_use(db, user.email):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A profile with your email already exists. Please contact the recruiter.",
            )
        candidate = Candidate(candidate_code=next_candidate_code(db), email=user.email, user_id=user.id)
        db.add(candidate)
    else:
        # Interview questions were built from the old profile: drop them so the
        # recruiter generates fresh ones.
        clear_cached_questions(candidate.applications)
    apply_profile(candidate, body)
    db.commit()
    return _profile_out(candidate)


@router.get("/jobs", response_model=list[MyJobOut])
def open_jobs(user: User = Depends(require_candidate), db: Session = Depends(get_db)) -> list[MyJobOut]:
    candidate = _own_profile(db, user)
    applied = (
        set(db.scalars(select(Application.job_id).where(Application.candidate_id == candidate.id)))
        if candidate
        else set()
    )
    jobs = db.scalars(select(Job).where(Job.is_active.is_(True)).order_by(Job.id))
    return [
        MyJobOut(**JobOut.model_validate(job).model_dump(), already_applied=job.id in applied)
        for job in jobs
    ]


@router.post("/applications", response_model=MyApplicationOut, status_code=status.HTTP_201_CREATED)
def apply(
    body: ApplyRequest, user: User = Depends(require_candidate), db: Session = Depends(get_db)
) -> MyApplicationOut:
    candidate = _own_profile(db, user)
    if candidate is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Please create your profile before applying."
        )
    if missing := missing_profile_fields(candidate):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Please complete your profile before applying (missing: {', '.join(missing)}).",
        )
    job = db.get(Job, body.job_id)
    if job is None or not job.is_active:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This job isn't open any more.")
    already = db.scalar(
        select(Application.id).where(Application.candidate_id == candidate.id, Application.job_id == job.id)
    )
    if already:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="You've already applied for this job.")

    application = Application(candidate=candidate, job=job)
    db.add(application)
    db.commit()
    return _application_out(application)


@router.get("/applications", response_model=list[MyApplicationOut])
def my_applications(
    user: User = Depends(require_candidate), db: Session = Depends(get_db)
) -> list[MyApplicationOut]:
    candidate = _own_profile(db, user)
    if candidate is None:
        return []
    applications = db.scalars(
        select(Application)
        .where(Application.candidate_id == candidate.id)
        .options(joinedload(Application.job))
        .order_by(Application.created_at.desc(), Application.id.desc())
    )
    return [_application_out(a) for a in applications]
