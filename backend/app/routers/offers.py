"""Offer letters: recruiter drafts/sends/withdraws; the candidate accepts or declines their own.

No AI anywhere in this flow. Candidates only ever see their own sent offers.
"""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.auth import get_current_user, require_role
from app.database import get_db
from app.models import Application, ApplicationStatus, Candidate, Offer, OfferStatus, Role, User
from app.routers.applications import _load_application
from app.schemas import DeclineRequest, MyOfferOut, OfferDefaults, OfferIn, OfferOut, OfferPanel
from app.services import activity
from app.services.offers import (
    OfferValidationError,
    default_offer_values,
    format_date,
    render_letter,
    render_pdf,
    settings,
    validate_offer,
)

router = APIRouter(tags=["offers"])
require_recruiter = require_role(Role.RECRUITER)
require_candidate = require_role(Role.CANDIDATE)

EDITABLE = (OfferStatus.DRAFT, OfferStatus.WITHDRAWN, OfferStatus.DECLINED)


def _conflict(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)


def _edit_block_reason(application: Application) -> str | None:
    """None if the recruiter may create/edit an offer now, else a plain-language reason."""
    offer = application.offer
    if offer and offer.status not in EDITABLE:
        return f"This offer is {offer.display_status.lower()}, so it can't be changed."
    if application.status == ApplicationStatus.SHORTLISTED:
        return None
    if offer and offer.status in (OfferStatus.DRAFT, OfferStatus.WITHDRAWN):
        return None
    return "Shortlist the candidate before making an offer."


def _offer_or_404(application: Application) -> Offer:
    if application.offer is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="There is no offer for this application yet.")
    return application.offer


# ---------- Recruiter ----------
@router.get("/applications/{application_id}/offer", response_model=OfferPanel, dependencies=[Depends(require_recruiter)])
def offer_panel(application_id: int, db: Session = Depends(get_db)) -> OfferPanel:
    application = _load_application(db, application_id)
    reason = _edit_block_reason(application)
    return OfferPanel(
        offer=OfferOut.model_validate(application.offer) if application.offer else None,
        defaults=OfferDefaults(**default_offer_values(application)),
        can_edit=reason is None,
        reason=reason or "",
        candidate_has_login=application.candidate.user_id is not None,
    )


@router.post("/applications/{application_id}/offer", response_model=OfferOut)
def save_offer(
    application_id: int,
    body: OfferIn,
    user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
) -> Offer:
    """Create or update the Draft. Without letter_text the letter is (re)rendered from the template."""
    application = _load_application(db, application_id)
    if reason := _edit_block_reason(application):
        raise _conflict(reason)

    defaults = default_offer_values(application)
    values = body.model_dump(exclude={"letter_text"})
    for key in ("joining_date", "offer_expiry_date", "probation_months"):
        if values[key] is None:
            values[key] = defaults[key]
    values["designation"] = values["designation"].strip()
    try:
        validate_offer(values)
    except OfferValidationError as err:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(err)) from None

    letter = body.letter_text.strip() if body.letter_text and body.letter_text.strip() else None
    offer = application.offer
    created = offer is None
    if created:
        offer = Offer(application=application, created_by=user.id)
        db.add(offer)
    for key, value in values.items():
        setattr(offer, key, value)
    offer.letter_text = letter or render_letter(values, application.candidate.name)
    offer.status = OfferStatus.DRAFT
    offer.decline_reason = None
    offer.sent_at = offer.responded_at = None
    if created:
        activity.log_event(db, application, "offer_created", f"Offer drafted ({offer.designation}).", user)
    db.commit()
    return offer


@router.post("/applications/{application_id}/offer/send", response_model=OfferOut)
def send_offer(application_id: int, user: User = Depends(require_recruiter), db: Session = Depends(get_db)) -> Offer:
    application = _load_application(db, application_id)
    offer = _offer_or_404(application)
    if offer.status != OfferStatus.DRAFT:
        raise _conflict("Only a draft offer can be sent.")
    try:
        validate_offer({c: getattr(offer, c) for c in (
            "designation", "annual_ctc", "joining_date", "offer_expiry_date", "probation_months")})
    except OfferValidationError as err:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"Please update the offer first: {err}") from None
    offer.status = OfferStatus.SENT
    offer.sent_at = datetime.now(timezone.utc)
    application.status = ApplicationStatus.OFFERED
    application.updater = user
    application.updated_at = offer.sent_at
    job = application.job.title
    activity.log_event(db, application, "offer_sent", f"Offer sent for {job}; respond by {format_date(offer.offer_expiry_date)}.", user)
    activity.notify_candidate(
        db, application, f"You have an offer for {job} 🎉 Please respond by {format_date(offer.offer_expiry_date)}.",
        activity.PAGE_MY_OFFER,
    )
    db.commit()
    return offer


