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

- **Offer letters (Level 5):** for a shortlisted candidate, fill in the terms, preview and edit the letter (from a template, no AI), download it as a PDF, then send it. Withdraw if needed.
- **Pre-onboarding checklist:** created automatically when an offer is accepted (documents, forms, policies, IT setup). Review uploads, verify them or request changes; add custom tasks or ask AI for up to 3 role-specific ideas.
- **First days plan:** buddy, Day-1 schedule and a 30-60-90 day plan (AI draft or template, always edited before saving). **Mark as joined** sets the status to Hired.
- **Onboarding Tracker:** offers sent, accepted and declined, acceptance rate, joining this month, documents to review, overdue tasks; one row per offer with pre-onboarding progress. Click a row to open the candidate.
- **Notifications and History:** a 🔔 bell in the sidebar (each user sees only their own) and a History tab with every change, newest first.

**Candidate / Self-service**
- Create an account and build a profile, optionally autofilled from a resume PDF.
- Browse open positions and apply in one click.
- Track applications in friendly words ("Under review", "Shortlisted 🎉"). Candidates never see scores, ranks or other applicants.
- **My Offer:** read the letter, download the PDF, accept or decline (with a reason) before the respond-by date.
- **My Onboarding:** days to go, progress, tasks by category (upload fictional documents, fill short forms, acknowledge policies), and "Your first days" (manager, buddy, Day-1 schedule, 30-60-90 plan).

**Hiring flow**

```
Applied (New) → Shortlisted → Offer drafted → Offer sent (Offered)
   → candidate accepts → checklist + first-days plan created
      → candidate submits tasks ⇄ HR verifies / requests changes
      → HR saves the 30-60-90 plan → Mark as joined → Hired
   → or candidate declines → Offer Declined
```

## Screenshots

| Candidate Review | Compare candidates | Manage Jobs | Candidate portal |
|---|---|---|---|
| _screenshot placeholder_ | _screenshot placeholder_ | _screenshot placeholder_ | _screenshot placeholder_ |

<!-- Add images to docs/screenshots/ and replace the placeholders, e.g. ![Candidate Review](docs/screenshots/review.png) -->

## Live demo

| | URL |
|---|---|
| App (Streamlit Community Cloud) | https://acevector-recruitment-copilot.streamlit.app |
| API docs (Render) | https://ai-recruitment-copilot-api-zuuj.onrender.com/docs |

**Demo logins** (fictional): recruiter `recruiter@acevector.demo` / `Recruiter@123` · candidate `candidate1@demo.com` / `Candidate@123`.

**Try this:**
- **As the recruiter:**
  - open **Onboarding Tracker** and click Sneha's row;
  - on the **Onboarding** tab, verify her address proof and draft a 30-60-90 plan;
  - mark her as joined.
- **As candidate1 (Sneha):** check **My Offer**, then **My Onboarding** (tasks and "Your first days"), and the 🔔 bell.

