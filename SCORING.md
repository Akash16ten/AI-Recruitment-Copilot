# How the match score works

## In plain English (for HR and hiring managers)

Every applicant gets a **match score out of 100**: how closely their profile matches what the job asks for. It is calculated by fixed, written-down rules, the same way every time. No AI is involved, and nothing about who the person is (name, email, city, gender) is looked at. Each job has four areas, and the recruiter decides how many points each area is worth (they must add up to 100):

| What we look at | How points are earned | Default points |
|---|---|---|
| **Required skills** (must-have) | Share of the must-have skills the profile shows. A skill only *suggested* by another (e.g. MySQL suggests SQL) counts half. | 50 |
| **Preferred skills** (nice-to-have) | Same, for the nice-to-have skills | 20 |
| **Experience** | Full points once the minimum years are met; a proportional share below it | 20 |
| **Education** | Full points if the required level is met, half if one level below, none if lower | 10 |

The total gives a **fit label**: **Strong** (80+), **Moderate** (50–79.9) or **Low** (below 50). The score is a starting point for a conversation, not a verdict. It can miss things a person would notice, so **the recruiter reviews every candidate and makes every decision.** Every point is explained on screen, so you can always see *why* someone scored what they did.

---

## Technical details

All rules live in `backend/app/services/scoring.py`: a pure function with no database access and no AI. Every number comes from `backend/config/*.json`.

### 1. Weights

- Each job stores `weights` for `required_skills`, `preferred_skills`, `experience` and `education`.
- New jobs default to `default_weights.json` (50 / 20 / 20 / 10).
- `resolve_weights` rejects weights that don't have exactly those four keys, include a negative number, or don't add up to 100.
  - **Manage Jobs** returns 422 with a plain message.
  - Scoring a job that somehow has bad weights returns 409.

### 2. Formula

```
raw(criterion)   ∈ [0, 1]
points           = raw × weight            (rounded to 2 dp for display)
total_score      = round(Σ raw × weight, 1)
```

| Criterion | raw |
|---|---|
| Required skills | `Σ credit(matched required) / number of required skills` |
| Preferred skills | `Σ credit(matched preferred) / number of preferred skills` (1.0 if the job lists none) |
| Experience | `min(years / min_years, 1)`; 1.0 if the job's minimum is 0 |
| Education | 1.0 if the candidate's level ≥ required; 0.5 if exactly one level below; 0 otherwise. An unrecognised degree scores 0 with "Degree not recognised, review manually." |

### 3. Normalising skills

Every skill (job, candidate, project tech) is normalised before comparing:
1. Lowercase it, collapse spaces, and strip trailing `.,;:!?`.
2. Map it through `skill_aliases.json`: `Postgres` / `psql` → `postgresql`, `RESTful APIs` → `rest api`, `k8s` → `kubernetes`.

Jobs are stored with canonical skills and displayed with `skill_display_names.json` (`rest api` → "REST API").

### 4. Evidence order and credit

For each job skill, the **first** match wins. Credit comes from `evidence_credit.json`.

| Order | Evidence | Shown as | Credit |
|---|---|---|---|
| 1 | In the candidate's skills list | "in skills list" | 1.0 |
| 2 | In a project's tech list, or mentioned in a project description | "in project: *title*" | 1.0 |
| 3 | Implied by another listed skill or project tech via `skill_implications.json` (e.g. `fastapi` → `rest api`, `python`; `mysql` → `sql`; `pytest` → `unit testing`) | "inferred from *X* · half credit" | 0.5 |

- Implication sources are checked in alphabetical order, so the cited source is stable.
- Partial credit is written into the breakdown and the rationale, e.g. "Partial credit: REST API inferred from FastAPI (half credit)."

### 5. Description blocklist (`text_matching.json`)

Free-text project descriptions are matched on word boundaries (canonical name plus aliases), with one restriction:
- An alias is **never** matched in prose if it is in `description_match_blocklist` (`rest`, `node`, `stats`, `mongo`) or is 3 characters or shorter (`js`, `py`, `ts`). This prevents "the rest of the team" from counting as REST API.
- These aliases still count in skills lists and project tech lists.
- Canonical skills (`sql`, `aws`, `git`) are never blocked.

### 6. Education levels (`education_levels.json`)

