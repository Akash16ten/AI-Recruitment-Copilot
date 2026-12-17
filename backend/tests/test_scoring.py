"""Pure unit tests for the scoring engine: no database, no HTTP."""

import pytest

from app.config import load_json_config
from app.schemas import CandidateFacts, JobCriteria
from app.services.scoring import (
    InvalidWeightsError,
    fit_label_for,
    normalize_skill,
    resolve_weights,
    score_candidate,
    score_records,
)


def make_job(**overrides) -> JobCriteria:
    data = {
        "required_skills": ["python", "fastapi", "sql", "rest api", "git"],
        "preferred_skills": ["docker", "aws"],
        "min_experience_years": 2,
        "education_level": "bachelor",
        "weights": None,
    }
    return JobCriteria(**{**data, **overrides})


def make_candidate(**overrides) -> CandidateFacts:
    data = {
        "skills": ["Python", "FastAPI", "SQL", "REST", "Git"],
        "projects": [],
        "years_experience": 3,
        "education": {"degree": "B.Tech"},
    }
    return CandidateFacts(**{**data, **overrides})


def evidence(result, skill: str):
    match = next(m for m in result.matched_required + result.matched_preferred if m.skill == skill)
    return match.evidence_type, match.source


def component(result, key: str):
    return next(b for b in result.breakdown if b.key == key)


# ---------- normalization ----------
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("REST", "rest api"),
        ("Postgres", "postgresql"),
        ("Py", "python"),
        ("JS", "javascript"),
        ("  Data   Viz ", "data visualization"),
        ("Python,", "python"),
        ("Node.js.", "node.js"),
        ("Docker", "docker"),
    ],
)
def test_normalize_skill(raw, expected):
    assert normalize_skill(raw) == expected


# ---------- evidence ----------
def test_listed_skill_evidence():
    result = score_candidate(make_job(), make_candidate())
    assert evidence(result, "rest api") == ("skills", None)
    assert len(result.matched_required) == 5


def test_project_only_evidence_from_description_and_tech():
    candidate = make_candidate(
        skills=["Python", "SQL", "Git"],
        projects=[
            {"title": "Billing API", "description": "Built REST APIs for invoices.", "tech": []},
            {"title": "Shop", "description": "Online shop.", "tech": ["FastAPI", "Docker"]},
        ],
    )
    result = score_candidate(make_job(), candidate)
    assert evidence(result, "rest api") == ("project", "Billing API")
    assert evidence(result, "fastapi") == ("project", "Shop")
    assert evidence(result, "docker") == ("project", "Shop")


def test_project_match_uses_word_boundaries():
    candidate = make_candidate(
        skills=[],
        projects=[{"title": "Site", "description": "A JavaScript site using MySQL.", "tech": []}],
    )
    result = score_candidate(make_job(required_skills=["java", "sql"]), candidate)
    assert [m.skill for m in result.missing_required] == ["java", "sql"]


def test_inferred_evidence_mysql_implies_sql():
    candidate = make_candidate(skills=["Python", "MySQL"])
    result = score_candidate(make_job(), candidate)
    assert evidence(result, "sql") == ("inferred", "MySQL")


def test_inferred_evidence_gets_half_credit():
    # All 5 required matched, but SQL only inferred from MySQL -> 4.5 / 5 of the 50 points.
    candidate = make_candidate(skills=["Python", "FastAPI", "MySQL", "REST", "Git"])
    result = score_candidate(make_job(), candidate)
    sql = next(m for m in result.matched_required if m.skill == "sql")
    required = component(result, "required_skills")

    assert sql.credit == 0.5
    assert required.raw == 0.9
    assert required.points == 45.0
    assert "SQL inferred from MySQL (half credit)" in required.explanation
    assert "SQL inferred from MySQL (half credit)" in result.rationale


def test_project_and_listed_evidence_get_full_credit():
    candidate = make_candidate(
        skills=["Python", "SQL", "REST", "Git"],
        projects=[{"title": "Shop", "description": "Shop backend.", "tech": ["FastAPI"]}],
    )
    result = score_candidate(make_job(), candidate)
    assert {m.credit for m in result.matched_required} == {1.0}
    assert component(result, "required_skills").raw == 1.0


@pytest.mark.parametrize("text", ["Helped the rest of the team ship faster.", "Built REST endpoints.", "Used Node for scripts."])
def test_blocklisted_aliases_never_match_in_descriptions(text):
    candidate = make_candidate(skills=[], projects=[{"title": "P", "description": text, "tech": []}])
    result = score_candidate(make_job(required_skills=["rest api", "node.js"]), candidate)
    assert [m.skill for m in result.missing_required] == ["rest api", "node.js"]


def test_blocklisted_aliases_still_match_in_skills_and_tech_lists():
    candidate = make_candidate(skills=["REST"], projects=[{"title": "P", "description": "x", "tech": ["Node"]}])
    result = score_candidate(make_job(required_skills=["rest api", "node.js"]), candidate)
    assert evidence(result, "rest api") == ("skills", None)
    assert evidence(result, "node.js") == ("project", "P")


