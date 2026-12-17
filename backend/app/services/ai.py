"""AI helpers backed by Google Gemini, each with a deterministic non-AI fallback.

AI is used ONLY to draft things a person reviews before they are saved:
  1. interview questions for a recruiter,
  2. a profile from resume text,
  3. up to 3 role-specific onboarding task ideas (never added automatically), and
  4. a 30-60-90 day plan that the recruiter edits before saving.

AI is NEVER used for scoring, ranking, fit labels, application status, offer terms, CTC or
any hiring decision. Those come from app/services/scoring.py (rule-based) and from people.

Every AI result is validated with Pydantic. On any failure (no API key, timeout,
API error, invalid JSON, wrong shape) we fall back to a template and mark
source="template"; successful AI output is marked source="ai".
"""

import json
import logging
import re
from collections.abc import Callable
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Literal, TypeVar

from pydantic import BaseModel

from app.config import get_settings, load_json_config
from app.labels import skill_label
from app.schemas import (
    InterviewQuestion,
    TaskSuggestion,
    TaskSuggestionSet,
    InterviewQuestionSet,
    Plan306090,
    ResumeDraft,
    ScoreResult,
    StoredQuestions,
)
from app.services.scoring import normalize_skill

logger = logging.getLogger(__name__)

Source = Literal["ai", "template"]
ModelT = TypeVar("ModelT", bound=BaseModel)

QUESTION_COUNT = 3
# One retry for transient errors (429/5xx); the total stays within AI_TIMEOUT_SECONDS.
ATTEMPTS = 2
MAX_JOB_DESCRIPTION_CHARS = 2000
MAX_RESUME_CHARS = 15000


class AIUnavailableError(RuntimeError):
    """No API key configured (or the provider can't be used)."""


# ---------- Provider (the only Gemini-specific code) ----------
@lru_cache
def _client(api_key: str, timeout_seconds: int) -> Any:
    from google import genai
    from google.genai import types

    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=timeout_seconds * 1000 // ATTEMPTS,
            retry_options=types.HttpRetryOptions(attempts=ATTEMPTS, initial_delay=0.5, max_delay=1.0),
        ),
    )


def generate_json(prompt: str, schema: type[BaseModel]) -> dict[str, Any]:
    """Ask the model for JSON matching `schema`. Raises on any problem; callers fall back."""
    from google.genai import types

    settings = get_settings()
    if not settings.gemini_api_key:
        raise AIUnavailableError("GEMINI_API_KEY is not set")
    response = _client(settings.gemini_api_key, settings.ai_timeout_seconds).models.generate_content(
        model=settings.gemini_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=schema,
            temperature=0.3,
        ),
    )
    return json.loads(response.text)


def _ai_or_fallback(
    prompt: str,
    schema: type[ModelT],
    fallback: Callable[[], ModelT],
    check: Callable[[ModelT], bool] = lambda _: True,
) -> tuple[ModelT, Source]:
    try:
        result = schema.model_validate(generate_json(prompt, schema))
        if not check(result):
            raise ValueError("AI output failed validation checks")
        return result, "ai"
    except AIUnavailableError:
        logger.info("AI not configured; using template for %s", schema.__name__)
    except Exception:  # timeout, API error, bad JSON, wrong shape: all fall back
        logger.warning("AI call failed; using template for %s", schema.__name__, exc_info=True)
    return fallback(), "template"


# ---------- Interview questions ----------
_QUESTION_RULES = """You help a recruiter prepare a fair, job-related interview.
Rules:
- Use ONLY the facts in the JSON below. Do not invent experience, employers, projects or skills.
- Keep every question fair and job-related. Never ask about age, gender, religion, caste,
  marital status, family, pregnancy, health, disability, nationality, ethnicity or any other
  personal or protected attribute.
- Return exactly 3 questions, in this order:
  1. The candidate's biggest gap, chosen by this priority (use the FIRST that applies):
     a. a MISSING required skill (score.missing_required);
     b. a required skill with HALF credit, i.e. only inferred from another skill
        (score.matched_required lines containing "inferred from");
     c. a required skill only seen in a project (score.matched_required lines with "in project");
     d. a MISSING preferred skill (score.missing_preferred).
  2. Dig into ONE specific project from candidate.projects, naming it by its title.
  3. A practical, role-specific scenario question for this job.
- For each question give: question (1-3 sentences, addressed to the candidate), focus_skill
  and why_asked (one short line that cites the evidence, e.g.
  "FastAPI was only seen in a side project").
- focus_skill MUST be exactly one name from allowed_focus_skills. It is a skill, never a
  project title.
"""


