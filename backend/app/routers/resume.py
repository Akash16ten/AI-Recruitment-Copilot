from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.config import get_settings
from app.database import get_db
from app.models import Job
from app.schemas import ResumeParseOut
from app.services.ai import parse_resume_with_ai
from app.services.resume import ResumeReadError, extract_pdf_text, keyword_draft

router = APIRouter(prefix="/resume", tags=["resume"], dependencies=[Depends(get_current_user)])


@router.post("/parse", response_model=ResumeParseOut)
def parse_resume(file: UploadFile, db: Session = Depends(get_db)) -> ResumeParseOut:
    """Turn a PDF resume into a draft profile. Nothing is saved: the user reviews it first."""
    max_mb = get_settings().resume_max_mb
    data = file.file.read(int(max_mb * 1024 * 1024) + 1)
    if len(data) > max_mb * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"This file is too large. Please upload a PDF under {max_mb:g} MB.",
        )
    if not data.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="Please upload a PDF file."
        )
    try:
        text = extract_pdf_text(data)
    except ResumeReadError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from None

    job_skills = [s for job in db.scalars(select(Job)) for s in job.required_skills + job.preferred_skills]
    draft, source = parse_resume_with_ai(text, fallback=lambda: keyword_draft(text, job_skills))
    return ResumeParseOut(draft=draft, raw_text=text, source=source)
