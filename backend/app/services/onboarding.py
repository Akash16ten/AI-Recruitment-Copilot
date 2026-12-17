"""Pre-onboarding checklist and onboarding plan (filled in by later phases)."""

from sqlalchemy.orm import Session

from app.models import Application


def start_onboarding(db: Session, application: Application) -> None:
    """Called when a candidate accepts an offer. Idempotent."""


def seed_progress(db: Session, application: Application, spec: dict) -> None:
    """Demo only: mark some checklist tasks as done/submitted (filled in with the checklist)."""
