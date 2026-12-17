"""Pydantic request/response schemas."""

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

from app.labels import education_level_label, skill_label
from app.models import ApplicationStatus, Role


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- Auth ----------
class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class UserOut(ORMModel):
    id: int
    email: str
    role: Role
    full_name: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class DemoCredential(BaseModel):
    role: Role
    email: str
    password: str


# ---------- Jobs ----------
class JobOut(ORMModel):
    id: int
    title: str
    department: str
    location: str
    description: str
    required_skills: list[str]
    preferred_skills: list[str]
    min_experience_years: float
    education_level: str
    is_active: bool
    created_at: datetime


# ---------- Candidates ----------
class Education(BaseModel):
    degree: str
    field: str | None = None
    institution: str | None = None
    year: int | None = None


class Project(BaseModel):
    title: str
    description: str
    tech: list[str] = []


class CandidateOut(ORMModel):
    id: int
    candidate_code: str
    name: str
    email: str
    location: str
    years_experience: float
    education: Education
    skills: list[str]
    projects: list[Project]
    created_at: datetime


class ApplicationBrief(ORMModel):
    id: int
    job_id: int
    job_title: str
    status: ApplicationStatus
    updated_at: datetime


class CandidateDetail(CandidateOut):
    resume_text: str | None
    applications: list[ApplicationBrief]


# ---------- Recruiter job view ----------
class JobAdminOut(JobOut):
    weights: dict[str, int]

    @computed_field
    @property
    def education_label(self) -> str:
        return education_level_label(self.education_level)

    @computed_field
    @property
    def skill_labels(self) -> dict[str, str]:
        return {s: skill_label(s) for s in [*self.required_skills, *self.preferred_skills]}


# ---------- Scoring (inputs) ----------
# FAIRNESS: these inputs intentionally have no name, email, location or gender fields.
# Extra attributes on the source object are ignored, so they can never affect a score.
class JobCriteria(ORMModel):
    required_skills: list[str]
    preferred_skills: list[str] = []
    min_experience_years: float = 0.0
    education_level: str
    weights: dict[str, int] | None = None


class CandidateFacts(ORMModel):
    skills: list[str] = []
    projects: list[Project] = []
    years_experience: float = 0.0
    education: Education


# ---------- Scoring (result) ----------
EvidenceType = Literal["skills", "project", "inferred"]


class SkillMatch(BaseModel):
    skill: str  # canonical, e.g. "rest api"
    label: str  # display, e.g. "REST API"
    evidence_type: EvidenceType
    source: str | None = None  # project title (project) or source skill (inferred)
    credit: float = 1.0  # from evidence_credit.json, e.g. inferred = 0.5


class MissingSkill(BaseModel):
    skill: str
    label: str


class BreakdownItem(BaseModel):
    key: str
    criterion: str
    weight: int
    raw: float  # 0..1
    points: float
    explanation: str


class ScoreResult(BaseModel):
    total_score: float
    fit_label: str
    breakdown: list[BreakdownItem]
    matched_required: list[SkillMatch]
    missing_required: list[MissingSkill]
    matched_preferred: list[SkillMatch]
    missing_preferred: list[MissingSkill]
    rationale: str


# ---------- Ranking & applications ----------
class RankingRow(BaseModel):
    rank: int
    application_id: int
    candidate_id: int
    candidate_code: str
    name: str
    location: str
    years_experience: float
    education_degree: str
    total_score: float
    fit_label: str
    status: ApplicationStatus
    matched_required_count: int
    total_required: int


class JobRanking(BaseModel):
    job: JobAdminOut
    rows: list[RankingRow]


class StatusUpdate(BaseModel):
    status: ApplicationStatus


class ApplicationOut(ORMModel):
    id: int
    candidate_id: int
    job_id: int
    status: ApplicationStatus
    updated_at: datetime
    updated_by_name: str | None


# ---------- Interview questions (AI or template) ----------
class InterviewQuestion(BaseModel):
    question: str = Field(min_length=10)
    focus_skill: str = Field(min_length=1)
    why_asked: str = Field(min_length=3)


