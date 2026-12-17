"""Deterministic, rule-based candidate scoring. No AI and no database access.

Same input -> same output. All rules come from backend/config/*.json.

FAIRNESS: a candidate's name, email, location and gender are NEVER inputs to scoring.
`CandidateFacts` has no such fields, so they cannot influence a score or the ranking.
"""

import re
from functools import lru_cache
from typing import Any

from app.config import load_json_config
from app.labels import education_level_label, skill_label
from app.schemas import (
    BreakdownItem,
    CandidateFacts,
    JobCriteria,
    MissingSkill,
    Project,
    ScoreResult,
    SkillMatch,
)

CRITERIA = {
    "required_skills": "Required skills",
    "preferred_skills": "Preferred skills",
    "experience": "Experience",
    "education": "Education",
}
_TRAILING_PUNCTUATION = ".,;:!?"


class InvalidWeightsError(ValueError):
    """A job's weights don't cover the four criteria or don't add up to 100."""


# ---------- Normalization ----------
def _clean(text: str) -> str:
    """Lowercase, trim, collapse whitespace, strip trailing punctuation."""
    return " ".join(text.lower().split()).rstrip(_TRAILING_PUNCTUATION).strip()


def normalize_skill(raw: str) -> str:
    """Map any spelling of a skill to its canonical form, e.g. "Postgres" -> "postgresql"."""
    cleaned = _clean(raw)
    return load_json_config("skill_aliases.json").get(cleaned, cleaned)


def _unique_normalized(skills: list[str]) -> list[str]:
    return list(dict.fromkeys(normalize_skill(s) for s in skills))


def is_safe_for_free_text(alias: str) -> bool:
    """Short or ambiguous aliases (e.g. "rest", "js") are too risky to match in prose."""
    rules = load_json_config("text_matching.json")
    return alias not in rules["description_match_blocklist"] and len(alias) > rules["max_blocked_alias_length"]


@lru_cache
def _mention_pattern(skill: str) -> re.Pattern[str]:
    """Word-boundary pattern for a canonical skill or its safe aliases in free text."""
    aliases = load_json_config("skill_aliases.json")
    terms = {skill} | {
        alias for alias, canonical in aliases.items() if canonical == skill and is_safe_for_free_text(alias)
    }
    alternation = "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
    return re.compile(rf"(?<!\w)(?:{alternation})(?!\w)")


# ---------- Skill evidence ----------
def _find_evidence(
    skill: str, listed: set[str], projects: list[Project], inference_sources: list[str]
) -> SkillMatch | None:
    """Evidence order: listed skills -> project tech/description -> implied by another skill."""
    label = skill_label(skill)
    credit = load_json_config("evidence_credit.json")
    if skill in listed:
        return SkillMatch(skill=skill, label=label, evidence_type="skills", credit=credit["skills"])

    pattern = _mention_pattern(skill)
    for project in projects:
        tech = {normalize_skill(t) for t in project.tech}
        if skill in tech or pattern.search(" ".join(project.description.lower().split())):
            return SkillMatch(
                skill=skill, label=label, evidence_type="project", source=project.title,
                credit=credit["project"],
            )

    implications = load_json_config("skill_implications.json")
    for source in inference_sources:
        if skill in implications.get(source, []):
            return SkillMatch(
                skill=skill, label=label, evidence_type="inferred", source=skill_label(source),
                credit=credit["inferred"],
            )
    return None


def _match_skills(
    job_skills: list[str], candidate: CandidateFacts
) -> tuple[list[SkillMatch], list[MissingSkill]]:
    listed = {normalize_skill(s) for s in candidate.skills}
    project_tech = {normalize_skill(t) for p in candidate.projects for t in p.tech}
    inference_sources = sorted(listed | project_tech)

    matched, missing = [], []
    for skill in _unique_normalized(job_skills):
        evidence = _find_evidence(skill, listed, candidate.projects, inference_sources)
        if evidence:
            matched.append(evidence)
        else:
            missing.append(MissingSkill(skill=skill, label=skill_label(skill)))
    return matched, missing


# ---------- Weights & labels ----------
def resolve_weights(weights: dict[str, int] | None) -> dict[str, int]:
    """Use the job's weights, or the defaults; they must cover every criterion and sum to 100."""
    resolved = dict(weights) if weights else dict(load_json_config("default_weights.json"))
    if set(resolved) != set(CRITERIA) or any(w < 0 for w in resolved.values()):
        raise InvalidWeightsError(f"Weights must be non-negative and cover exactly: {', '.join(CRITERIA)}.")
    if sum(resolved.values()) != 100:
        raise InvalidWeightsError(f"Weights must add up to 100 (got {sum(resolved.values())}).")
    return resolved


def fit_label_for(score: float) -> str:
    thresholds = load_json_config("fit_labels.json")
    for label, minimum in sorted(thresholds.items(), key=lambda item: item[1], reverse=True):
        if score >= minimum:
            return label
    return min(thresholds, key=thresholds.get)


# ---------- Formatting helpers ----------
def _years(value: float) -> str:
    number = f"{value:g}"
    return f"{number} year" if value == 1 else f"{number} years"


def _join(labels: list[str]) -> str:
    return ", ".join(labels)


def _credit_word(credit: float) -> str:
    return "half" if credit == 0.5 else f"{credit:.0%}"


