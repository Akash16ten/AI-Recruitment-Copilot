# Level 2 Report: AI Features, Candidate Portal and Add Candidate

## 1. Summary

- **Scoring tweaks (config only):**
  - Inferred evidence now earns half credit.
  - The Strong threshold is now 80.
  - Short or ambiguous aliases (such as "rest") are no longer matched in project descriptions.
  - Job 1 ordering still holds: 001–003 top 3, 008–010 bottom 3.
- **AI service** (`services/ai.py`, Google Gemini via `google-genai`):
  - Interview questions and resume parsing, each with a deterministic fallback and a recorded source (`ai` or `template`).
  - Never used for scoring, ranking or status.
- **Candidate portal:**
  - Sign up, a profile with resume autofill, open positions with Apply, and My Applications with friendly status words.
  - Candidate endpoints never return scores, fit labels, ranks, questions or other people's data. Tests check this.
- **Recruiter:**
  - A new "Add Candidate" page (from a resume or entered by hand).
  - An interview-questions panel in Candidate Review.
  - Evidence tags now show partial credit.
  - Sidebar navigation: Candidate Review | Add Candidate.
- **Tests:** 98/98 pass, with no network calls.
- **Browser check:** the full cross-role flow passed in Chrome with the real Gemini API (section 6). The dev database was reset to seed state afterwards.

## 2. New and changed files

| File | Status | Purpose |
|---|---|---|
| `backend/app/services/ai.py` | new | Gemini provider (`generate_json`), validated AI with fallback, interview questions, resume extraction |
| `backend/app/services/resume.py` | new | PDF text extraction (pypdf) and keyword fallback parser (email, skills, years) |
| `backend/app/services/candidates.py` | new | Sequential candidate codes, email check, profile apply, completeness check |
| `backend/app/routers/me.py` | new | Candidate portal: `/me/profile`, `/me/jobs`, `/me/applications` |
| `backend/app/routers/resume.py` | new | `POST /resume/parse` |
| `backend/app/routers/applications.py` | changed | `POST /applications/{id}/questions`; detail now includes cached questions |
| `backend/app/routers/candidates.py` | changed | `POST /candidates` (recruiter add) |
| `backend/app/routers/auth.py` | changed | `POST /auth/register` (always creates a candidate) |
| `backend/app/services/scoring.py` | changed | Evidence credit, description-match blocklist, partial-credit wording |
| `backend/app/schemas.py` | changed | Question, resume, profile, register and portal schemas; `SkillMatch.credit` |
| `backend/app/config.py` | changed | `GEMINI_MODEL`, `AI_TIMEOUT_SECONDS`, `RESUME_MAX_MB` |
| `backend/app/models.py` | changed | `interview_questions` type hint (dict cache); no schema change |
| `backend/app/main.py` | changed | Registers the `resume` and `me` routers |
| `backend/config/evidence_credit.json` | new | skills 1.0, project 1.0, inferred 0.5 |
| `backend/config/text_matching.json` | new | `description_match_blocklist` and `max_blocked_alias_length: 3` |
| `backend/config/status_messages.json` | new | The sentence a candidate sees for each status |
| `backend/config/fit_labels.json` | changed | Strong ≥ 80, Moderate ≥ 50, Low below that |
| `backend/requirements.txt` | changed | Added `google-genai`, `pypdf`, `python-multipart` (pinned) |
| `backend/requirements-dev.txt` | new | `reportlab`, used only to generate the sample PDF |
| `backend/tests/test_ai.py`, `test_resume.py`, `test_portal.py`, `test_add_candidate.py` | new | 11 + 7 + 8 + 3 tests |
| `backend/tests/test_scoring.py` | changed | Credit, blocklist and threshold tests (46 total) |
| `backend/tests/conftest.py` | changed | AI key forced off; fresh seeded database per test module; sample PDF fixture |
| `sample_data/make_sample_resume.py`, `sample_data/sample_resume.pdf` | new | Fictional resume (Neha Kulkarni) for demos |
| `frontend/app.py` | changed | "New here? Create an account" tab; navigation per role (recruiter 2 pages, candidate 3) |
| `frontend/profile_form.py` | new | Shared profile editor and resume autofill (used by My Profile and Add Candidate) |
| `frontend/labels.py` | new | Candidate-facing status words: New → "Under review", and so on |
| `frontend/pages/candidate_jobs.py`, `candidate_profile.py`, `candidate_applications.py` | new | Open Positions, My Profile, My Applications |
| `frontend/pages/recruiter_add_candidate.py` | new | Add Candidate |
| `frontend/pages/recruiter_home.py` | changed | Interview-questions panel, partial-credit tags, preselects the job after Add Candidate |
| `frontend/pages/candidate_home.py` | removed | The L0 placeholder |
| `frontend/api_client.py` | changed | Register, profile, jobs, apply, applications, resume parse, questions, create candidate |
| `frontend/.streamlit/config.toml` | changed | `maxUploadSize = 5` |
| `.env.example`, `README.md` | changed | New environment variables; a "Where AI is used" section |

