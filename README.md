# AI Recruitment Copilot

A small applicant-tracking prototype:
- **Recruiters** see applicants ranked against a job with a transparent, rule-based match score. Every point is explained.
- **Candidates** create a profile, apply for jobs and follow their application status.
- **AI** (Google Gemini) only drafts interview questions and pre-fills profiles from resumes. Both have a non-AI fallback.

**Recruiters make every hiring decision.**

> All people, companies and data in this project are fictional.

## Features

**Recruiter / Admin**
- **Candidate Review:** pick a job and see applicants ranked by match score, with a fit label (Strong / Moderate / Low).
  - Each candidate shows a points breakdown, matched skills with evidence ("in project …", "inferred from … · half credit"), missing skills and a plain-English rationale.
  - Record a decision: New, Shortlisted, Hold or Rejected.
- **Compare candidates:** 2–3 applicants side by side, with the best value in each row highlighted.
- **Download shortlist (CSV):** ranked candidates with the chosen statuses (default Shortlisted).
- **Interview questions:** 3 suggested questions per candidate, aimed at their gaps and projects. Cached; can be regenerated.
- **Add Candidate:** from a resume PDF (autofill) or typed in.
- **Manage Jobs:**
  - Create and edit jobs: skills, minimum experience, education level, and scoring weights with a live "Total: X / 100" check.
  - Close a job to hide it from candidates; reopen it later.

**Candidate / Self-service**
- Create an account and build a profile, optionally autofilled from a resume PDF.
- Browse open positions and apply in one click.
- Track applications in friendly words ("Under review", "Shortlisted 🎉"). Candidates never see scores, ranks or other applicants.

## Screenshots

| Candidate Review | Compare candidates | Manage Jobs | Candidate portal |
|---|---|---|---|
| _screenshot placeholder_ | _screenshot placeholder_ | _screenshot placeholder_ | _screenshot placeholder_ |

<!-- Add images to docs/screenshots/ and replace the placeholders, e.g. ![Candidate Review](docs/screenshots/review.png) -->

## Live demo

| | URL |
|---|---|
| Frontend (Streamlit Community Cloud) | _coming in Level 4_ |
| Backend API docs (Render) | _coming in Level 4_ |

## Tech stack

| Layer | Choice |
|---|---|
| Frontend | Streamlit 1.68, requests, pandas |
| Backend | FastAPI, Pydantic v2, pydantic-settings, PyJWT, bcrypt |
| Data | SQLAlchemy 2 + SQLite |
| AI (optional) | Google Gemini via `google-genai` (default model `gemini-3.5-flash-lite`) |
| Resumes | pypdf (reading); reportlab (dev only, makes the sample PDF) |
| Tests | pytest + FastAPI TestClient (no network calls) |

## Architecture

```
 ┌──────────────────────┐   HTTPS + JWT   ┌──────────────────────────────┐  SQLAlchemy  ┌──────────┐
 │  Streamlit frontend  │ ──────────────▶ │  FastAPI backend             │ ───────────▶ │  SQLite  │
 │  frontend/           │   JSON / CSV    │  backend/app                 │              └──────────┘
 │  • recruiter pages   │ ◀────────────── │  • routers (auth, jobs, me…) │
 │  • candidate pages   │                 │  • services/scoring.py (rules, no AI)
 └──────────────────────┘                 │  • services/ai.py ──────────────────▶ Google Gemini (optional)
                                          │  • config/*.json (weights, skills, labels)
                                          └──────────────────────────────┘
```

- The frontend never touches the database; it only calls the API.
- All settings come from environment variables (see [.env.example](.env.example)).
- All scoring rules come from `backend/config/*.json`.

## Local setup

Requires Python 3.11+ (developed on 3.13).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt -r frontend/requirements.txt

cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"   # paste into JWT_SECRET in .env
# optional: set GEMINI_API_KEY in .env to turn on the AI features
```

Run each in its own terminal, with the venv active:

```bash
cd backend && uvicorn app.main:app --reload --port 8000    # API on :8000, docs at /docs
cd frontend && streamlit run app.py                        # app on :8501
```

- On first start the backend creates the tables and loads the demo data, but only if the database is empty.
- To start over, delete `backend/recruitment.db` and restart the backend.

Run the tests (they use a throwaway database and never call the AI):

```bash
cd backend && pytest
```

## Demo logins

| Role | Email | Password |
|---|---|---|
| Recruiter | recruiter@acevector.demo | Recruiter@123 |
| Candidate | candidate1@demo.com | Candidate@123 |
| Candidate | candidate2@demo.com | Candidate@123 |

The login page also lists these. Turn that off with `SHOW_DEMO_CREDENTIALS=false`.

**Sample resume:** [`sample_data/sample_resume.pdf`](sample_data/sample_resume.pdf) (fictional) for trying autofill. To regenerate it: `pip install -r backend/requirements-dev.txt && python sample_data/make_sample_resume.py`.

## Configuration

**Environment variables**

| Variable | Used by | Purpose |
|---|---|---|
| `JWT_SECRET` (required) | backend | Signs login tokens (32+ characters) |
| `JWT_EXPIRE_MINUTES` | backend | Login lifetime (default 480) |
| `DATABASE_URL` | backend | Defaults to `sqlite:///backend/recruitment.db` |
| `CORS_ORIGINS` | backend | Comma-separated browser origins |
| `SEED_ON_STARTUP` | backend | Load demo data when the database is empty (default true) |
| `SHOW_DEMO_CREDENTIALS` | backend | Show demo logins on the login page (default true) |
| `GEMINI_API_KEY` | backend | Optional. Without it, AI features use their fallbacks |
| `GEMINI_MODEL` | backend | Default `gemini-3.5-flash-lite` |
| `AI_TIMEOUT_SECONDS` | backend | Total time allowed per AI call (default 20) |
| `RESUME_MAX_MB` | backend | Largest resume upload (default 5) |
| `API_BASE_URL` | frontend | Backend address (environment variable or Streamlit secrets) |

**Scoring rules** (`backend/config/`; see [SCORING.md](SCORING.md))

| File | What it controls |
|---|---|
| `default_weights.json` | Points per criterion for new jobs (must add up to 100) |
| `skill_aliases.json` | Other spellings → one skill (`Postgres` → `postgresql`) |
| `skill_implications.json` | Skills that suggest others (`MySQL` → `SQL`), for half credit |
| `evidence_credit.json` | Credit per kind of evidence (listed 1.0, project 1.0, inferred 0.5) |
| `text_matching.json` | Short or ambiguous aliases never matched in project descriptions |
| `education_levels.json` | Education levels, their names, and degree-name mappings |
| `fit_labels.json` | Score thresholds: Strong ≥ 80, Moderate ≥ 50 |
| `skill_display_names.json` | How skills are written on screen (`rest api` → `REST API`) |
| `status_messages.json` | The sentence a candidate sees for each status |

## Guardrails

- **People decide.** The score is a decision-support signal; every status change is made and recorded by a recruiter.
- **Scoring has no AI in it.** It is rule-based, deterministic and explained point by point ([SCORING.md](SCORING.md)).
- **Fairness.** Name, email, location and gender are never scoring inputs. The scorer's input model has no such fields.
- **Limited, checked AI.**
  - AI only suggests interview questions and pre-fills profiles. Its output is validated, and anything invalid falls back to a non-AI version.
  - The UI says which source was used ([AI_USAGE.md](AI_USAGE.md)).
  - Questions are sent no name, email or location.
- **Candidate privacy.**
  - Candidates see only their own profile and application status: never scores, ranks, questions or other applicants.
  - Role checks on every endpoint (401 / 403).
- **Demo data only.** Upload fictional resumes only: with an AI key set, resume text is sent to Google for extraction.
- **No secrets in code.** Everything comes from the environment; `.env` is git-ignored.