def _partial_credit_note(matched: list[SkillMatch]) -> str:
    """E.g. "Unit testing inferred from JUnit (half credit)"; empty when all credit is full."""
    return _join([
        f"{m.label} {'inferred from' if m.evidence_type == 'inferred' else 'seen in'} {m.source} "
        f"({_credit_word(m.credit)} credit)"
        for m in matched
        if m.credit < 1
    ])


def _skills_component(
    matched: list[SkillMatch], missing: list[MissingSkill], kind: str
) -> tuple[float, str]:
    total = len(matched) + len(missing)
    if total == 0:
        return 1.0, f"No {kind} skills listed for this job."
    raw = sum(m.credit for m in matched) / total
    text = f"Has all {total} {kind} skills" if not missing else f"Has {len(matched)} of {total} {kind} skills"
    if missing:
        text += f"; missing {_join([m.label for m in missing])}"
    if note := _partial_credit_note(matched):
        text += f". Partial credit: {note}"
    return raw, text + "."


def _experience_component(years: float, minimum: float) -> tuple[float, str]:
    if minimum <= 0:
        return 1.0, f"No minimum experience required (has {_years(years)})."
    raw = min(years / minimum, 1.0)
    if raw >= 1.0:
        return raw, f"{_years(years)} of experience vs {_years(minimum)} required."
    return raw, f"{_years(years)} of experience, below the {_years(minimum)} required."


def _education_component(degree: str, required_level: str) -> tuple[float, str]:
    config = load_json_config("education_levels.json")
    levels = config["levels"]
    required_rank = levels.get(required_level)
    if required_rank is None:
        return 1.0, "No education requirement set for this job."
    candidate_level = config["degree_aliases"].get(_clean(degree)) or config["degree_aliases"].get(
        degree.lower().strip()
    )
    if candidate_level is None:
        return 0.0, "Degree not recognised, review manually."
    required_name = education_level_label(required_level)
    gap = required_rank - levels[candidate_level]
    if gap <= 0:
        return 1.0, f"{degree} meets the {required_name} requirement."
    if gap == 1:
        return 0.5, f"{degree} is one level below the {required_name} requirement (half credit)."
    return 0.0, f"{degree} is more than one level below the {required_name} requirement."


def _required_sentence(matched: list[SkillMatch], missing: list[MissingSkill]) -> str:
    total = len(matched) + len(missing)
    if total == 0:
        return "This job lists no required skills."
    names = _join([m.label for m in matched])
    if not matched:
        return f"Meets none of the {total} required skills; missing {_join([m.label for m in missing])}."
    sentence = (
        f"Meets all {total} required skills ({names})" if not missing
        else f"Meets {len(matched)} of {total} required skills ({names}); "
        f"missing {_join([m.label for m in missing])}"
    )
    if note := _partial_credit_note(matched):
        sentence += f"; {note}"
    return sentence + "."


def _preferred_sentence(matched: list[SkillMatch], missing: list[MissingSkill]) -> str | None:
    total = len(matched) + len(missing)
    if total == 0:
        return None
    if not matched:
        return f"Has none of the {total} preferred skills."
    sentence = (
        f"Has all {total} preferred skills" if not missing
        else f"Has {len(matched)} of {total} preferred skills; missing {_join([m.label for m in missing])}"
    )
    if note := _partial_credit_note(matched):
        sentence += f"; {note}"
    return sentence + "."


# ---------- Public API ----------
def score_candidate(job: JobCriteria, candidate: CandidateFacts) -> ScoreResult:
    weights = resolve_weights(job.weights)
    matched_req, missing_req = _match_skills(job.required_skills, candidate)
    matched_pref, missing_pref = _match_skills(job.preferred_skills, candidate)

    components = {
        "required_skills": _skills_component(matched_req, missing_req, "required"),
        "preferred_skills": _skills_component(matched_pref, missing_pref, "preferred"),
        "experience": _experience_component(candidate.years_experience, job.min_experience_years),
        "education": _education_component(candidate.education.degree, job.education_level),
    }
    breakdown = [
        BreakdownItem(
            key=key,
            criterion=CRITERIA[key],
            weight=weights[key],
            raw=round(raw, 4),
            points=round(raw * weights[key], 2),
            explanation=explanation,
        )
        for key, (raw, explanation) in components.items()
    ]
    total = round(sum(raw * weights[key] for key, (raw, _) in components.items()), 1)

    sentences = [
        _required_sentence(matched_req, missing_req),
        _preferred_sentence(matched_pref, missing_pref),
        components["experience"][1],
        components["education"][1],
    ]
    return ScoreResult(
        total_score=total,
        fit_label=fit_label_for(total),
        breakdown=breakdown,
        matched_required=matched_req,
        missing_required=missing_req,
        matched_preferred=matched_pref,
        missing_preferred=missing_pref,
        rationale=" ".join(s for s in sentences if s),
    )


def score_records(job: Any, candidate: Any) -> ScoreResult:
    """Score from any objects/dicts with the right attributes (e.g. ORM rows). Still pure."""
    return score_candidate(JobCriteria.model_validate(job), CandidateFacts.model_validate(candidate))


def ranking_sort_key(result: ScoreResult, years_experience: float, candidate_code: str) -> tuple:
    """Score desc, then matched required desc, then experience desc, then candidate code asc."""
    return (-result.total_score, -len(result.matched_required), -years_experience, candidate_code)
