# Level 1 Report: Scoring Engine and Recruiter Dashboard

## 1. Summary

- **Scoring engine** (`backend/app/services/scoring.py`):
  - Pure and deterministic: no AI and no database access.
  - Every rule comes from JSON config files.
  - Each job skill is checked for evidence in a fixed order: the candidate's skills list, then their projects, then skills implied by other skills. The evidence type and its source are always returned.
  - Four weighted criteria give a total out of 100, plus a fit label and a template-generated rationale.
  - Name, email, location and gender are never inputs to scoring.
- **API:**
  - `GET /jobs/{id}/ranking` ranks applicants live.
  - `GET /applications/{id}` returns the full score breakdown.
  - `PATCH /applications/{id}/status` records the decision and who made it.
  - `GET /jobs/{id}/admin` returns the job with its weights.
  - All four are recruiter only.
  - The ranking loads the job, its applications and their candidates in one SQL query.
- **Dashboard ("Candidate Review"):**
  - Step 1: choose a job; an "About this job" box explains how candidates are scored.
  - Summary metrics across the top.
  - Step 2: the ranked table, with progress bars and a status filter.
  - Step 3: click a row to see the candidate's profile, score card with breakdown, matched skills with evidence tags, missing skills, a "Why this score" box, and the status decision with save.
  - Plain language throughout, no JSON.
- **Tests:** 62/62 pass (10 from L0, 52 new).
- **Browser check:** the full recruiter flow was run in real Chrome: pick a job → ranked table → select a candidate → breakdown and evidence → change status → table and metrics refresh.

## 2. New and changed files

| File | Status | Purpose |
|---|---|---|
| `backend/app/services/scoring.py` | new | Scoring engine: normalization, evidence, components, rationale, fit label, ranking key |
| `backend/app/labels.py` | new | Display names for skills and education levels, read from config |
| `backend/app/routers/applications.py` | new | `GET /applications/{id}`, `PATCH /applications/{id}/status` |
| `backend/app/routers/jobs.py` | changed | Added `/jobs/{id}/admin` and `/jobs/{id}/ranking`; the existing endpoints are unchanged |
| `backend/app/schemas.py` | changed | Scoring inputs and result, ranking, status update and application detail schemas; `JobAdminOut` |
| `backend/app/models.py` | changed | `UTCDateTime` type (timestamps now carry their time zone), `Application.updater` relationship and `updated_by_name` |
| `backend/app/main.py` | changed | Registers the applications router; invalid weights return a 409 with a friendly message |
| `backend/config/skill_implications.json` | new | 15 entries mapping a skill to the skills it implies |
| `backend/config/fit_labels.json` | new | Strong ≥ 75, Moderate ≥ 50, Low ≥ 0 |
| `backend/config/skill_display_names.json` | new | Canonical skill → display name (`rest api` → `REST API`) |
| `backend/config/skill_aliases.json` | changed | Moved `pytest`, `unittest`, `junit` and `aws lambda` to implications (34 aliases remain) |
| `backend/config/education_levels.json` | changed | Added `level_names` (`bachelor` → `Bachelor's`) |
| `backend/tests/test_scoring.py` | new | 39 pure unit tests (no database) |
| `backend/tests/test_applications.py` | new | 13 API tests |
| `frontend/pages/recruiter_home.py` | rewritten | The Candidate Review dashboard |
| `frontend/api_client.py` | changed | `list_jobs`, `get_job_ranking`, `get_application` (cached 30 s); `update_application_status` clears the cache |
| `frontend/session_utils.py` | changed | The recruiter notice now sits under the page title |
| `frontend/requirements.txt` | changed | Pinned `pandas==3.1.2` (already pulled in by Streamlit) |
| `README.md` | changed | Status line and a table of the config files |

## 3. Scoring algorithm (as implemented)

### Inputs

Scoring takes two inputs, `JobCriteria` and `CandidateFacts`. Both are Pydantic models and ignore any extra attributes.

- **`JobCriteria`:**
  - `required_skills` and `preferred_skills`
  - `min_experience_years`
  - `education_level`
  - `weights`, which may be empty
- **`CandidateFacts`:**
  - `skills`
  - `projects`, each with `title`, `description` and `tech`
  - `years_experience`
  - `education.degree`

`CandidateFacts` has no name, email, location or gender fields. This fairness rule is stated in a comment in both `scoring.py` and `schemas.py`, and a test checks it.