class InterviewQuestionSet(BaseModel):
    """Shape requested from the AI model (validated: exactly 3 questions)."""

    questions: list[InterviewQuestion]


class StoredQuestions(BaseModel):
    questions: list[InterviewQuestion]
    source: Literal["ai", "template"]
    generated_at: datetime


class InterviewQuestionsOut(StoredQuestions):
    application_id: int
    cached: bool


class ApplicationDetail(ApplicationOut):
    created_at: datetime
    candidate: CandidateOut
    job: JobAdminOut
    score: ScoreResult
    interview_questions: StoredQuestions | None = None


# ---------- Resume parsing ----------
class EducationDraft(BaseModel):
    degree: str = ""
    field: str = ""
    institution: str = ""
    year: int | None = None


class ResumeDraft(BaseModel):
    """Everything is optional: the user reviews and completes the draft before saving."""

    name: str = ""
    email: str = ""
    location: str = ""
    years_experience: float | None = None
    education: EducationDraft = EducationDraft()
    skills: list[str] = []
    projects: list[Project] = []


class ResumeParseOut(BaseModel):
    draft: ResumeDraft
    raw_text: str
    source: Literal["ai", "template"]


# ---------- Candidate profiles (candidate self-service + recruiter add) ----------
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


def _clean_list(values: list[str]) -> list[str]:
    return list(dict.fromkeys(v.strip() for v in values if v and v.strip()))


class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    location: str = Field("", max_length=120)
    years_experience: float = Field(ge=0, le=60)
    education: Education
    skills: list[str] = Field(default_factory=list, max_length=100)
    projects: list[Project] = Field(default_factory=list, max_length=20)
    resume_text: str | None = Field(None, max_length=100_000)

    @field_validator("skills")
    @classmethod
    def _tidy_skills(cls, skills: list[str]) -> list[str]:
        return _clean_list(skills)


class ProfileOut(ORMModel):
    candidate_code: str
    name: str
    email: str
    location: str
    years_experience: float
    education: Education
    skills: list[str]
    projects: list[Project]
    is_complete: bool
    missing_fields: list[str]


class CandidateCreate(ProfileIn):
    """Recruiter-added candidate (demo data only). Stricter than a self-service draft."""

    email: str = Field(pattern=EMAIL_PATTERN, max_length=255)
    job_id: int | None = None

    @field_validator("email")
    @classmethod
    def _lower_email(cls, email: str) -> str:
        return email.strip().lower()

    @field_validator("skills")
    @classmethod
    def _needs_skills(cls, skills: list[str]) -> list[str]:
        if not skills:
            raise ValueError("Add at least one skill.")
        return skills

    @field_validator("education")
    @classmethod
    def _needs_degree(cls, education: Education) -> Education:
        if not education.degree.strip():
            raise ValueError("Add the candidate's degree.")
        return education


class CandidateCreated(BaseModel):
    candidate: CandidateOut
    application_id: int | None


class RegisterRequest(BaseModel):
    email: str = Field(pattern=EMAIL_PATTERN, max_length=255)
    password: str = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=2, max_length=120)


# ---------- Candidate portal (never exposes scores, ranks or other applicants) ----------
class MyJobOut(JobOut):
    already_applied: bool

    @computed_field
    @property
    def skill_labels(self) -> dict[str, str]:
        return {s: skill_label(s) for s in [*self.required_skills, *self.preferred_skills]}


class ApplyRequest(BaseModel):
    job_id: int


class MyApplicationOut(BaseModel):
    application_id: int
    job_id: int
    job_title: str
    applied_at: datetime
    status: ApplicationStatus
    status_message: str


# ---------- Job management (recruiter) ----------
# Types only here; the business rules (skills, education level, weights) are checked in
# app/services/jobs.py so the recruiter gets one plain-language message instead of a
# technical validation list.
class JobIn(BaseModel):
    title: str = Field(max_length=200)
    department: str = Field("", max_length=100)
    location: str = Field("", max_length=120)
    description: str = Field("", max_length=20_000)
    required_skills: list[str] = Field(default_factory=list, max_length=50)
    preferred_skills: list[str] = Field(default_factory=list, max_length=50)
    min_experience_years: float = 0.0
    education_level: str = Field(max_length=20)
    weights: dict[str, int] | None = None  # None = default weights