def _evidence_line(match: Any) -> str:
    if match.evidence_type == "skills":
        return f"{match.label}: in skills list"
    where = "in project" if match.evidence_type == "project" else "inferred from"
    return f"{match.label}: {where} {match.source} (credit {match.credit:g})"


def _question_facts(job: Any, candidate: Any, score: ScoreResult) -> dict[str, Any]:
    """Facts sent to the model. No name, email or location: they are not job-relevant."""
    return {
        "job": {
            "title": job.title,
            "description": job.description[:MAX_JOB_DESCRIPTION_CHARS],
            "required_skills": [skill_label(s) for s in job.required_skills],
            "preferred_skills": [skill_label(s) for s in job.preferred_skills],
            "min_experience_years": job.min_experience_years,
        },
        "candidate": {
            "years_experience": candidate.years_experience,
            "degree": candidate.education.get("degree", ""),
            "skills": candidate.skills,
            "projects": candidate.projects,
        },
        "allowed_focus_skills": sorted(allowed_focus_skills(job, candidate).values()),
        "score": {
            "matched_required": [_evidence_line(m) for m in score.matched_required],
            "missing_required": [m.label for m in score.missing_required],
            "matched_preferred": [_evidence_line(m) for m in score.matched_preferred],
            "missing_preferred": [m.label for m in score.missing_preferred],
        },
    }


def _weakest_area(score: ScoreResult) -> tuple[str, str]:
    """(focus skill, why) for Q1 when nothing required is missing.

    Priority: half-credit (inferred) required -> project-only required -> missing preferred
    -> partial-credit preferred -> depth in a required skill.
    """
    def why(m: Any) -> str:
        if m.evidence_type == "inferred":
            return f"{m.label} is required but was only inferred from {m.source} (half credit)."
        return f"{m.label} is required but was only seen in the project '{m.source}'."

    for evidence_type in ("inferred", "project"):
        weak = [m for m in score.matched_required if m.evidence_type == evidence_type]
        if weak:
            m = min(weak, key=lambda m: m.credit)
            return m.label, why(m)
    if score.missing_preferred:
        skill = score.missing_preferred[0].label
        return skill, f"{skill} is a preferred skill with no evidence in the profile."
    partial_preferred = [m for m in score.matched_preferred if m.evidence_type != "skills"]
    if partial_preferred:
        m = partial_preferred[0]
        where = f"only inferred from {m.source}" if m.evidence_type == "inferred" else f"only seen in the project '{m.source}'"
        return m.label, f"{m.label} was {where}."
    first = score.matched_required[0].label if score.matched_required else "the core skills"
    return first, f"All requirements are met; checks depth in {first}."


def allowed_focus_skills(job: Any, candidate: Any) -> dict[str, str]:
    """canonical -> display name for every skill a question may focus on."""
    skills = [
        *job.required_skills,
        *job.preferred_skills,
        *(candidate.skills or []),
        *(t for p in candidate.projects or [] for t in p.get("tech") or []),
    ]
    return {normalize_skill(s): skill_label(normalize_skill(s)) for s in skills if s.strip()}


def focus_skills_are_valid(questions: InterviewQuestionSet, job: Any, candidate: Any) -> bool:
    """Every focus_skill must be a known skill name, never a project title."""
    allowed = allowed_focus_skills(job, candidate)
    project_titles = {" ".join(p["title"].lower().split()) for p in candidate.projects or []}
    for q in questions.questions:
        cleaned = " ".join(q.focus_skill.lower().split())
        if cleaned in project_titles or normalize_skill(q.focus_skill) not in allowed:
            return False
    return True