## 3. Scoring changes and new rankings

### What changed

- **Evidence credit:** each matched skill now carries a `credit` from `evidence_credit.json`. Required and preferred raw scores are `Σ credit / total`.
  - Partial credit shows in the breakdown ("Partial credit: Unit testing inferred from JUnit (half credit).").
  - It also shows in the rationale and in the UI tag ("inferred from JUnit · half credit").
- **Thresholds:** Strong is now ≥ 80; Moderate is still ≥ 50.
- **Description blocklist:**
  - An alias is never matched in free-text project descriptions if it is in `description_match_blocklist` (`rest`, `node`, `stats`, `mongo`) or is 3 characters or shorter (e.g. `js`, `py`, `ts`).
  - Such aliases still match in skills lists and project tech lists.
  - Canonical skills such as `sql`, `aws` and `git` are never blocked.
  - The resume keyword parser applies the same rule.

### Job 1: Backend Engineer (Python)

| Rank | Code | Name | Score | Fit | Change from L1 |
|---|---|---|---|---|---|
| 1 | CAND-002 | Priya Nair | 100.0 | Strong | none |
| 2 | CAND-001 | Aarav Sharma | 100.0 | Strong | none |
| 3 | CAND-003 | Rohan Mehta | 96.0 | Strong | none |
| 4 | CAND-006 | Ananya Iyer | 84.0 | Strong | 86 → 84 (Unit testing inferred from JUnit, now half credit) |
| 5 | CAND-004 | Sneha Reddy | 78.0 | Moderate | Strong → Moderate (threshold 80) |
| 6 | CAND-005 | Vikram Singh | 74.0 | Moderate | 79 → 74. "REST endpoints" no longer matches, so REST API is only inferred from FastAPI (half credit) |
| 7 | CAND-007 | Karthik Menon | 74.0 | Moderate | Ties with CAND-005 on score; CAND-005 wins on matched required (5 vs 4) |
| 8 | CAND-010 | Meera Joshi | 50.0 | Moderate | none |
| 9 | CAND-009 | Arjun Patel | 45.0 | Low | none ("REST APIs" is a long alias and still matches) |
| 10 | CAND-008 | Ishita Banerjee | 25.0 | Low | 30 → 25 (SQL inferred from MySQL, now half credit) |

### Job 2: Data Analyst

| Rank | Code | Name | Score | Fit |
|---|---|---|---|---|
| 1 | CAND-010 | Meera Joshi | 100.0 | Strong |
| 2 | CAND-004 | Sneha Reddy | 65.0 | Moderate |
| 3 | CAND-005 | Vikram Singh | 60.0 | Moderate |
| 4 | CAND-008 | Ishita Banerjee | 25.0 | Low |