| Level | Rank | Example degrees |
|---|---|---|
| Diploma | 1 | Diploma, Polytechnic Diploma, PG Diploma |
| Bachelor's | 2 | B.Tech, B.E., B.Sc, BCA, B.Com, BBA, BA |
| Master's | 3 | M.Tech, M.Sc, MCA, MBA, MS, MA |
| PhD | 4 | PhD, Doctorate |

### 7. Fit labels (`fit_labels.json`)

Strong ≥ 80 · Moderate ≥ 50 · Low < 50. The highest threshold the total reaches wins.

### 8. Ranking and tie-break

Applicants are sorted by:
1. total score, highest first;
2. then the number of required skills matched, highest first;
3. then years of experience, highest first;
4. then candidate code A→Z.

The same input always gives the same order. Ranks are computed over all applicants before any status filter, so a candidate's rank number never changes when you filter the list or export it.

### 9. Fairness rule

**A candidate's name, email, location and gender are never inputs to scoring.**
- The scorer reads a `CandidateFacts` model containing only skills, projects, years of experience and education. Any other attribute is dropped before scoring.
- A test changes these fields and checks the score doesn't move.
- AI is not used anywhere in scoring, ranking or fit labels ([AI_USAGE.md](AI_USAGE.md)).

---

## Worked example: CAND-005 (Vikram Singh) for Job 1, Backend Engineer (Python)

**Job 1:**
- **Required skills:** Python, FastAPI, SQL, REST API, Git.
- **Preferred skills:** Docker, AWS, PostgreSQL, Redis, Unit testing.
- **Minimum:** 2 years and a Bachelor's degree.
- **Weights:** 50 / 20 / 20 / 10.

**CAND-005:**
- **Skills list:** Python, Flask, SQL, Git, Redis, Statistics.
- **Experience:** 1.5 years.
- **Degree:** B.Tech.
- **Projects:**
  - *URL Shortener Rewrite* (tech: FastAPI, Redis): "rebuilt a Flask URL shortener in FastAPI with REST endpoints and Redis for hit counters".
  - *Sensor Data Analysis* (tech: Python, Statistics).

**Required skills (weight 50)**

| Skill | Evidence | Credit |
|---|---|---|
| Python | in skills list | 1.0 |
| FastAPI | in project "URL Shortener Rewrite" (tech list) | 1.0 |
| SQL | in skills list | 1.0 |
| REST API | "REST endpoints" in the description does **not** count (`rest` is blocklisted), so it is inferred from FastAPI (FastAPI is checked before Flask) | 0.5 |
| Git | in skills list | 1.0 |

raw = (1 + 1 + 1 + 0.5 + 1) / 5 = **0.9** → 0.9 × 50 = **45.0 points**

**Preferred skills (weight 20):**
- Redis is in the skills list (1.0).
- Docker, AWS, PostgreSQL and Unit testing are missing: SQL doesn't imply PostgreSQL, and no testing tool is listed.
- raw = 1 / 5 = **0.2** → 0.2 × 20 = **4.0 points**

**Experience (weight 20):** raw = min(1.5 / 2, 1) = **0.75** → **15.0 points**. "1.5 years of experience, below the 2 years required."

**Education (weight 10):** B.Tech → Bachelor's, which meets the Bachelor's requirement → raw **1.0** → **10.0 points**

| Criterion | Weight | raw | Points |
|---|---|---|---|
| Required skills | 50 | 0.90 | 45.0 |
| Preferred skills | 20 | 0.20 | 4.0 |
| Experience | 20 | 0.75 | 15.0 |
| Education | 10 | 1.00 | 10.0 |
| **Total** | **100** | | **74.0 → Moderate** |

**Ranking:**
- CAND-007 (Karthik Menon) also scores 74.0.
- The tie-break goes to required skills matched: CAND-005 has 5, CAND-007 has 4 (missing FastAPI).
- So CAND-005 ranks **#6** and CAND-007 **#7**.

**Rationale shown to the recruiter:**
> Meets all 5 required skills (Python, FastAPI, SQL, REST API, Git); REST API inferred from FastAPI (half credit). Has 1 of 5 preferred skills; missing Docker, AWS, PostgreSQL, Unit testing. 1.5 years of experience, below the 2 years required. B.Tech meets the Bachelor's requirement.