def template_questions(job: Any, candidate: Any, score: ScoreResult) -> InterviewQuestionSet:
    """Deterministic fallback built from missing skills, project titles and the role."""
    if score.missing_required:
        skill = score.missing_required[0].label
        q1 = InterviewQuestion(
            question=(
                f"This role needs {skill}, which isn't in your profile yet. What related experience "
                f"would you build on, and how would you get productive with {skill} in your first weeks?"
            ),
            focus_skill=skill,
            why_asked=f"{skill} is a required skill with no evidence in the profile.",
        )
    else:
        skill, why = _weakest_area(score)
        q1 = InterviewQuestion(
            question=f"Tell us about hands-on work you've done with {skill}. What did you build and what was hard about it?",
            focus_skill=skill,
            why_asked=why,
        )

    projects = candidate.projects or []
    evidence_titles = {m.source for m in score.matched_required + score.matched_preferred if m.evidence_type == "project"}
    project = next((p for p in projects if p["title"] in evidence_titles), projects[0] if projects else None)
    if project:
        tech = ", ".join(project.get("tech") or []) or "the tools you chose"
        q2 = InterviewQuestion(
            question=(
                f"In your project '{project['title']}', what was your own role? Walk us through one "
                f"technical decision you made with {tech} and what you would do differently now."
            ),
            focus_skill=(project.get("tech") or [skill])[0],
            why_asked=f"Checks depth behind the project '{project['title']}' listed in the profile.",
        )
    else:
        q2 = InterviewQuestion(
            question="Describe a recent piece of work you're proud of: the problem, your part in it, and the result.",
            focus_skill=skill,
            why_asked="No projects are listed, so this asks for a concrete example.",
        )

    core = [skill_label(s) for s in job.required_skills[:2]] or ["the core skills"]
    q3 = InterviewQuestion(
        question=(
            f"Imagine you've just joined as {job.title} and are given a task that relies on "
            f"{' and '.join(core)}. How would you plan it, build it, and check it works? "
            "What risks would you raise early?"
        ),
        focus_skill=core[0],
        why_asked=f"Practical scenario for the {job.title} role.",
    )
    return InterviewQuestionSet(questions=[q1, q2, q3])


def generate_interview_questions(job: Any, candidate: Any, score: ScoreResult) -> StoredQuestions:
    prompt = _QUESTION_RULES + "\nFacts:\n" + json.dumps(_question_facts(job, candidate, score), indent=1)
    result, source = _ai_or_fallback(
        prompt,
        InterviewQuestionSet,
        fallback=lambda: template_questions(job, candidate, score),
        check=lambda r: len(r.questions) == QUESTION_COUNT and focus_skills_are_valid(r, job, candidate),
    )
    return StoredQuestions(
        questions=result.questions, source=source, generated_at=datetime.now(timezone.utc)
    )


# ---------- Resume parsing ----------
_RESUME_RULES = """Extract a candidate profile from the resume text below.
Rules:
- Use ONLY information written in the text. Never guess or invent.
- Leave a field empty ("" , null or []) when the resume doesn't state it.
- years_experience: total professional experience in years if stated or clearly computable
  from dated roles; otherwise null.
- skills: technical and professional skills as short names (e.g. "Python", "SQL", "Excel").
- projects: title, a one or two sentence description, and the tech used.
- education: the highest degree (e.g. "B.Tech"), field, institution and graduation year.
"""


def parse_resume_with_ai(text: str, fallback: Callable[[], ResumeDraft]) -> tuple[ResumeDraft, Source]:
    prompt = _RESUME_RULES + "\nResume text:\n" + text[:MAX_RESUME_CHARS]
    return _ai_or_fallback(prompt, ResumeDraft, fallback=fallback)


# ---------- Role-specific onboarding tasks (suggestions only; a recruiter picks which to add) ----------
MAX_TASK_SUGGESTIONS = 3
_TASK_RULES = """You help HR prepare a new hire's pre-onboarding checklist.
Suggest up to 3 EXTRA tasks specific to this role that are NOT already in the existing checklist.
Rules:
- Practical preparation only (accounts to create, tools to install, short reading). No legal,
  financial, medical or personal-data requests (never ask for bank, ID or health details).
- Use only the job facts below. Keep titles short (under 12 words) and descriptions to one sentence.
- category is one of: Documents, Forms, Policies, IT Setup, Learning, Day 1.
- owner is "candidate" (the new hire does it) or "hr" (HR/IT does it).
- due_offset_days is relative to the joining date (negative = before joining), between -30 and 30.
"""