### Normalization

To normalize a skill name:

1. Lowercase it.
2. Trim it and collapse repeated spaces.
3. Strip trailing `.,;:!?`.
4. Look it up in `skill_aliases.json`.

For example, `"REST"` → `rest api`, `"Postgres"` → `postgresql`, `"Py"` → `python` and `"JS"` → `javascript`. Job skills are normalized the same way and de-duplicated.

### Evidence

Each job skill (required and preferred) is checked in this order. The first hit wins.

1. **`skills`:** the normalized skill is in the candidate's listed skills.
2. **`project`:** the skill appears in a project. Either it is in the project's `tech` list after normalization, or the description mentions it or one of its aliases. Description matches are case-insensitive and on word boundaries (`(?<!\w)…(?!\w)`), so "Java" doesn't match "JavaScript" and "SQL" doesn't match "MySQL". `source` holds the project title.
3. **`inferred`:** `skill_implications.json` says another skill the candidate has implies it, for example `mysql` → `sql`. "Has" means a listed skill or an item in a project's `tech` list. `source` holds that skill's display name, e.g. "MySQL". Inference is one step only, and sources are checked in sorted order so the result is deterministic.

All three evidence types count as a full match.

### Components

Each component is a number from 0 to 1, multiplied by its weight.

| Criterion | Formula |
|---|---|
| Required skills | `matched_required / total_required` (1.0 if the job lists none) |
| Preferred skills | `matched_preferred / total_preferred` (1.0 if the job lists none) |
| Experience | `min(years / min_experience_years, 1.0)` (1.0 if the minimum is 0) |
| Education | 1.0 if the candidate's level ≥ the required level; 0.5 if exactly one level below; 0 otherwise |

For education:

- The degree is mapped to a level through `degree_aliases`, after the same cleaning (with a raw-lowercase fallback, so both `b.e` and `m.e.` are found).
- A degree that can't be mapped scores 0 with the explanation "Degree not recognised, review manually".
- Levels are diploma 1, bachelor 2, master 3, phd 4.

### Weights

- The job's `weights` are used if present; otherwise `default_weights.json` (50 / 20 / 20 / 10).
- The weights must have exactly the four keys, no negative values, and add up to 100.
- If they don't, scoring raises `InvalidWeightsError`, which the API returns as a 409 with a friendly message.

### Total, fit label and rationale

- **Total:** `round(Σ raw × weight, 1)`. Each breakdown row shows `points = round(raw × weight, 2)`.
- **Fit label:** taken from `fit_labels.json`, checking the highest threshold first: Strong ≥ 75, Moderate ≥ 50, Low otherwise.
- **Rationale:** 3–4 sentences from fixed templates, built only from the computed facts:
  1. "Meets X of Y required skills (A, B); missing C."
  2. "Has X of Y preferred skills; missing …" (left out if the job has no preferred skills).
  3. "N years of experience vs M years required." or "…, below the M years required."
  4. "B.Tech meets the Bachelor's requirement." or "Diploma is one level below the Bachelor's requirement (half credit)." or "Degree not recognised, review manually."

### Result

`ScoreResult` contains:

- `total_score` and `fit_label`
- `breakdown`: a list of `{key, criterion, weight, raw, points, explanation}`
- `matched_required` and `matched_preferred`: lists of `{skill, label, evidence_type, source}`
- `missing_required` and `missing_preferred`: lists of `{skill, label}`
- `rationale`

### Ranking

- Sort by `total_score` descending, then matched-required count descending, then `years_experience` descending, then `candidate_code` ascending.
- Scores are computed on every request; none are stored.
- Config files are cached with `lru_cache`, and so are the compiled skill patterns.

## 4. New endpoints

| Method | Path | Who | Request | Response |
|---|---|---|---|---|
| GET | `/jobs/{id}/ranking` | Recruiter | Optional `?status=New&status=Hold` (repeatable) | `{job: JobAdmin, rows: [{rank, application_id, candidate_id, candidate_code, name, location, years_experience, education_degree, total_score, fit_label, status, matched_required_count, total_required}]}`; 401 / 403 / 404 |
| GET | `/jobs/{id}/admin` | Recruiter | none | `JobAdmin`; 403 / 404 |
| GET | `/applications/{id}` | Recruiter | none | `{id, candidate_id, job_id, status, created_at, updated_at, updated_by_name, candidate: Candidate, job: JobAdmin, score: ScoreResult}`; 403 / 404 |
| PATCH | `/applications/{id}/status` | Recruiter | `{"status": "New" \| "Shortlisted" \| "Hold" \| "Rejected"}` | `{id, candidate_id, job_id, status, updated_at, updated_by_name}`; 422 for an invalid status, 403 for a candidate, 404 if missing |

