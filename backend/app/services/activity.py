"""Timeline events and in-app notifications (written in the same transaction as the change)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ActivityEvent, Application, Notification, Role, User

# Pages the frontend can open from a notification (frontend/pages/<name>).
PAGE_REVIEW = "pages/recruiter_home.py"
PAGE_TRACKER = "pages/recruiter_tracker.py"
PAGE_MY_OFFER = "pages/candidate_offer.py"
PAGE_MY_ONBOARDING = "pages/candidate_onboarding.py"
PAGE_MY_APPLICATIONS = "pages/candidate_applications.py"


def log_event(
    db: Session, application: Application, event_type: str, message: str, actor: User | None = None
) -> None:
    db.add(ActivityEvent(
        application_id=application.id,
        actor_user_id=actor.id if actor else None,
        event_type=event_type,
        message=message,
    ))


def notify_user(db: Session, user_id: int | None, message: str, link_page: str = "") -> None:
    if user_id is not None:
        db.add(Notification(user_id=user_id, message=message, link_page=link_page))


def notify_candidate(db: Session, application: Application, message: str, link_page: str) -> None:
    """Recruiter-added candidates have no login, so they simply get no notification."""
    notify_user(db, application.candidate.user_id, message, link_page)


def notify_recruiters(db: Session, message: str, link_page: str = PAGE_TRACKER) -> None:
    for user_id in db.scalars(select(User.id).where(User.role == Role.RECRUITER)):
        notify_user(db, user_id, message, link_page)
