from collections.abc import Sequence
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.auth import get_current_user, require_role
from app.database import get_db
from app.models import Application, ApplicationStatus, Job, Role, User
from app.schemas import (
    JobActiveUpdate,
    JobAdminOut,
    JobFormOptions,
    JobIn,
    JobManageOut,
    JobOut,
    JobRanking,
    RankingRow,
    ScoreResult,
)
from app.services.jobs import (
    JobValidationError,
    apply_job_changes,
    clear_cached_questions,
    export_csv,
    export_filename,
    form_options,
    validate_job,
)
from app.services.scoring import ranking_sort_key, score_records

router = APIRouter(prefix="/jobs", tags=["jobs"])
_recruiter_only = [Depends(require_role(Role.RECRUITER))]


def _job_not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")


def _validated(body: JobIn) -> dict:
    try:
        return validate_job(body)
    except JobValidationError as err:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(err)) from None


def _ranked(db: Session, job_id: int) -> tuple[Job, list[tuple[int, Application, ScoreResult]]]:
    """All applicants of a job, scored live and ranked (one query, no N+1)."""
    job = db.scalars(
        select(Job)
        .where(Job.id == job_id)
        .options(
            joinedload(Job.applications).joinedload(Application.candidate),
            joinedload(Job.applications).joinedload(Application.updater),
        )
    ).unique().one_or_none()
    if job is None:
        raise _job_not_found()
    scored = [(app, score_records(job, app.candidate)) for app in job.applications]
    scored.sort(key=lambda pair: ranking_sort_key(
        pair[1], pair[0].candidate.years_experience, pair[0].candidate.candidate_code
    ))
    return job, [(rank, app, result) for rank, (app, result) in enumerate(scored, start=1)]


@router.get("", response_model=list[JobOut])
def list_jobs(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> Sequence[Job]:
    """Recruiters see every job; candidates see open (active) jobs only."""
    query = select(Job).order_by(Job.id)
    if user.role != Role.RECRUITER:
        query = query.where(Job.is_active.is_(True))
    return db.scalars(query).all()


@router.post("", response_model=JobAdminOut, status_code=status.HTTP_201_CREATED, dependencies=_recruiter_only)
def create_job(body: JobIn, db: Session = Depends(get_db)) -> Job:
    job = Job(**_validated(body), is_active=True)
    db.add(job)
    db.commit()
    return job


@router.get("/manage", response_model=list[JobManageOut], dependencies=_recruiter_only)
def manage_jobs(db: Session = Depends(get_db)) -> list[JobManageOut]:
    """Every job (open and closed) with its applicant count, for the Manage Jobs page."""
    rows = db.execute(
        select(Job, func.count(Application.id))
        .outerjoin(Application, Application.job_id == Job.id)
        .group_by(Job.id)
        .order_by(Job.id)
    ).all()
    return [
        JobManageOut(**JobAdminOut.model_validate(job).model_dump(), applicant_count=count)
        for job, count in rows
    ]


@router.get("/form-options", response_model=JobFormOptions, dependencies=_recruiter_only)
def job_form_options(db: Session = Depends(get_db)) -> JobFormOptions:
    return form_options(db.scalars(select(Job)))


@router.get("/{job_id}", response_model=JobOut)
def get_job(
    job_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> Job:
    job = db.get(Job, job_id)
    if job is None or (not job.is_active and user.role != Role.RECRUITER):
        raise _job_not_found()
    return job


@router.put("/{job_id}", response_model=JobAdminOut, dependencies=_recruiter_only)
def update_job(job_id: int, body: JobIn, db: Session = Depends(get_db)) -> Job:
    """Scores are computed live, so new skills/weights re-rank applicants immediately."""
    job = db.get(Job, job_id, options=[joinedload(Job.applications)])
    if job is None:
        raise _job_not_found()
    if apply_job_changes(job, _validated(body)):
        clear_cached_questions(job.applications)  # questions were built from the old job
    db.commit()
    return job


@router.patch("/{job_id}/active", response_model=JobAdminOut, dependencies=_recruiter_only)
def set_job_active(job_id: int, body: JobActiveUpdate, db: Session = Depends(get_db)) -> Job:
    """Close (hide from candidates, block new applications) or reopen a job."""
    job = db.get(Job, job_id)
    if job is None:
        raise _job_not_found()
    job.is_active = body.is_active
    db.commit()
    return job


@router.get("/{job_id}/admin", response_model=JobAdminOut, dependencies=_recruiter_only)
def get_job_admin(job_id: int, db: Session = Depends(get_db)) -> Job:
    """Recruiter view of a job, including its scoring weights."""
    job = db.get(Job, job_id)
    if job is None:
        raise _job_not_found()
    return job


@router.get("/{job_id}/ranking", response_model=JobRanking, dependencies=_recruiter_only)
def get_job_ranking(
    job_id: int,
    status_filter: list[ApplicationStatus] | None = Query(None, alias="status"),
    db: Session = Depends(get_db),
) -> JobRanking:
    """Applicants ranked by live score. Ranks are computed over all applicants, then filtered."""
    job, ranked = _ranked(db, job_id)
    rows = [
        RankingRow(
            rank=rank,
            application_id=app.id,
            candidate_id=app.candidate.id,
            candidate_code=app.candidate.candidate_code,
            name=app.candidate.name,
            location=app.candidate.location,
            years_experience=app.candidate.years_experience,
            education_degree=app.candidate.education.get("degree", ""),
            total_score=result.total_score,
            fit_label=result.fit_label,
            status=app.status,
            matched_required_count=len(result.matched_required),
            total_required=len(result.matched_required) + len(result.missing_required),
        )
        for rank, app, result in ranked
        if not status_filter or app.status in status_filter
    ]
    return JobRanking(job=JobAdminOut.model_validate(job), rows=rows)


@router.get("/{job_id}/export.csv", dependencies=_recruiter_only, response_class=Response)
def export_job_csv(
    job_id: int,
    status_filter: list[ApplicationStatus] = Query([ApplicationStatus.SHORTLISTED], alias="status"),
    db: Session = Depends(get_db),
) -> Response:
    """Ranked applicants with the chosen statuses (default: Shortlisted) as a CSV download.

    Ranks are over all applicants, the same numbers the recruiter sees on screen.
    """
    job, ranked = _ranked(db, job_id)
    rows = [row for row in ranked if row[1].status in status_filter]
    statuses = list(dict.fromkeys(s.value for s in status_filter))
    filename = export_filename(job.title, statuses, datetime.now(timezone.utc).date())
    return Response(
        content=export_csv(rows),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