### Labels compared with the L0 intent

- Strong (001–003) and partial (004, 005, 007) now match.
- **Two candidates still differ:**
  - CAND-006 is Strong at 84: she has 4/5 required plus a full experience and education base.
  - CAND-010 is Moderate at exactly 50.

## 4. Where AI is used, and where it isn't

| Feature | Input sent to Gemini | Output | Fallback (`source="template"`) | Guardrails |
|---|---|---|---|---|
| **Interview questions** (`POST /applications/{id}/questions`, recruiter) | Job title, description (first 2,000 chars) and required/preferred skills. Candidate's years, degree, skills and projects. Score facts: matched skills with evidence and credit, missing skills. **No name, email or location.** | Exactly 3 items of `{question, focus_skill, why_asked}`, validated with Pydantic plus a count check | Q1: the first missing required skill, else the weakest area (lowest credit, project-only, or a missing preferred skill). Q2: a named project, preferring one that is cited as evidence. Q3: a role scenario built from the job title and its top 2 required skills | The prompt says: use only the given facts; don't invent experience; job-related only; never ask about protected or personal attributes. Results are cached on the application, and the UI says "AI-generated suggestions, review before use" |
| **Resume parsing** (`POST /resume/parse`, any logged-in user) | Text extracted from the PDF (first 15,000 chars) | A `ResumeDraft` (name, email, location, years, education, skills, projects), validated | Regex and keywords: email by regex; skills matched on word boundaries against job skills, aliases and implication sources (blocklist applied); years from "X years (of) experience". The other fields are left blank | The prompt says: extract only, never guess, leave fields empty if not stated. **Nothing is saved;** a person reviews and edits the draft first. The UI says "Autofilled by AI — please check everything" or "Autofilled from keywords" |

### Provider

- `generate_json(prompt, schema)` is the only Gemini-specific function, so the provider can be swapped.
- Gemini is asked for JSON (`response_mime_type` plus `response_schema`).
- Timeout: `AI_TIMEOUT_SECONDS` (20) in total, split across 2 attempts. The single retry covers transient 429/5xx errors.
- **Any failure falls back:** no key, timeout, API error, invalid JSON, wrong shape, or the wrong number of questions.

### Where AI is NOT used

- Scoring, evidence, ranking, fit labels and application status.
- Anything a candidate sees about their application.

These are all rule-based or recruiter decisions, and the module docstring in `ai.py` says so.

### Verified live

With the key in `.env`, both features returned `source: "ai"` in about 1.5–2 seconds each. A transient `503 UNAVAILABLE` from Gemini also occurred during testing; the fallback was used and the UI showed "Autofilled from keywords", as designed.

## 5. New endpoints

| Method | Path | Who | Request | Response |
|---|---|---|---|---|
| POST | `/auth/register` | Public | `{email, password (8–72), full_name}`; any `role` field is ignored | 201 `{access_token, token_type, user}` (role is always `candidate`); 409 if the email exists; 422 for invalid input |
| POST | `/resume/parse` | Logged in | multipart `file` (PDF, up to `RESUME_MAX_MB`) | `{draft: ResumeDraft, raw_text, source}`; 415 not a PDF; 413 too large; 422 no readable text ("We couldn't read text from this PDF. Please fill the form manually.") |
| POST | `/applications/{id}/questions?regenerate=false` | Recruiter | none | `{application_id, questions[3]: {question, focus_skill, why_asked}, source, generated_at, cached}`; 403 / 404 |
| POST | `/candidates` | Recruiter | `{name, email, location, years_experience, education{degree required}, skills (≥1), projects, resume_text?, job_id?}` | 201 `{candidate, application_id}`. Codes run in sequence (CAND-011, CAND-012, …). 409 duplicate email; 404 unknown job; 422 invalid |
| GET | `/me/profile` | Candidate | none | `{candidate_code, name, email, location, years_experience, education, skills, projects, is_complete, missing_fields}`; 404 before the first save |
| PUT | `/me/profile` | Candidate | `{name, location, years_experience, education, skills, projects, resume_text?}` | The same as GET. The first save creates the profile, linked to the login; the email always comes from the login |
| GET | `/me/jobs` | Candidate | none | Active jobs, each with `already_applied` and `skill_labels` |
| POST | `/me/applications` | Candidate | `{job_id}` | 201 `{application_id, job_id, job_title, applied_at, status, status_message}`; 400 no or incomplete profile; 404 inactive or unknown job; 409 already applied |
| GET | `/me/applications` | Candidate | none | A list of the above, newest first |