The live demo uses fictional data that resets whenever the server restarts, and the first visit after a quiet spell can take up to a minute (see [Deployment](#deployment)).

## Tech stack

| Layer | Choice |
|---|---|
| Frontend | Streamlit 1.68, requests, pandas |
| Backend | FastAPI, Pydantic v2, pydantic-settings, PyJWT, bcrypt |
| Data | SQLAlchemy 2 + SQLite |
| AI (optional) | Google Gemini via `google-genai` (default model `gemini-3.5-flash-lite`) |
| Documents | pypdf (reading resumes); reportlab (offer-letter PDFs and the sample resume) |
| Tests | pytest + FastAPI TestClient (no network calls) |

## Architecture

Diagrams (system, hire-to-Day-1 workflow, data model): [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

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

## Deployment

The backend runs on **Render** (free plan, from the [`render.yaml`](render.yaml) Blueprint). The frontend runs on **Streamlit Community Cloud**.

### 1. Backend on Render (Blueprint)

1. In Render: **New → Blueprint** → connect this GitHub repo. Render reads `render.yaml` and proposes one web service, `ai-recruitment-copilot-api`:
   - root `backend/`;
   - build `pip install -r requirements.txt`;
   - start `uvicorn app.main:app --host 0.0.0.0 --port $PORT`;
   - health check `/health`.
2. Fill in the two values marked "sync: false":
   - `GEMINI_API_KEY`: optional. Leave it empty to use the non-AI fallbacks.
   - `CORS_ORIGINS`: your Streamlit app URL, e.g. `https://<your-app>.streamlit.app`. It's optional, because Streamlit calls the API from its server.
3. **Apply.** When the deploy is live, open `https://<your-render-service>.onrender.com/health`; it should show `{"status":"ok"}`. API docs are at `/docs`.

| Variable | Value in `render.yaml` |
|---|---|
| `PYTHON_VERSION` | `3.13.3` |
| `JWT_SECRET` | generated by Render (`generateValue: true`) |
| `GEMINI_API_KEY` | set by you (secret; may be empty) |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` |
| `SEED_ON_STARTUP` | `true` |
| `SHOW_DEMO_CREDENTIALS` | `true` |
| `CORS_ORIGINS` | set by you (your Streamlit URL) |

### 2. Frontend on Streamlit Community Cloud

1. **Create app** → pick this repo, branch `main`, **main file path `frontend/app.py`**.
2. **Advanced settings:**
   - Python version **3.13**.
   - Secrets:
     ```toml
     API_BASE_URL = "https://<your-render-service>.onrender.com"
     ```
     See [`frontend/.streamlit/secrets.toml.example`](frontend/.streamlit/secrets.toml.example).
3. **Deploy.** Dependencies come from `frontend/requirements.txt`, and the theme and upload limit from the repo-root `.streamlit/config.toml`.
   - Keep that file identical to `frontend/.streamlit/config.toml`.

### Things to know

- **Cold start:** Render's free plan sleeps after about 15 minutes idle, and the first request can take up to a minute to wake it.
  - The login page pings `/health` in the background as soon as it opens, and shows "Connecting to server… (first load can take up to a minute)" while it waits.
  - All API calls allow 60 seconds.
- **Data resets (ephemeral SQLite):** the database is a SQLite file on Render's temporary disk, so it is **wiped on every deploy, restart or sleep**.
  - The fictional demo data is re-seeded automatically on startup (`SEED_ON_STARTUP=true`).
  - Accounts, candidates and jobs created in the live demo don't last.
  - For lasting data, attach a Render disk and set `DATABASE_URL=sqlite:////var/data/recruitment.db`.
- **Secrets:** never commit `.env` or any `secrets.toml`; both are git-ignored.

## Demo logins

| Role | Email | Password |
|---|---|---|
| Recruiter | recruiter@acevector.demo | Recruiter@123 |
| Candidate | candidate1@demo.com | Candidate@123 |
| Candidate | candidate2@demo.com | Candidate@123 |

The login page also lists these. Turn that off with `SHOW_DEMO_CREDENTIALS=false`.

**Sample resume:** [`sample_data/sample_resume.pdf`](sample_data/sample_resume.pdf) (fictional) for trying autofill. To regenerate it: `pip install -r backend/requirements.txt && python sample_data/make_sample_resume.py`.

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

**Offers and onboarding** (`backend/config/`)

| File | What it controls |
|---|---|
| `offer_settings.json` | Company name, default joining/expiry offsets, probation, PDF footer |
| `offer_letter_template.md` | The offer letter, with `{placeholders}` |
| `pre_onboarding_tasks.json` | The checklist created on acceptance (12 tasks, due dates relative to joining) |
| `role_task_suggestions.json` | Keyword-based task ideas used when AI is unavailable |
| `onboarding_plan_template.json` | Day-1 schedule, after-joining tasks and the fallback 30-60-90 plan |

`UPLOAD_DIR` (default `backend/uploads`, git-ignored) stores onboarding uploads; `UPLOAD_MAX_MB` (default 5) limits their size.

**Where AI is used**

| Feature | AI drafts | A person decides | Fallback |
|---|---|---|---|
| Interview questions | 3 questions | Recruiter reviews | Template questions |
| Resume autofill | Profile fields | User checks, then saves | Keyword parsing |
| Onboarding task ideas | Up to 3 tasks | Recruiter ticks which to add | `role_task_suggestions.json` |
| 30-60-90 day plan | 3–4 points per stage | Recruiter edits, then saves | `onboarding_plan_template.json` |
| Scoring, offers, CTC, status, hiring | **Never AI** | Rules and recruiters | — |

## Guardrails

- **People decide.** The score is a decision-support signal; every status change is made and recorded by a recruiter.
- **Scoring has no AI in it.** It is rule-based, deterministic and explained point by point ([SCORING.md](SCORING.md)).
- **Fairness.** Name, email, location and gender are never scoring inputs. The scorer's input model has no such fields.
- **Limited, checked AI.**
  - AI only drafts: interview questions, profiles, onboarding task ideas and 30-60-90 plans. Its output is validated, anything invalid falls back to a non-AI version, and a person reviews every draft. Offer terms, CTC, statuses and hiring decisions never use AI.
  - The UI says which source was used ([AI_USAGE.md](AI_USAGE.md)).
  - Questions are sent no name, email or location.
- **Candidate privacy.**
  - Candidates see only their own profile and application status: never scores, ranks, questions or other applicants.
  - Role checks on every endpoint (401 / 403).
- **Demo data only.** Upload fictional resumes only: with an AI key set, resume text is sent to Google for extraction.
- **Onboarding documents.** PDF/JPG/PNG only, checked by content (not file name), 5 MB max, visible only to recruiters. The forms never ask for bank or ID numbers. Use fictional sample documents only.
- **No secrets in code.** Everything comes from the environment; `.env` is git-ignored.
