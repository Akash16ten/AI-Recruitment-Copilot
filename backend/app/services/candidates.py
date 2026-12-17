"""Candidate profile helpers shared by the recruiter and candidate-portal routers."""

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Candidate
from app.schemas import ProfileIn

_CODE_PATTERN = re.compile(r"CAND-(\d+)")


def next_candidate_code(db: Session) -> str:
    """Sequential code after the highest existing one, e.g. CAND-010 -> CAND-011."""
    numbers = [
        int(match.group(1))
        for code in db.scalars(select(Candidate.candidate_code))
        if (match := _CODE_PATTERN.fullmatch(code))
    ]
    return f"CAND-{max(numbers, default=0) + 1:03d}"


def email_in_use(db: Session, email: str, exclude_candidate_id: int | None = None) -> bool:
    query = select(Candidate.id).where(Candidate.email == email.lower())
    if exclude_candidate_id is not None:
        query = query.where(Candidate.id != exclude_candidate_id)
    return db.scalar(query) is not None


def apply_profile(candidate: Candidate, profile: ProfileIn) -> None:
    candidate.name = profile.name.strip()
    candidate.location = profile.location.strip()
    candidate.years_experience = profile.years_experience
    candidate.education = profile.education.model_dump()
    candidate.skills = profile.skills
    candidate.projects = [p.model_dump() for p in profile.projects]
    if profile.resume_text is not None:
        candidate.resume_text = profile.resume_text


def missing_profile_fields(candidate: Candidate) -> list[str]:
    """What still blocks applying: friendly field names (empty list = complete)."""
    missing = []
    if not candidate.name.strip():
        missing.append("name")
    if not candidate.skills:
        missing.append("skills")
    if not (candidate.education or {}).get("degree", "").strip():
        missing.append("degree")
    if candidate.years_experience is None:
        missing.append("years of experience")
    return missing