- **`JobAdmin`** is the existing `Job` plus `weights`, `education_label` (e.g. "Bachelor's") and `skill_labels` (canonical → display).
- **Status filter on the ranking:** ranks are computed over all applicants first, then filtered, so a filtered row keeps its overall rank.
- **Unchanged:** the existing `GET /jobs` and `GET /jobs/{id}` responses (candidates still don't see weights).
- **Timestamps** are now returned in UTC with a `Z` suffix.

## 5. Actual computed rankings

### Job 1: Backend Engineer (Python)

Requirements: Python, FastAPI, SQL, REST API and Git; at least 2 years; Bachelor's degree.

| Rank | Code | Name | Score | Fit | Required | Top reasons |
|---|---|---|---|---|---|---|
| 1 | CAND-002 | Priya Nair | 100.0 | Strong | 5/5 | All required and preferred skills. SQL, Redis and Unit testing were found only in her projects. Wins the tie with CAND-001 on experience (6 years vs 4.5) |
| 2 | CAND-001 | Aarav Sharma | 100.0 | Strong | 5/5 | All required and preferred skills (REST and Postgres normalized). Unit testing found in project "Internal Auth Gateway" |
| 3 | CAND-003 | Rohan Mehta | 96.0 | Strong | 5/5 | All required skills ("Py" → Python). 4/5 preferred: missing PostgreSQL; AWS and Redis found in projects |
| 4 | CAND-006 | Ananya Iyer | 86.0 | Strong | 4/5 | Missing FastAPI (Java/Spring stack); Python only in a project. 4/5 preferred, with Unit testing inferred from JUnit |
| 5 | CAND-005 | Vikram Singh | 79.0 | Strong | 5/5 | FastAPI and REST API only from a side project. 1.5 years vs 2 required (15/20). 1/5 preferred |
| 6 | CAND-004 | Sneha Reddy | 78.0 | Strong | 4/5 | Missing FastAPI (Django background). 2/5 preferred (Docker from a project) |
| 7 | CAND-007 | Karthik Menon | 74.0 | Moderate | 4/5 | Missing FastAPI (Node/Express). SQL only in a project. 1/5 preferred |
| 8 | CAND-010 | Meera Joshi | 50.0 | Moderate | 2/5 | Only SQL, plus Python from a project; missing FastAPI, REST API and Git. No preferred skills |
| 9 | CAND-009 | Arjun Patel | 45.0 | Low | 2/5 | Missing Python, FastAPI and SQL; REST API only from a project. Diploma gets half credit |
| 10 | CAND-008 | Ishita Banerjee | 30.0 | Low | 2/5 | 0 years of experience. SQL inferred from MySQL; missing FastAPI, REST API and Git |

### Job 2: Data Analyst

Requirements: SQL, Python, Excel, Data visualization and Statistics; at least 1 year; Bachelor's degree.

| Rank | Code | Name | Score | Fit | Required | Top reasons |
|---|---|---|---|---|---|---|
| 1 | CAND-010 | Meera Joshi | 100.0 | Strong | 5/5 | All required skills (Python from a project) and all 4 preferred (pandas from a project) |
| 2 | CAND-004 | Sneha Reddy | 65.0 | Moderate | 3/5 | Missing Data visualization and Statistics. 1/4 preferred (pandas from a project) |
| 3 | CAND-005 | Vikram Singh | 60.0 | Moderate | 3/5 | Missing Excel and Data visualization. No preferred skills |
| 4 | CAND-008 | Ishita Banerjee | 30.0 | Low | 2/5 | 0 years of experience. SQL inferred from MySQL; no preferred skills |

## 6. Fit labels that differ from the intended L0 labels

The **ordering** matches what L0 intended for Job 1: the 3 strong candidates are on top, the 4 partial ones are in the middle (ranks 4–7), and the 3 weak ones are at the bottom. Tests check this. Some **labels** differ:

| Candidate | Intended (L0) | Computed | Why |
|---|---|---|---|
| CAND-006 Ananya | partial | **Strong** (86) | 4/5 required (40) + 4/5 preferred (16) + full experience (20) + full education (10). Missing FastAPI only costs 10 points |
| CAND-005 Vikram | partial | **Strong** (79) | Every evidence type gets full credit (per spec), so FastAPI and REST from his side project count fully. Only the experience shortfall costs points (−5) |
| CAND-004 Sneha | partial | **Strong** (78) | 4/5 required + full experience and education = 70 points before any preferred skills |
| CAND-010 Meera | weak | **Moderate** (50.0, exactly at the threshold) | Full experience and education give her a 30-point base; 2/5 required adds 20 |

**Root cause:** the required-skills weight of 50 is the only one that tells a specialist from a generalist. Missing one required skill costs only 10 points, and experience and education are easy to max out with these weights. These are config choices, and I didn't change them, so it's your call. Options:

- Raise the Strong threshold to 80 in `fit_labels.json`. This would label CAND-005 and CAND-004 as Moderate; CAND-006 (86) would stay Strong.
- Give partial credit to project-only or inferred evidence.
- Shift weight from experience and education to required skills.

## 7. UI walkthrough (recruiter)

1. **Sign in** as the recruiter. You land on **Candidate Review**. The notice "Scores assist review. Final hiring decisions are made by the recruiter." appears under the title and in the sidebar.
2. **Step 1, Choose a job.** A dropdown lists the job titles; closed jobs are marked "(closed)". Below it, a collapsed **About this job** box shows:
   - Must-have and nice-to-have skills as chips.
   - Minimum experience and education level.
   - A small "How candidates are scored" table with the points for each criterion and a plain-language description.
3. **Summary row:** Total applicants · Strong fits · Shortlisted · Pending review (New).
4. **Step 2, Review ranked candidates.**
   - A status filter shows all four statuses by default.
   - The ranked table has these columns: Rank, Candidate, Match score (blue progress bar, 0–100), Fit (🟢 Strong / 🟡 Moderate / 🔴 Low), Required skills ("4/5"), Experience (yrs), Education, Status.
   - Clicking a row's checkbox selects that candidate.
5. **Step 3, Review the candidate:**
   - **Profile card:** name, code, location, experience, degree with field, institution and year, listed skills as chips, and projects (title, description, tech chips).
   - **Score card:** a large "96.0 / 100" with a fit badge, then a table of Criterion | Weight | Points earned | Why. The text wraps.
   - **✅ Matched skills**, split into Required and Preferred. Each skill has a coloured evidence tag: "in skills list", "in project: Inventory Sync API" or "inferred from MySQL".
   - **❌ Missing skills**, also split into Required and Preferred, shown as red chips or "Nothing missing".
   - **Why this score:** the rationale sentences.
   - **Your decision:** a status dropdown and a **Save status** button, enabled only when the status has changed. Saving shows a toast ("Saved: Rohan Mehta is now 'Shortlisted'."), refreshes the table and metrics, and shows "Last updated by Riya Kapoor on 17 Dec 2026, 07:55 UTC".
   - A disabled **Generate interview questions (coming in L2)** button.
6. **Changing the status filter** clears the selection rather than leaving it on a different candidate.

## 8. Test results

`cd backend && pytest -v` → **62 passed in 2.00s**

- **`test_auth.py`** (10, L0): all pass, unchanged.
- **`test_scoring.py`** (39 tests, pure, no database):
  - Normalization (8 cases: REST, Postgres, Py, JS, spaces, punctuation).
  - Evidence from the skills list, from project descriptions and tech lists, and inferred (MySQL → SQL).
  - Word boundaries (Java vs JavaScript, SQL vs MySQL) and the evidence order.
  - Experience: cap, partial, zero, and no minimum.
  - Education: full, half and zero, plus an unrecognised degree.
  - Empty preferred list and the weighted total.
  - Weights: defaults add up to 100, 3 invalid sets are rejected, custom weights are used.
  - Fit-label thresholds (6 cases).
  - Determinism, and the fairness check (name, email, location and gender don't change the result).
  - Rationale content.
- **`test_applications.py`** (13 tests):
  - Ranking puts 001–003 in the top 3 and 008–010 in the bottom 3.
  - Tie-break order across all rows (002 before 001 on experience), plus a pure tie-break test on experience then code.
  - The status filter keeps the overall rank.
  - **No N+1:** at most 2 SQL statements per ranking request (the auth lookup plus one joined query).
  - Ranking returns 403 for a candidate and 404 for an unknown job.
  - The job admin view is recruiter only.
  - Application detail includes the evidence (SQL inferred from MySQL).
  - Application detail returns 404 and 403 where expected.
  - PATCH sets `updated_by_name` and a UTC `Z` timestamp.
  - An invalid status returns 422; a candidate gets 403; an unknown application gets 404.

**Browser check** (real Chrome, both servers running) confirmed:

- Metrics before: 10 / 6 / 0 / 10.
- Selecting row 3 shows Rohan Mehta with the rationale, 2 project tags and 7 skills-list tags, and the L2 button is disabled.
- Saving Shortlisted shows the toast, and the metrics change to Shortlisted 1 / Pending 9.
- Filtering to Shortlisted shows just that row and clears the selection.

The development database was reseeded afterwards, so every status starts at New.

## 9. Deviations and reasons

1. **`pytest`, `unittest`, `junit` and `aws lambda` moved from aliases to implications.** They are tools that *imply* a skill, not spellings of it. The UI now shows "inferred from JUnit" instead of hiding the step.
2. **Extra config files:**
   - `fit_labels.json`, because the spec requires the thresholds to live in config.
   - `skill_display_names.json` plus `level_names`, so the UI says "REST API" and "Bachelor's" without anything hardcoded.
3. **`app/labels.py`:** a small shared helper, which avoids an import loop between the schemas and scoring.
4. **`UTCDateTime` column type:** fixes the L0 time-zone issue, so "Last updated" times are correct UTC. The database schema doesn't change.
5. **Ranking filter:** ranks are computed before filtering, and `status` can be repeated. The UI fetches the ranking once, with caching, and filters on the client, so the summary metrics always cover all applicants.
6. **Invalid weights return 409** with a plain message rather than a 500.
7. **The breakdown uses `st.table`** instead of `st.dataframe`, because the grid cut off the "Why" text.
8. **No selectbox fallback for row selection.** The pinned Streamlit 1.68 supports row selection, so a fallback would be dead code.
9. **One joined query (`joinedload`)** rather than `selectinload`, which would issue three queries.
10. **Skill and missing-skill items carry both a canonical `skill` and a display `label`.** The rationale is a single string.
11. **Project descriptions are matched against a skill's aliases too.** For example, "REST endpoints" counts as REST API. Inference sources are the listed skills and project tech lists, not free text.
12. **The table selection resets whenever the set of visible rows changes**, so a saved selection can never point at a different candidate.

## 10. Known issues and to-dos for L2

**Known issues:**

- **Fit labels are generous.** See section 6; this is a config decision for you.
- **Short aliases can match ordinary words in descriptions.** "rest" in "the rest of the team" would count as REST API. Only the job's own skills and their aliases are searched, which limits this, but "rest" is the risky one. Consider dropping it from description matching.
- **Every evidence type gets full credit** (per spec). The evidence tags let the recruiter judge for themselves.
- **No status history.** `updated_by` and `updated_at` hold only the latest change, with no audit trail.
- **Scores are computed per request**, which is fine for dozens of applicants. There is no pagination.
- **Carried over from L0:** refreshing the page logs you out; SQLite on Render's free tier resets data on restart; frontend checks are ad-hoc Playwright scripts, not committed tests.

**To-dos for L2:**

1. **`services/ai.py` (Gemini, with fallbacks):**
   - Generate 3 interview questions per candidate from the `ScoreResult`, especially the missing skills. Cache them in `Application.interview_questions` and enable the placeholder button.
   - Optionally reword the rationale, using only facts from the `ScoreResult`. The current template is the fallback.
   - Parse resume PDFs into the candidate fields (`skills`, `projects`, `education`, `years_experience`).
2. **Candidate portal:**
   - Browse active jobs.
   - Apply with a form or a PDF.
   - "My applications" showing status only.
   - New candidate-only endpoints, e.g. `POST /applications` and `GET /me/applications`, which must never return scores, ranks or other applicants. Add tests for this.
3. **Keep scoring AI-free.** Resume parsing feeds the same deterministic engine, and no AI output changes a score.
