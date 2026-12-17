from collections.abc import Sequence

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.auth import require_role
from app.database import get_db
from app.models import Application, Candidate, Job, Role
from app.schemas import CandidateCreate, CandidateCreated, CandidateDetail, CandidateOut
from app.services.candidates import apply_profile, email_in_use, next_candidate_code

router = APIRouter(
    prefix="/candidates",
    tags=["candidates"],
    dependencies=[Depends(require_role(Role.RECRUITER))],
)


@router.get("", response_model=list[CandidateOut])
def list_candidates(db: Session = Depends(get_db)) -> Sequence[Candidate]:
    return db.scalars(select(Candidate).order_by(Candidate.candidate_code)).all()


@router.get("/{candidate_id}", response_model=CandidateDetail)
def get_candidate(candidate_id: int, db: Session = Depends(get_db)) -> Candidate:
    candidate = db.get(
        Candidate,
        candidate_id,
        options=[selectinload(Candidate.applications).selectinload(Application.job)],
    )
    if candidate is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Candidate not found.")
    return candidate


@router.post("", response_model=CandidateCreated, status_code=status.HTTP_201_CREATED)
def create_candidate(body: CandidateCreate, db: Session = Depends(get_db)) -> CandidateCreated:
    """Recruiter adds a candidate (fictional/demo data), optionally applying them to a job."""
    if body.job_id is not None and db.get(Job, body.job_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    if email_in_use(db, body.email):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="A candidate with this email already exists."
        )

    candidate = Candidate(candidate_code=next_candidate_code(db), email=body.email)
    apply_profile(candidate, body)
    db.add(candidate)
    application = None
    if body.job_id is not None:
        application = Application(candidate=candidate, job_id=body.job_id)
        db.add(application)
    db.commit()
    return CandidateCreated(
        candidate=CandidateOut.model_validate(candidate),
        application_id=application.id if application else None,
    )