`GET /applications/{id}` (recruiter only) now also returns `interview_questions` (`{questions, source, generated_at}` or null).

## 6. UI walkthroughs

### Candidate

1. **Sign up.** On the login page, open the "New here? Create an account" tab and enter name, email, password and the password again. The account is created, you're signed in, and you land on **Open Positions**. The sidebar has Open Positions | My Profile | My Applications.
2. **Apply before having a profile.** A friendly warning, "Please create your profile before applying.", appears with a **Go to My Profile** link.
3. **Fill in My Profile:**
   - Under **Quick start**, upload a PDF and click **Fill the form from this resume**.
   - Every field is prefilled with a notice, "Autofilled by AI — please check everything before saving." (or "Autofilled from keywords…" as the fallback).
   - The fields are: name, email (locked to your login), city, years of experience, degree / field / institution / year, skills (comma-separated), and projects as small repeatable forms with Add and Remove.
   - Click **Save profile**: "Profile saved. You can now apply for jobs." If something's missing, you see "To apply, please also add: degree."
4. **Apply.** On **Open Positions**, each job card shows title, department and location, a short description, must-have skill chips, minimum experience and an expandable full description. Clicking **Apply** shows the toast "Application sent… Good luck!" and the button becomes **Applied ✓**.
5. **Track.** **My Applications** shows one card per application: job, date applied, a status badge ("Under review", "Shortlisted 🎉", "On hold" or "Not selected this time") and a one-line message. No scores appear anywhere; the browser check found no text matching "score", "Strong" or "Moderate".

### Recruiter

1. **Candidate Review (L1 flow).**
   - Evidence tags now show credit, e.g. "inferred from FastAPI · half credit" (orange tag).
   - The new **Interview questions** panel has a **Generate interview questions** button, which shows a spinner, then 3 numbered cards with "Focus: … · Why asked: …".
   - The caption reads "AI-generated suggestions, review before use." (or "Generated from template (AI unavailable)…"), followed by **Regenerate** and a **Copy all** text box.
2. **Add Candidate** (sidebar):
   - A "Use fictional/demo data only" warning.
   - Choose the job, then **Upload resume (PDF)** or **Enter manually**.
   - Review the prefilled form; the email can be edited.
   - **Save candidate** shows "Neha Kulkarni (demo copy) (CAND-012) was added and applied to Backend Engineer (Python) with status New."
   - **View in Candidate Review** opens Candidate Review with that job selected and the new candidate ranked.

### Browser check (real Chrome, live Gemini), all passed

1. The candidate registers, and applying is blocked with a link to My Profile.
2. AI autofill from `sample_resume.pdf` fills name "Neha Kulkarni", degree B.Tech, 2 projects and 9 skills; saved.
3. The candidate applies (Applied ✓) and My Applications shows "Under review".
4. As the recruiter: 11 applicants, Neha ranked **#4 at 87.0** (Strong). Questions are generated (AI), and she is shortlisted.
5. As the candidate again: My Applications shows "Shortlisted 🎉".
6. The recruiter adds CAND-012 from the resume; Candidate Review shows 12 applicants.
7. The fallback path was also seen live during a Gemini 503: "Autofilled from keywords", the profile was flagged as missing a degree, and applying was correctly blocked.

