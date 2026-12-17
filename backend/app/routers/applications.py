from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.auth import require_role
from app.database import get_db
from app.models import REVIEW_STATUSES, Application, OfferStatus, Role, User
from app.schemas import (
    ApplicationDetail,
    ApplicationOut,
    CandidateOut,
    InterviewQuestionsOut,
    JobAdminOut,
    StatusUpdate,
    StoredQuestions,
)
from app.config import load_json_config
from app.services import activity
from app.services.ai import generate_interview_questions
from app.services.scoring import score_records

router = APIRouter(prefix="/applications", tags=["applications"])
require_recruiter = require_role(Role.RECRUITER)


def _load_application(db: Session, application_id: int) -> Application:
    application = db.scalar(
        select(Application)
        .where(Application.id == application_id)
        .options(
            joinedload(Application.candidate),
            joinedload(Application.job),
            joinedload(Application.updater),
        )
    )
    if application is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Application not found.")
    return application


@router.get("/{application_id}", response_model=ApplicationDetail, dependencies=[Depends(require_recruiter)])
def get_application(application_id: int, db: Session = Depends(get_db)) -> ApplicationDetail:
    application = _load_application(db, application_id)
    return ApplicationDetail(
        **ApplicationOut.model_validate(application).model_dump(),
        created_at=application.created_at,
        candidate=CandidateOut.model_validate(application.candidate),
        job=JobAdminOut.model_validate(application.job),
        score=score_records(application.job, application.candidate),
        interview_questions=application.interview_questions,
    )


@router.patch("/{application_id}/status", response_model=ApplicationOut)
def update_status(
    application_id: int,
    body: StatusUpdate,
    user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
) -> Application:
    """Review decisions only (New/Shortlisted/Hold/Rejected). Offer statuses come from the offer flow."""
    if body.status not in REVIEW_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="This status is set automatically by the offer process.",
        )
    application = _load_application(db, application_id)
    offer = application.offer
    if offer and offer.status in (OfferStatus.SENT, OfferStatus.ACCEPTED):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This candidate has an active offer. Withdraw the offer first to change their status.",
        )
    previous = application.status
    application.status = body.status
    application.updater = user
    application.updated_at = datetime.now(timezone.utc)
    if previous != body.status:
        activity.log_event(
            db, application, "status_changed", f"Status changed from {previous.value} to {body.status.value}.", user
        )
        message = load_json_config("status_messages.json").get(body.status.value, "")
        activity.notify_candidate(
            db, application, f"Update on your application for {application.job.title}: {message}",
            activity.PAGE_MY_APPLICATIONS,
        )
    db.commit()
    return application


@router.post(
    "/{application_id}/questions",
    response_model=InterviewQuestionsOut,
    dependencies=[Depends(require_recruiter)],
)
def interview_questions(
    application_id: int, regenerate: bool = False, db: Session = Depends(get_db)
) -> InterviewQuestionsOut:
    """3 suggested questions (AI with template fallback), cached on the application."""
    application = _load_application(db, application_id)
    if application.interview_questions and not regenerate:
        cached = StoredQuestions.model_validate(application.interview_questions)
        return InterviewQuestionsOut(**cached.model_dump(), application_id=application.id, cached=True)

    score = score_records(application.job, application.candidate)
    result = generate_interview_questions(application.job, application.candidate, score)
    application.interview_questions = result.model_dump(mode="json")
    db.commit()
    return InterviewQuestionsOut(**result.model_dump(), application_id=application.id, cached=False)
