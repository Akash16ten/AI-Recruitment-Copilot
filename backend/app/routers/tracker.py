"""Onboarding tracker (recruiters), in-app notifications (everyone) and application history."""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, joinedload, selectinload

from app.auth import get_current_user, require_role
from app.database import get_db
from app.models import ActivityEvent, Application, Notification, Offer, OfferStatus, Role, TaskStatus, User
from app.routers.applications import _load_application
from app.schemas import EventOut, NotificationsOut, NotificationOut, TrackerMetrics, TrackerOut, TrackerRow
from app.services.onboarding import PRE, is_overdue, progress

router = APIRouter(tags=["tracker"])
require_recruiter = require_role(Role.RECRUITER)
LATEST_NOTIFICATIONS = 10


@router.get("/onboarding/tracker", response_model=TrackerOut, dependencies=[Depends(require_recruiter)])
def tracker(db: Session = Depends(get_db)) -> TrackerOut:
    """Every sent offer (drafts excluded) with its onboarding progress."""
    today = date.today()
    applications = db.scalars(
        select(Application)
        .join(Application.offer)
        .where(Offer.status != OfferStatus.DRAFT)
        .options(
            joinedload(Application.offer), joinedload(Application.candidate), joinedload(Application.job),
            selectinload(Application.onboarding_tasks),
        )
        .order_by(Offer.joining_date, Application.id)
    ).unique().all()

    rows = []
    for application in applications:
        offer, tasks = application.offer, application.onboarding_tasks
        rows.append(TrackerRow(
            application_id=application.id,
            job_id=application.job_id,
            candidate_name=application.candidate.name,
            candidate_code=application.candidate.candidate_code,
            job_title=application.job.title,
            offer_status=offer.display_status,
            joining_date=offer.joining_date,
            days_to_join=(offer.joining_date - today).days,
            pre_onboarding_percent=progress(t for t in tasks if t.stage == PRE).percent,
            overdue_tasks=sum(is_overdue(t, today) for t in tasks),
            pending_verifications=sum(t.status == TaskStatus.SUBMITTED for t in tasks),
            status=application.status.value,
        ))

    accepted = sum(r.offer_status == OfferStatus.ACCEPTED.value for r in rows)
    declined = sum(r.offer_status == OfferStatus.DECLINED.value for r in rows)
    answered = accepted + declined
    metrics = TrackerMetrics(
        offers_sent=len(rows),
        accepted=accepted,
        declined=declined,
        joining_this_month=sum(
            r.offer_status == OfferStatus.ACCEPTED.value and (r.joining_date.year, r.joining_date.month) == (today.year, today.month)
            for r in rows
        ),
        awaiting_verification=sum(r.pending_verifications for r in rows),
        overdue_tasks=sum(r.overdue_tasks for r in rows),
        acceptance_rate=round(100 * accepted / answered) if answered else None,
    )
    return TrackerOut(metrics=metrics, rows=rows)


# ---------- Notifications: each user only ever sees their own ----------
@router.get("/me/notifications", response_model=NotificationsOut)
def my_notifications(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> NotificationsOut:
    unread = db.scalar(select(func.count()).where(Notification.user_id == user.id, Notification.is_read.is_(False)))
    items = db.scalars(
        select(Notification).where(Notification.user_id == user.id)
        .order_by(Notification.created_at.desc(), Notification.id.desc()).limit(LATEST_NOTIFICATIONS)
    ).all()
    return NotificationsOut(unread=unread or 0, items=[NotificationOut.model_validate(n) for n in items])


@router.post("/notifications/{notification_id}/read", response_model=NotificationOut)
def mark_read(notification_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Notification:
    notification = db.get(Notification, notification_id)
    if notification is None or notification.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found.")
    notification.is_read = True
    db.commit()
    return notification


@router.post("/notifications/read-all", status_code=status.HTTP_204_NO_CONTENT)
def mark_all_read(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> None:
    db.execute(update(Notification).where(Notification.user_id == user.id).values(is_read=True))
    db.commit()


# ---------- History ----------
@router.get("/applications/{application_id}/events", response_model=list[EventOut], dependencies=[Depends(require_recruiter)])
def application_events(application_id: int, db: Session = Depends(get_db)) -> list[EventOut]:
    _load_application(db, application_id)  # 404 if it doesn't exist
    events = db.scalars(
        select(ActivityEvent).where(ActivityEvent.application_id == application_id)
        .options(joinedload(ActivityEvent.actor))
        .order_by(ActivityEvent.created_at.desc(), ActivityEvent.id.desc())
    ).all()
    return [
        EventOut(id=e.id, event_type=e.event_type, message=e.message,
                 actor_name=e.actor.full_name if e.actor else None, created_at=e.created_at)
        for e in events
    ]