## 7. Sample questions: CAND-005 (Vikram Singh), Job 1

**Source: `ai`** (gemini-3.5-flash-lite, generated live):

1. "Can you describe your experience implementing REST APIs, specifically how you structure endpoints and handle request validation in Python?"
   - *Focus:* REST API
   - *Why asked:* REST API was inferred with partial credit of 0.5 from FastAPI.
2. "In your project URL Shortener Rewrite, how did you utilize Redis for hit counters alongside your FastAPI implementation?"
   - *Focus:* FastAPI
   - *Why asked:* FastAPI was only seen in the URL Shortener Rewrite project.
3. "How do you approach designing schemas and writing efficient queries when working with relational databases for high-traffic backend services?"
   - *Focus:* SQL
   - *Why asked:* SQL is a required skill for designing database models in the backend role.

For comparison, the **template** fallback for the same candidate gives:

1. "Tell us about hands-on work you've done with REST API…" (REST API was only inferred from FastAPI)
2. "In your project 'URL Shortener Rewrite', what was your own role? …" (checks depth behind that project)
3. "Imagine you've just joined as Backend Engineer (Python)…" (role scenario)

## 8. Test results

`cd backend && pytest` → **98 passed in 8.5s** (no network calls)

| File | Tests | Covers |
|---|---|---|
| `test_scoring.py` | 46 | L1 cases, plus: inferred evidence gets half credit (45/50 points, wording in the explanation and rationale); project and listed evidence get full credit; blocklist ("rest of the team", "REST endpoints", "Node" in prose don't match, but REST and Node still match in skills and tech lists); new thresholds (80 Strong, 79.9 and 75 Moderate) |
| `test_ai.py` | 11 | Provider raises without a key. No key gives 3 template questions (Q1 targets the missing FastAPI, Q2 names a project, Q3 names the role). Weakest-area Q1 for CAND-005. Cache hit, then regenerate replaces it and the detail shows the new set. A mocked valid provider gives `source=ai`, the prompt contains the guardrails, and the name and city are absent. Bad output falls back to the template: JSON error, timeout, wrong shape, 2 questions, empty strings. 403 / 404 |
| `test_resume.py` | 7 | The sample PDF parses with the keyword fallback (email, 3 years, skills found, name left blank). The recruiter can parse and nothing is saved. Mocked AI gives `source=ai`. Non-PDF returns 415; over 5 MB returns 413; a blank PDF returns 422 with the friendly message; not logged in returns 401 |
| `test_portal.py` | 8 | Registration ignores a requested `role`; duplicate (case-insensitive), weak and invalid input rejected. Profile create (CAND-011, email from the login), read and update. Incomplete profile returns 400. Apply returns 201 New, then 409, then 404 for an unknown job, and `already_applied` flips. **No score, rank, fit, question, breakdown or weights keys anywhere** in `/me/*`, even after the recruiter generated questions and changed the status. A candidate gets 403 on 7 recruiter endpoints; a recruiter gets 403 on `/me/*` |
| `test_add_candidate.py` | 3 | Create with a job gives CAND-011, the application appears in the ranking (Strong, 11 rows); without a job gives CAND-012 with no application; 409 duplicate, 422 for no skills, a blank degree or a bad email, 404 for an unknown job, 403 for a candidate |
| `test_applications.py`, `test_auth.py` | 13 + 10 | Unchanged from L1 and L0, all passing. The ordering checks (001–003 top, 008–010 bottom) still pass |

## 9. Deviations

1. **Default model `gemini-3.5-flash-lite`, not `gemini-2.5-flash`:**
   - For this key, `gemini-2.5-flash` returns 404 ("no longer available to new users").
   - `gemini-3.5-flash` worked but took 22–90 seconds, over the 20-second limit.
   - Flash-lite answers in about 2 seconds and is the model Google's error message recommends.
   - It can be changed with `GEMINI_MODEL`.
2. **One retry inside the 20-second budget** (2 × 10 s), after a live `503 high demand` error.
3. **Extra modules:** `services/resume.py` (non-AI parsing), `services/candidates.py`, and routers `me.py` and `resume.py`. This keeps `ai.py` focused on AI.
4. **New config files** `text_matching.json` and `status_messages.json`. The ≤ 3-character rule applies only to aliases, so canonical skills like SQL, AWS and Git still match in prose.
5. **Registration returns a token** (201), so new candidates are signed in straight away.
6. **Saving an incomplete profile is allowed**; completeness is checked when applying (400). `GET /me/profile` returns 404 before the first save. The profile response includes `is_complete` and `missing_fields`.
7. **The candidate's email is always their login email.** If a recruiter already added a profile with that email, saving returns 409; registering does not take over an existing profile.
8. **PDFs are checked by their contents**, not by filename or content type. Raw resume text is kept in `candidates.resume_text` when the profile is saved.
9. **Interview-question prompts leave out name, email and location** (data minimisation). Resume parsing necessarily sends the whole resume text.
10. **Additions:** `skill_labels` on `/me/jobs`; `interview_questions` in the recruiter's application detail.
11. **Tests reset the database per module**, so tests that change data can't affect the ranking assertions in other modules.
12. **The L0 candidate placeholder page was removed** and replaced by 3 pages, plus shared `profile_form.py` and `labels.py`.
13. **Streamlit's upload limit is set to 5 MB** to match the backend.

## 10. Known issues and to-dos

**Known issues:**

- **Gemini reliability:** 503 errors happen at busy times. The fallback works and the UI says which source was used, but output quality varies between runs. Q1 sometimes picks a missing *preferred* skill instead of a half-credit *required* one (allowed by the prompt's "weakest area" rule). `focus_skill` is occasionally a project name.
- **Resume privacy:** when a key is set, resume text goes to Google, so use fictional resumes only. Add Candidate warns about this; My Profile does not yet.
- **Scores follow profile edits:** a candidate who edits their profile after applying changes the score the recruiter sees, because scores are computed live. Cached questions are not refreshed when the profile changes.
- **Missing account features:** no email verification, password reset, application withdrawal or rate limiting on registration.
- **Carried over:** refreshing logs you out; SQLite on Render's free tier resets data; frontend checks are ad-hoc Playwright scripts, not committed tests.

**L3 to-dos (stretch):**

1. **Compare candidates side by side:** 2–3 applications showing score breakdown, evidence and missing skills.
2. **Shortlist CSV export** (code, name, score, fit, status, matched/missing skills); recruiter only.
3. **Job management:** create and edit jobs (skills, minimum years, education, weights validated with `resolve_weights`, active toggle).
4. **Docs:** a README refresh, `SCORING.md` (formula, evidence, credit, config), and an AI-use note (from section 4).
5. **UI polish:**
   - A privacy note on My Profile.
   - Clear cached questions when the profile changes.
   - Empty states, and better mobile layout.
   - Steer Q1 towards partial-credit required skills.

**L4 to-dos (deploy):**

1. **Backend on Render:**
   - Root directory `backend/`; build `pip install -r requirements.txt`; start `uvicorn app.main:app --host 0.0.0.0 --port $PORT`; health check `/health`.
   - Environment: `JWT_SECRET`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `CORS_ORIGINS`, `SEED_ON_STARTUP=true`.
   - Use a persistent disk or Postgres `DATABASE_URL` if data must survive restarts.
2. **Frontend on Streamlit Community Cloud:**
   - Main file `frontend/app.py`, requirements in `frontend/requirements.txt`.
   - Set `API_BASE_URL` in the app's secrets.
   - Pin the Python version.
   - The 30-second client timeout covers Render cold starts.
3. **Smoke test after deploy:** both demo logins, a resume upload, and question generation.
