"""SQLAlchemy ORM models."""

import enum
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.config import load_json_config
from app.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """Stores UTC; always returns timezone-aware UTC datetimes (SQLite drops tzinfo)."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is not None and value.tzinfo is not None:
            value = value.astimezone(timezone.utc).replace(tzinfo=None)
        return value

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        return value.replace(tzinfo=timezone.utc) if value is not None else None


def _default_weights() -> dict[str, int]:
    return dict(load_json_config("default_weights.json"))


class Role(enum.StrEnum):
    RECRUITER = "recruiter"
    CANDIDATE = "candidate"


class ApplicationStatus(enum.StrEnum):
    NEW = "New"
    SHORTLISTED = "Shortlisted"
    HOLD = "Hold"
    REJECTED = "Rejected"
    # Set by the offer process (not by the review dropdown):
    OFFERED = "Offered"
    OFFER_DECLINED = "Offer Declined"
    HIRED = "Hired"


# Statuses a recruiter sets by hand while reviewing; the rest come from the offer flow.
REVIEW_STATUSES = (
    ApplicationStatus.NEW,
    ApplicationStatus.SHORTLISTED,
    ApplicationStatus.HOLD,
    ApplicationStatus.REJECTED,
)


class OfferStatus(enum.StrEnum):
    DRAFT = "Draft"
    SENT = "Sent"
    ACCEPTED = "Accepted"
    DECLINED = "Declined"
    WITHDRAWN = "Withdrawn"
    # "Expired" is never stored: it is computed for Sent offers past their expiry date.


class TaskStatus(enum.StrEnum):
    PENDING = "pending"
    SUBMITTED = "submitted"
    VERIFIED = "verified"
    NEEDS_CHANGES = "needs_changes"
    DONE = "done"


COMPLETE_TASK_STATUSES = (TaskStatus.VERIFIED, TaskStatus.DONE)


def _enum_type(enum_cls: type[enum.Enum]) -> Enum:
    """Store enum *values* (e.g. "New"), not member names, as a portable VARCHAR + CHECK."""
    return Enum(
        enum_cls,
        values_callable=lambda members: [m.value for m in members],
        native_enum=False,
        length=20,
        validate_strings=True,
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(_enum_type(Role))
    full_name: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow)

    candidate_profile: Mapped["Candidate | None"] = relationship(back_populates="user")


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    department: Mapped[str] = mapped_column(String(100))
    location: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text)
    required_skills: Mapped[list[str]] = mapped_column(JSON, default=list)
    preferred_skills: Mapped[list[str]] = mapped_column(JSON, default=list)
    min_experience_years: Mapped[float] = mapped_column(Float, default=0.0)
    education_level: Mapped[str] = mapped_column(String(20))
    weights: Mapped[dict[str, int]] = mapped_column(JSON, default=_default_weights)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow)

    applications: Mapped[list["Application"]] = relationship(back_populates="job")


class Candidate(Base):
    __tablename__ = "candidates"

    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_code: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(255), unique=True)
    location: Mapped[str] = mapped_column(String(120))
    years_experience: Mapped[float] = mapped_column(Float, default=0.0)
    education: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    skills: Mapped[list[str]] = mapped_column(JSON, default=list)
    projects: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    resume_text: Mapped[str | None] = mapped_column(Text)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), unique=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow)

    user: Mapped[User | None] = relationship(back_populates="candidate_profile")
    applications: Mapped[list["Application"]] = relationship(back_populates="candidate")


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (UniqueConstraint("candidate_id", "job_id", name="uq_application_candidate_job"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = mapped_column(
        ForeignKey("candidates.id", ondelete="CASCADE"), index=True
    )
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    status: Mapped[ApplicationStatus] = mapped_column(
        _enum_type(ApplicationStatus), default=ApplicationStatus.NEW
    )
    interview_questions: Mapped[dict[str, Any] | None] = mapped_column(JSON)  # cached StoredQuestions
    updated_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=_utcnow, onupdate=_utcnow
    )

    candidate: Mapped[Candidate] = relationship(back_populates="applications")
    job: Mapped[Job] = relationship(back_populates="applications")
    updater: Mapped[User | None] = relationship()
    offer: Mapped["Offer | None"] = relationship(back_populates="application")
    onboarding_tasks: Mapped[list["OnboardingTask"]] = relationship(
        back_populates="application", order_by="OnboardingTask.sort_order"
    )
    onboarding_plan: Mapped["OnboardingPlan | None"] = relationship(back_populates="application")

    @property
    def updated_by_name(self) -> str | None:
        return self.updater.full_name if self.updater else None

    @property
    def job_title(self) -> str:
        return self.job.title


class Offer(Base):
    __tablename__ = "offers"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), unique=True, index=True
    )
    designation: Mapped[str] = mapped_column(String(200))
    department: Mapped[str] = mapped_column(String(100))
    work_location: Mapped[str] = mapped_column(String(120))
    annual_ctc: Mapped[float] = mapped_column(Float)  # INR
    joining_date: Mapped[date] = mapped_column(Date)
    offer_expiry_date: Mapped[date] = mapped_column(Date)
    probation_months: Mapped[int] = mapped_column(Integer, default=6)
    reporting_manager: Mapped[str] = mapped_column(String(120), default="")
    additional_terms: Mapped[str] = mapped_column(Text, default="")
    letter_text: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[OfferStatus] = mapped_column(_enum_type(OfferStatus), default=OfferStatus.DRAFT)
    decline_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    responded_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow, onupdate=_utcnow)

    application: Mapped["Application"] = relationship(back_populates="offer")

    @property
    def is_expired(self) -> bool:
        return self.status == OfferStatus.SENT and date.today() > self.offer_expiry_date

    @property
    def display_status(self) -> str:
        return "Expired" if self.is_expired else self.status.value


class OnboardingTask(Base):
    __tablename__ = "onboarding_tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(20))  # Documents|Forms|Policies|IT Setup|Learning|Day 1
    owner: Mapped[str] = mapped_column(String(10))  # candidate|hr
    stage: Mapped[str] = mapped_column(String(20))  # pre_onboarding|onboarding
    # How the candidate completes it: auto|checkbox|upload|form|acknowledge (hr tasks: checkbox)
    action: Mapped[str] = mapped_column(String(20), default="checkbox")
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)  # form fields / policy text
    due_date: Mapped[date | None] = mapped_column(Date)
    requires_upload: Mapped[bool] = mapped_column(Boolean, default=False)
    requires_verification: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[TaskStatus] = mapped_column(_enum_type(TaskStatus), default=TaskStatus.PENDING)
    candidate_note: Mapped[str | None] = mapped_column(Text)  # free text, or form answers as JSON
    hr_comment: Mapped[str | None] = mapped_column(Text)
    file_path: Mapped[str | None] = mapped_column(String(300))  # relative to UPLOAD_DIR
    file_name: Mapped[str | None] = mapped_column(String(200))
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    verified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    source: Mapped[str] = mapped_column(String(10), default="template")  # template|ai|custom
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    application: Mapped["Application"] = relationship(back_populates="onboarding_tasks")


class OnboardingPlan(Base):
    __tablename__ = "onboarding_plans"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), unique=True, index=True
    )
    buddy_name: Mapped[str] = mapped_column(String(120), default="")
    day1_schedule: Mapped[list[dict[str, str]]] = mapped_column(JSON, default=list)
    plan_30_60_90: Mapped[dict[str, list[str]]] = mapped_column(JSON, default=dict)
    source: Mapped[str] = mapped_column(String(10), default="template")  # template|ai
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow, onupdate=_utcnow)

    application: Mapped["Application"] = relationship(back_populates="onboarding_plan")


class ActivityEvent(Base):
    __tablename__ = "activity_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    event_type: Mapped[str] = mapped_column(String(40))
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow)

    actor: Mapped[User | None] = relationship()


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    message: Mapped[str] = mapped_column(Text)
    link_page: Mapped[str] = mapped_column(String(100), default="")
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utcnow)