def test_evidence_order_skills_then_project_then_inferred():
    candidate = make_candidate(
        skills=["SQL", "MySQL"],
        projects=[{"title": "P", "description": "Heavy SQL reporting.", "tech": ["PostgreSQL"]}],
    )
    assert evidence(score_candidate(make_job(), candidate), "sql") == ("skills", None)

    candidate = make_candidate(
        skills=["MySQL"],
        projects=[{"title": "P", "description": "Heavy SQL reporting.", "tech": []}],
    )
    assert evidence(score_candidate(make_job(), candidate), "sql") == ("project", "P")


# ---------- components ----------
@pytest.mark.parametrize(("years", "minimum", "raw"), [(10, 2, 1.0), (1, 2, 0.5), (0, 2, 0.0), (0, 0, 1.0)])
def test_experience_component(years, minimum, raw):
    result = score_candidate(make_job(min_experience_years=minimum), make_candidate(years_experience=years))
    assert component(result, "experience").raw == raw


@pytest.mark.parametrize(
    ("degree", "required", "raw"),
    [
        ("M.Tech", "bachelor", 1.0),
        ("B.E.", "bachelor", 1.0),
        ("Diploma", "bachelor", 0.5),
        ("Diploma", "master", 0.0),
        ("BCA", "master", 0.5),
    ],
)
def test_education_component(degree, required, raw):
    result = score_candidate(
        make_job(education_level=required), make_candidate(education={"degree": degree})
    )
    assert component(result, "education").raw == raw


def test_unrecognised_degree_scores_zero_and_asks_for_review():
    result = score_candidate(make_job(), make_candidate(education={"degree": "Certificate in Knitting"}))
    edu = component(result, "education")
    assert edu.raw == 0.0
    assert edu.explanation == "Degree not recognised, review manually."


def test_no_preferred_skills_gives_full_credit():
    result = score_candidate(make_job(preferred_skills=[]), make_candidate())
    assert component(result, "preferred_skills").raw == 1.0


def test_total_is_weighted_sum():
    # 4/5 required (no FastAPI), 0/2 preferred, 1/2 experience, full education
    candidate = make_candidate(skills=["Python", "SQL", "REST", "Git"], years_experience=1)
    result = score_candidate(make_job(), candidate)
    assert result.total_score == 40 + 0 + 10 + 10
    assert result.fit_label == "Moderate"
    assert sum(b.weight for b in result.breakdown) == 100


# ---------- weights & labels ----------
def test_default_weights_sum_to_100():
    assert sum(load_json_config("default_weights.json").values()) == 100
    assert resolve_weights(None) == load_json_config("default_weights.json")


@pytest.mark.parametrize(
    "weights",
    [
        {"required_skills": 50, "preferred_skills": 20, "experience": 20, "education": 20},
        {"required_skills": 80, "preferred_skills": 20},
        {"required_skills": 120, "preferred_skills": -20, "experience": 0, "education": 0},
    ],
)
def test_invalid_weights_are_rejected(weights):
    with pytest.raises(InvalidWeightsError):
        score_candidate(make_job(weights=weights), make_candidate())


def test_custom_weights_are_used():
    weights = {"required_skills": 100, "preferred_skills": 0, "experience": 0, "education": 0}
    result = score_candidate(make_job(weights=weights), make_candidate(years_experience=0))
    assert result.total_score == 100.0


@pytest.mark.parametrize(
    ("score", "label"),
    [(100, "Strong"), (80, "Strong"), (79.9, "Moderate"), (75, "Moderate"), (50, "Moderate"), (49.9, "Low"), (0, "Low")],
)
def test_fit_labels_from_config(score, label):
    assert fit_label_for(score) == label


# ---------- determinism & fairness ----------
def test_same_input_same_output():
    job, candidate = make_job(), make_candidate(skills=["Py", "MySQL", "Git"])
    assert score_candidate(job, candidate).model_dump() == score_candidate(job, candidate).model_dump()


def test_name_email_location_never_affect_score():
    base = {
        "skills": ["Python", "Flask", "MySQL"],
        "projects": [{"title": "X", "description": "REST service", "tech": ["Docker"]}],
        "years_experience": 2.5,
        "education": {"degree": "BCA", "institution": "Somewhere"},
    }
    job = {
        "required_skills": ["python", "sql"],
        "preferred_skills": ["docker"],
        "min_experience_years": 1,
        "education_level": "bachelor",
        "weights": None,
    }
    a = score_records(job, {**base, "name": "Asha Rao", "email": "a@x.com", "location": "Pune", "gender": "F"})
    b = score_records(job, {**base, "name": "Rahul Das", "email": "r@y.com", "location": "Delhi", "gender": "M"})
    assert a.model_dump() == b.model_dump()


def test_rationale_is_built_from_facts():
    result = score_candidate(make_job(), make_candidate(skills=["Python", "SQL", "REST", "Git"]))
    assert result.rationale.startswith("Meets 4 of 5 required skills (Python, SQL, REST API, Git); missing FastAPI.")
    assert "3 years of experience vs 2 years required." in result.rationale
    assert "B.Tech meets the Bachelor's requirement." in result.rationale
    assert len(result.rationale.split(". ")) == 4  # required, preferred, experience, education