def _task_facts(job: Any, designation: str, existing_titles: list[str]) -> dict[str, Any]:
    return {
        "job_title": job.title,
        "designation": designation,
        "department": job.department,
        "description": job.description[:MAX_JOB_DESCRIPTION_CHARS],
        "required_skills": [skill_label(s) for s in job.required_skills],
        "existing_checklist": existing_titles,
    }


def template_task_suggestions(job: Any, existing_titles: list[str]) -> TaskSuggestionSet:
    """Fallback: tasks from config/role_task_suggestions.json whose keywords match the job."""
    config = load_json_config("role_task_suggestions.json")

    def hits(rule: dict[str, Any], text: str) -> int:
        return sum(bool(re.search(rf"(?<!\w){re.escape(k)}(?!\w)", text.lower())) for k in rule["keywords"])

    # Best-matching rule first; a keyword in the job title counts more than one in the description.
    scored = sorted(
        ((3 * hits(rule, job.title) + hits(rule, job.description), i, rule) for i, rule in enumerate(config["rules"])),
        key=lambda item: (-item[0], item[1]),
    )
    tasks = [task for score, _, rule in scored if score > 0 for task in rule["tasks"]] or config["default"]
    taken = {t.lower() for t in existing_titles}
    fresh = [TaskSuggestion(**t) for t in tasks if t["title"].lower() not in taken]
    return TaskSuggestionSet(tasks=fresh[:MAX_TASK_SUGGESTIONS])


def suggest_onboarding_tasks(job: Any, designation: str, existing_titles: list[str]) -> tuple[TaskSuggestionSet, Source]:
    prompt = _TASK_RULES + "\nFacts:\n" + json.dumps(_task_facts(job, designation, existing_titles), indent=1)
    taken = {t.lower() for t in existing_titles}
    return _ai_or_fallback(
        prompt,
        TaskSuggestionSet,
        fallback=lambda: template_task_suggestions(job, existing_titles),
        check=lambda r: 1 <= len(r.tasks) <= MAX_TASK_SUGGESTIONS and all(t.title.lower() not in taken for t in r.tasks),
    )


# ---------- 30-60-90 day plan ----------
PLAN_BULLETS = (3, 4)
_PLAN_RULES = """You help a hiring manager draft a 30-60-90 day onboarding plan for a new hire.
Rules:
- Use ONLY the facts in the JSON below. Do not invent projects, products, people or tools that
  aren't mentioned.
- Give 3 or 4 short bullet points (one sentence each, under 25 words) for each stage:
  days_30 (learn and settle in), days_60 (contribute with support), days_90 (deliver independently).
- Make it role-specific. Include learning the candidate's missing_skills early, so they can close
  those gaps. Never mention scores, ranks or how the candidate compared to others.
- No personal, medical, financial or legal content.
"""


def _plan_facts(application: Any, gaps: list[str]) -> dict[str, Any]:
    job, offer = application.job, application.offer
    return {
        "designation": offer.designation if offer else job.title,
        "department": job.department,
        "job_description": job.description[:MAX_JOB_DESCRIPTION_CHARS],
        "required_skills": [skill_label(s) for s in job.required_skills],
        "missing_skills": gaps,
        "reporting_manager": (offer.reporting_manager if offer else "") or "the manager",
    }


def plan_is_valid(plan: Plan306090) -> bool:
    low, high = PLAN_BULLETS
    return all(low <= len(stage) <= high for stage in (plan.days_30, plan.days_60, plan.days_90))


def draft_30_60_90_plan(application: Any, gaps: list[str], fallback: Callable[[], Plan306090]) -> tuple[Plan306090, Source]:
    prompt = _PLAN_RULES + "\nFacts:\n" + json.dumps(_plan_facts(application, gaps), indent=1)
    return _ai_or_fallback(prompt, Plan306090, fallback=fallback, check=plan_is_valid)