@router.post("/applications/{application_id}/offer/withdraw", response_model=OfferOut)
def withdraw_offer(application_id: int, user: User = Depends(require_recruiter), db: Session = Depends(get_db)) -> Offer:
    application = _load_application(db, application_id)
    offer = _offer_or_404(application)
    if offer.status not in (OfferStatus.DRAFT, OfferStatus.SENT):
        raise _conflict(f"An offer that is {offer.display_status.lower()} can't be withdrawn.")
    was_sent = offer.status == OfferStatus.SENT
    offer.status = OfferStatus.WITHDRAWN
    application.status = ApplicationStatus.SHORTLISTED
    application.updater = user
    application.updated_at = datetime.now(timezone.utc)
    activity.log_event(db, application, "offer_withdrawn", "Offer withdrawn; candidate back to Shortlisted.", user)
    if was_sent:
        activity.notify_candidate(
            db, application, f"The offer for {application.job.title} has been withdrawn.", activity.PAGE_MY_APPLICATIONS
        )
    db.commit()
    return offer


@router.get("/applications/{application_id}/offer/pdf")
def offer_pdf(application_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Response:
    """Recruiters: any offer. Candidates: only their own, and only once it has been sent."""
    application = _load_application(db, application_id)
    offer = _offer_or_404(application)
    if user.role != Role.RECRUITER:
        if application.candidate.user_id != user.id or offer.status == OfferStatus.DRAFT:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Offer not found.")
    filename = f"offer_{application.candidate.candidate_code}_{offer.joining_date.isoformat()}.pdf"
    return Response(
        content=render_pdf(offer.letter_text),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------- Candidate ----------
def _my_offer_out(offer: Offer) -> MyOfferOut:
    return MyOfferOut(
        **OfferOut.model_validate(offer).model_dump(exclude={"annual_ctc_text"}),
        job_title=offer.application.job.title,
        company_name=settings()["company_name"],
    )


def _my_offer(db: Session, user: User, offer_id: int) -> Offer:
    offer = db.scalar(
        select(Offer)
        .join(Offer.application)
        .join(Application.candidate)
        .where(Offer.id == offer_id, Candidate.user_id == user.id, Offer.status != OfferStatus.DRAFT)
        .options(joinedload(Offer.application).joinedload(Application.job), joinedload(Offer.application).joinedload(Application.candidate))
    )
    if offer is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Offer not found.")
    return offer


def _respondable(offer: Offer) -> None:
    if offer.is_expired:
        raise _conflict("This offer has expired. Please contact the recruiter.")
    if offer.status != OfferStatus.SENT:
        raise _conflict(f"This offer is already {offer.display_status.lower()}.")


@router.get("/me/offers", response_model=list[MyOfferOut])
def my_offers(user: User = Depends(require_candidate), db: Session = Depends(get_db)) -> list[MyOfferOut]:
    offers = db.scalars(
        select(Offer)
        .join(Offer.application)
        .join(Application.candidate)
        .where(Candidate.user_id == user.id, Offer.status != OfferStatus.DRAFT)
        .options(joinedload(Offer.application).joinedload(Application.job))
        .order_by(Offer.sent_at.desc(), Offer.id.desc())
    )
    return [_my_offer_out(o) for o in offers]


@router.post("/me/offers/{offer_id}/accept", response_model=MyOfferOut)
def accept_offer(offer_id: int, user: User = Depends(require_candidate), db: Session = Depends(get_db)) -> MyOfferOut:
    """Accepting keeps the application "Offered" until HR marks the candidate as joined."""
    offer = _my_offer(db, user, offer_id)
    _respondable(offer)
    application = offer.application
    offer.status = OfferStatus.ACCEPTED
    offer.responded_at = datetime.now(timezone.utc)
    activity.log_event(db, application, "offer_accepted", "Candidate accepted the offer.", user)
    activity.notify_recruiters(
        db, f"{application.candidate.name} accepted the offer for {application.job.title} 🎉", activity.PAGE_TRACKER
    )
    from app.services.onboarding import start_onboarding  # checklist + plan (idempotent)

    start_onboarding(db, application)
    db.commit()
    return _my_offer_out(offer)


@router.post("/me/offers/{offer_id}/decline", response_model=MyOfferOut)
def decline_offer(
    offer_id: int, body: DeclineRequest, user: User = Depends(require_candidate), db: Session = Depends(get_db)
) -> MyOfferOut:
    offer = _my_offer(db, user, offer_id)
    _respondable(offer)
    application = offer.application
    offer.status = OfferStatus.DECLINED
    offer.decline_reason = body.reason.strip() or None
    offer.responded_at = datetime.now(timezone.utc)
    application.status = ApplicationStatus.OFFER_DECLINED
    application.updated_at = offer.responded_at
    reason = f" Reason: {offer.decline_reason}" if offer.decline_reason else ""
    activity.log_event(db, application, "offer_declined", f"Candidate declined the offer.{reason}", user)
    activity.notify_recruiters(
        db, f"{application.candidate.name} declined the offer for {application.job.title}.", activity.PAGE_TRACKER
    )
    db.commit()
    return _my_offer_out(offer)