class JobActiveUpdate(BaseModel):
    is_active: bool


class JobManageOut(JobAdminOut):
    applicant_count: int


class LabelledOption(BaseModel):
    value: str
    label: str


class JobFormOptions(BaseModel):
    """Choices for the job form, so the frontend never hard-codes config."""

    skills: list[LabelledOption]
    education_levels: list[LabelledOption]
    default_weights: dict[str, int]
    criteria: dict[str, str]


# ---------- Offers ----------
class OfferIn(BaseModel):
    """Recruiter's offer form. Omitted dates/probation use the defaults; omitted letter_text
    means "render the letter from the template"."""

    designation: str = Field(max_length=200)
    department: str = Field("", max_length=100)
    work_location: str = Field("", max_length=120)
    annual_ctc: float
    joining_date: date | None = None
    offer_expiry_date: date | None = None
    probation_months: int | None = None
    reporting_manager: str = Field("", max_length=120)
    additional_terms: str = Field("", max_length=5000)
    letter_text: str | None = Field(None, max_length=50_000)


class OfferOut(ORMModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: int
    application_id: int
    designation: str
    department: str
    work_location: str
    annual_ctc: float
    joining_date: date
    offer_expiry_date: date
    probation_months: int
    reporting_manager: str
    additional_terms: str
    letter_text: str
    status: str = Field(validation_alias="display_status")  # Draft|Sent|Accepted|Declined|Withdrawn|Expired
    decline_reason: str | None
    sent_at: datetime | None
    responded_at: datetime | None
    created_at: datetime
    updated_at: datetime

    @computed_field
    @property
    def annual_ctc_text(self) -> str:
        from app.services.offers import format_inr

        return format_inr(self.annual_ctc)


class OfferDefaults(BaseModel):
    designation: str
    department: str
    work_location: str
    joining_date: date
    offer_expiry_date: date
    probation_months: int
    reporting_manager: str
    additional_terms: str


class OfferPanel(BaseModel):
    """Everything the recruiter's Offer section needs."""

    offer: OfferOut | None
    defaults: OfferDefaults
    can_edit: bool
    reason: str  # why it can't be edited, or a hint
    candidate_has_login: bool


class MyOfferOut(OfferOut):
    job_title: str
    company_name: str


class DeclineRequest(BaseModel):
    reason: str = Field("", max_length=1000)


# ---------- Onboarding ----------
TaskCategory = Literal["Documents", "Forms", "Policies", "IT Setup", "Learning", "Day 1"]
TaskOwner = Literal["candidate", "hr"]
TaskStage = Literal["pre_onboarding", "onboarding"]


class TaskOut(ORMModel):
    id: int
    application_id: int
    title: str
    description: str
    category: str
    owner: str
    stage: str
    action: str
    details: dict[str, Any]
    due_date: date | None
    requires_upload: bool
    requires_verification: bool
    status: str
    candidate_note: str | None
    hr_comment: str | None
    file_name: str | None
    completed_at: datetime | None
    source: str
    sort_order: int


class Progress(BaseModel):
    total: int
    complete: int
    percent: int


class TaskIn(BaseModel):
    """A task the recruiter adds (custom, or an AI suggestion they ticked)."""

    title: str = Field(min_length=3, max_length=200)
    description: str = Field("", max_length=1000)
    category: TaskCategory
    owner: TaskOwner = "candidate"
    stage: TaskStage = "pre_onboarding"
    due_date: date | None = None
    requires_upload: bool = False
    requires_verification: bool = False
    source: Literal["custom", "ai"] = "custom"


class TaskUpdate(BaseModel):
    title: str | None = Field(None, min_length=3, max_length=200)
    description: str | None = Field(None, max_length=1000)
    due_date: date | None = None


class ChangesRequest(BaseModel):
    comment: str = Field(min_length=3, max_length=1000)


class TaskSuggestion(BaseModel):
    """Shape requested from the AI model for role-specific tasks (validated)."""

    title: str = Field(min_length=5, max_length=120)
    description: str = Field("", max_length=300)
    category: TaskCategory
    owner: TaskOwner
    due_offset_days: int = Field(ge=-30, le=30)


class TaskSuggestionSet(BaseModel):
    tasks: list[TaskSuggestion]


class SuggestedTask(TaskSuggestion):
    due_date: date


class TaskSuggestionsOut(BaseModel):
    suggestions: list[SuggestedTask]
    source: Literal["ai", "template"]


class DayOneItem(BaseModel):
    time: str = Field(max_length=20)
    activity: str = Field(min_length=3, max_length=150)
    host: str = Field("", max_length=120)


class Plan306090(BaseModel):
    """A first-90-days plan: short bullet points per stage."""

    days_30: list[str] = Field(min_length=1, max_length=6)
    days_60: list[str] = Field(min_length=1, max_length=6)
    days_90: list[str] = Field(min_length=1, max_length=6)

    @field_validator("days_30", "days_60", "days_90")
    @classmethod
    def _clean_bullets(cls, bullets: list[str]) -> list[str]:
        cleaned = [b.strip().lstrip("-•* ").strip()[:300] for b in bullets]
        cleaned = [b for b in cleaned if b]
        if not cleaned:
            raise ValueError("Add at least one point.")
        return cleaned


class PlanIn(BaseModel):
    buddy_name: str = Field("", max_length=120)
    day1_schedule: list[DayOneItem] = Field(default_factory=list, max_length=12)
    plan_30_60_90: Plan306090
    source: Literal["template", "ai"] = "template"


class PlanOut(BaseModel):
    buddy_name: str
    day1_schedule: list[DayOneItem]
    plan_30_60_90: Plan306090 | None
    source: str
    updated_at: datetime | None


class PlanDraftOut(BaseModel):
    plan: Plan306090
    source: Literal["ai", "template"]
    missing_skills: list[str]


class JoinRequest(BaseModel):
    override: bool = False


class OnboardingOut(BaseModel):
    """Recruiter view of one hire's onboarding."""

    application_id: int
    candidate_name: str
    job_title: str
    application_status: str
    offer: OfferOut | None
    tasks: list[TaskOut]
    pre_onboarding_progress: Progress
    candidate_progress: Progress
    plan: PlanOut | None = None


class MyOnboardingOut(BaseModel):
    """Candidate view: only their own candidate-owned tasks."""

    application_id: int
    job_title: str
    designation: str
    company_name: str
    joining_date: date
    days_to_join: int
    work_location: str
    reporting_manager: str
    application_status: str
    tasks: list[TaskOut]
    progress: Progress
    plan: PlanOut | None = None


# ---------- Level 5 phase 4: tracker, notifications, history ----------
class TrackerMetrics(BaseModel):
    offers_sent: int
    accepted: int
    declined: int
    joining_this_month: int
    awaiting_verification: int
    overdue_tasks: int
    acceptance_rate: int | None  # % of answered offers that were accepted; None before any answer


class TrackerRow(BaseModel):
    application_id: int
    job_id: int
    candidate_name: str
    candidate_code: str
    job_title: str
    offer_status: str
    joining_date: date
    days_to_join: int
    pre_onboarding_percent: int
    overdue_tasks: int
    pending_verifications: int
    status: str


class TrackerOut(BaseModel):
    metrics: TrackerMetrics
    rows: list[TrackerRow]


class NotificationOut(ORMModel):
    id: int
    message: str
    link_page: str
    is_read: bool
    created_at: datetime


class NotificationsOut(BaseModel):
    unread: int
    items: list[NotificationOut]


class EventOut(BaseModel):
    id: int
    event_type: str
    message: str
    actor_name: str | None
    created_at: datetime
