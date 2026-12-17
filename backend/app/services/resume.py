"""PDF text extraction and keyword-based (non-AI) resume parsing."""

import io
import re

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.config import load_json_config
from app.labels import skill_label
from app.schemas import ResumeDraft
from app.services.scoring import is_safe_for_free_text, normalize_skill

MIN_TEXT_CHARS = 20
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_EXPERIENCE_YEARS = re.compile(
    r"(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:years?|yrs?)(?:\s+of)?\s+(?:\w+\s+)?experience", re.IGNORECASE
)
_ANY_YEARS = re.compile(r"(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:years?|yrs?)\b", re.IGNORECASE)


class ResumeReadError(ValueError):
    """The PDF can't be opened or has no extractable text."""


def extract_pdf_text(data: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ResumeReadError("This PDF is password-protected. Please upload an unlocked copy.")
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except (PdfReadError, ValueError, OSError) as exc:
        if isinstance(exc, ResumeReadError):
            raise
        raise ResumeReadError("We couldn't open this PDF. Please check the file and try again.") from exc
    if len(text.strip()) < MIN_TEXT_CHARS:
        raise ResumeReadError("We couldn't read text from this PDF. Please fill the form manually.")
    return text


def skill_vocabulary(job_skills: list[str]) -> list[str]:
    """Every term we know: job skills + alias spellings + implication sources."""
    terms = set(job_skills)
    terms |= set(load_json_config("skill_aliases.json"))
    terms |= set(load_json_config("skill_implications.json"))
    return sorted(terms)


def find_skills(text: str, vocabulary: list[str]) -> list[str]:
    """Known skills mentioned in the text (word boundaries), as display names, in text order."""
    lowered = " ".join(text.lower().split())
    first_seen: dict[str, int] = {}
    for term in vocabulary:
        if not is_safe_for_free_text(term) and normalize_skill(term) != term:
            continue  # risky short alias such as "js" or "rest"
        match = re.search(rf"(?<!\w){re.escape(term)}(?!\w)", lowered)
        if match:
            canonical = normalize_skill(term)
            first_seen[canonical] = min(first_seen.get(canonical, match.start()), match.start())
    return [skill_label(skill) for skill in sorted(first_seen, key=first_seen.get)]


def find_years_experience(text: str) -> float | None:
    match = _EXPERIENCE_YEARS.search(text) or _ANY_YEARS.search(text)
    if match is None:
        return None
    years = float(match.group(1))
    return years if years <= 50 else None


def keyword_draft(text: str, job_skills: list[str]) -> ResumeDraft:
    """Fallback parser: email, known skills and years only; the rest is left for the user."""
    email = _EMAIL.search(text)
    return ResumeDraft(
        email=email.group(0).lower() if email else "",
        years_experience=find_years_experience(text),
        skills=find_skills(text, skill_vocabulary(job_skills)),
    )
