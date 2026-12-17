# Level 0 Report: Foundation

## 1. Summary

The project is a layered monolith: Streamlit frontend → FastAPI REST API (JWT) → SQLAlchemy → SQLite.

- **Backend:**
  - Settings come from environment variables via pydantic-settings, and `.env` is optional.
  - Four tables (`users`, `jobs`, `candidates`, `applications`), with enums for role and status.
  - bcrypt passwords and JWT auth, with `require_role` returning 403 to the wrong role.
  - Endpoints for auth, jobs (any logged-in user) and candidates (recruiter only).
  - On startup the app creates the tables and seeds from `seed_data.json` only if the database is empty. A fresh deploy needs no manual steps.
- **Config as data:** skill aliases (38 entries), education levels plus degree mappings, and default scoring weights are JSON files, not code.
- **Seed:** 1 recruiter, 2 candidate logins, 2 job descriptions (176 and 175 words), and 10 fictional candidates spread across strong, partial and weak fit. There are 14 applications, all with status New.
- **Frontend:**
  - Login page with a "Demo credentials" box whose contents come from the API.
  - Routing by role to placeholder home pages, with Log out in the sidebar.
  - A role guard on every page.
  - A recruiter notice in the sidebar and at the bottom of the page.
  - Friendly error messages only. Stack traces are turned off in the Streamlit config.
- **Verified:**
  - 10/10 pytest tests pass.
  - Real-browser checks (Playwright + Chrome against the running servers) passed: both logins, wrong-password message, logout, a candidate opening the recruiter URL, and a logged-out visitor opening a protected URL.
  - Re-seeding is idempotent: a second run does nothing.

## 2. Folder tree

```
ai-recruitment-copilot/
├── .env.example
├── .gitignore
├── README.md
├── LEVEL_0_REPORT.md
├── backend/
│   ├── pytest.ini
│   ├── requirements.txt
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── database.py
│   │   ├── models.py
│   │   ├── schemas.py
│   │   ├── auth.py
│   │   ├── routers/{__init__,auth,jobs,candidates}.py
│   │   └── services/__init__.py
│   ├── config/
│   │   ├── skill_aliases.json
│   │   ├── education_levels.json
│   │   └── default_weights.json
│   ├── seed/
│   │   ├── __init__.py
│   │   ├── seed.py
│   │   └── seed_data.json
│   └── tests/
│       ├── __init__.py
│       ├── conftest.py
│       └── test_auth.py
└── frontend/
    ├── .streamlit/config.toml
    ├── requirements.txt
    ├── app.py
    ├── api_client.py
    ├── session_utils.py
    └── pages/
        ├── recruiter_home.py
        └── candidate_home.py
```

These local files are gitignored: `.env` (with a generated JWT secret), `.venv/` and `backend/recruitment.db`.

## 3. Files

| File | Purpose |
|---|---|
| `.env.example` | Every environment variable, with comments and safe placeholders |
| `.gitignore` | Ignores the venv, caches, `.env`, `*.db` and Streamlit secrets |
| `README.md` | Setup, run and test steps, demo logins, config table |
| `backend/app/main.py` | FastAPI app: CORS, routers, `/health`, startup (create tables, seed if empty) |
| `backend/app/config.py` | `Settings` (pydantic-settings) plus the cached JSON config loader |
| `backend/app/database.py` | Engine (SQLite `check_same_thread` and foreign keys on), `SessionLocal`, `Base`, `get_db` |
| `backend/app/models.py` | SQLAlchemy models, plus `Role` and `ApplicationStatus` enums |
| `backend/app/schemas.py` | Pydantic v2 request and response schemas |
| `backend/app/auth.py` | bcrypt hashing, JWT create/verify, `get_current_user`, `require_role` |
| `backend/app/routers/auth.py` | `POST /auth/login`, `GET /auth/me`, `GET /auth/demo-credentials` |
| `backend/app/routers/jobs.py` | `GET /jobs`, `GET /jobs/{id}` |
| `backend/app/routers/candidates.py` | `GET /candidates`, `GET /candidates/{id}` (recruiter only) |
| `backend/app/services/__init__.py` | Empty placeholder for `scoring.py` (L1) and `ai.py` (L2) |
| `backend/config/skill_aliases.json` | 38 alias → canonical skill mappings, lowercase |
| `backend/config/education_levels.json` | Level ranks, plus 37 degree-name → level mappings |
| `backend/config/default_weights.json` | Default scoring weights 50/20/20/10 |
| `backend/seed/seed_data.json` | All seed content (users, jobs, candidates, applications) |
| `backend/seed/seed.py` | Idempotent loader (`seed_if_empty`); run with `python -m seed.seed`; also serves the demo logins |
| `backend/tests/conftest.py` | Points tests at a temporary DB and test secret; client and auth fixtures |
| `backend/tests/test_auth.py` | 10 tests for auth, roles, 401/403/404, candidates and jobs |
| `backend/pytest.ini` | Sets `pythonpath = .` and `testpaths = tests` |
| `backend/requirements.txt` | Pinned backend and test dependencies |
| `frontend/app.py` | Entry point: login page and role-based routing (`st.navigation`) |
| `frontend/api_client.py` | Single HTTP layer: base URL from env or `st.secrets`, bearer token, friendly errors |
| `frontend/session_utils.py` | Sign-in/out, `require_role` page guard, sidebar, recruiter notice |
| `frontend/pages/recruiter_home.py` | Placeholder "Recruiter Dashboard - coming in L1" (recruiters only) |
| `frontend/pages/candidate_home.py` | Placeholder "My Applications - coming in L2" (candidates only) |
| `frontend/.streamlit/config.toml` | Hides error details from users, minimal toolbar, theme colour |
| `frontend/requirements.txt` | Pinned frontend dependencies |

## 4. Database schema (as implemented)

**users**

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER | Primary key |
| `email` | VARCHAR(255) | Unique, indexed, stored lowercase |
| `password_hash` | VARCHAR(255) | bcrypt |
| `role` | VARCHAR(20) | Enum: `recruiter` or `candidate` |
| `full_name` | VARCHAR(120) | |
| `created_at` | DATETIME | UTC |

**jobs**

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER | Primary key |
| `title` | VARCHAR(200) | |
| `department` | VARCHAR(100) | |
| `location` | VARCHAR(120) | |
| `description` | TEXT | |
| `required_skills` | JSON | List of strings |
| `preferred_skills` | JSON | List of strings |
| `min_experience_years` | FLOAT | |
| `education_level` | VARCHAR(20) | A key from `education_levels.json` |
| `weights` | JSON | Defaults from `default_weights.json` |
| `is_active` | BOOLEAN | |
| `created_at` | DATETIME | UTC |

**candidates**

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER | Primary key |
| `candidate_code` | VARCHAR(20) | Unique, indexed |
| `name` | VARCHAR(120) | |
| `email` | VARCHAR(255) | Unique |
| `location` | VARCHAR(120) | |
| `years_experience` | FLOAT | |
| `education` | JSON | `{degree, field, institution, year}` |
| `skills` | JSON | List of strings |
| `projects` | JSON | List of `{title, description, tech}` |
| `resume_text` | TEXT | Nullable |
| `user_id` | INTEGER | Nullable, unique, indexed; FK → `users.id`, ON DELETE SET NULL |
| `created_at` | DATETIME | UTC |

**applications**

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER | Primary key |
| `candidate_id` | INTEGER | Indexed; FK → `candidates.id`, ON DELETE CASCADE |
| `job_id` | INTEGER | Indexed; FK → `jobs.id`, ON DELETE CASCADE |
| `status` | VARCHAR(20) | Enum: `New`, `Shortlisted`, `Hold` or `Rejected`; default `New` |
| `interview_questions` | JSON | Nullable; cache for L2 |
| `updated_by` | INTEGER | Nullable, indexed; FK → `users.id`, ON DELETE SET NULL |
| `created_at` | DATETIME | UTC |
| `updated_at` | DATETIME | UTC; refreshed on every update |

`applications` also has `UNIQUE(candidate_id, job_id)`.

**Relations:**

- `User 1 — 0..1 Candidate` (a login linked to a profile)
- `Candidate 1 — N Application N — 1 Job`
- `Application.updated_by → User`

Enums are stored as their values (for example `"New"`), as VARCHAR with a CHECK constraint.

## 5. API endpoints

| Method | Path | Who | Request | Response |
|---|---|---|---|---|
| POST | `/auth/login` | Public | `{email, password}` | 200 `{access_token, token_type:"bearer", user:{id, email, role, full_name}}`; 401 for wrong login; 422 for invalid body |
| GET | `/auth/me` | Logged in | Bearer token | 200 `{id, email, role, full_name}`; 401 |
| GET | `/auth/demo-credentials` | Public | none | 200 `[{role, email, password}]`; 404 if `SHOW_DEMO_CREDENTIALS=false` |
| GET | `/jobs` | Logged in | Bearer token | 200 `[Job]`. Recruiters see all jobs; candidates see active jobs only |
| GET | `/jobs/{id}` | Logged in | Bearer token | 200 `Job`; 404 if missing, or inactive for a candidate |
| GET | `/candidates` | Recruiter | Bearer token | 200 `[Candidate]` sorted by code; 401 / 403 |
| GET | `/candidates/{id}` | Recruiter | Bearer token | 200 `Candidate + {resume_text, applications:[{id, job_id, job_title, status, updated_at}]}`; 404 |
| GET | `/health` | Public | none | 200 `{"status":"ok"}` |

Response shapes:

- **`Job`:** `{id, title, department, location, description, required_skills, preferred_skills, min_experience_years, education_level, is_active, created_at}`. Weights are not included.
- **`Candidate`:** `{id, candidate_code, name, email, location, years_experience, education{degree, field, institution, year}, skills, projects[{title, description, tech}], created_at}`.

Interactive docs are at `http://localhost:8000/docs`.

## 6. Config and environment variables

| Variable | Default | Where it's used |
|---|---|---|
| `JWT_SECRET` | **required**, 32+ chars | `app/auth.py`: signs and verifies tokens |
| `JWT_ALGORITHM` | `HS256` | `app/auth.py` |
| `JWT_EXPIRE_MINUTES` | `480` | `app/auth.py`: token expiry |
| `DATABASE_URL` | `sqlite:///<repo>/backend/recruitment.db` | `app/database.py`: the engine |
| `CORS_ORIGINS` | empty | `app/main.py`: CORS middleware (comma-separated) |
| `SEED_ON_STARTUP` | `true` | `app/main.py`: startup seeding |
| `SHOW_DEMO_CREDENTIALS` | `true` | `routers/auth.py`: the demo-credentials endpoint |
| `GEMINI_API_KEY` | none | Declared in `Settings`; used from L2 |
| `API_BASE_URL` | **required** (env or `st.secrets`) | `frontend/api_client.py` |

- The backend reads `.env` from the repo root (or `backend/.env`). Real environment variables take precedence.
- The frontend loads the root `.env` with python-dotenv, then falls back to `st.secrets`. If neither has `API_BASE_URL`, it shows a friendly "not set up" message.
- JSON config lives in `backend/config/`:
  - `default_weights.json` feeds `Job.weights`.
  - `skill_aliases.json` and `education_levels.json` are not used yet; they are ready for L1 scoring.

## 7. Seed data

**Users:**

| Role | Email | Password | Linked profile |
|---|---|---|---|
| Recruiter | `recruiter@acevector.demo` | `Recruiter@123` | Riya Kapoor (no profile) |
| Candidate | `candidate1@demo.com` | `Candidate@123` | CAND-004 Sneha Reddy |
| Candidate | `candidate2@demo.com` | `Candidate@123` | CAND-010 Meera Joshi |

**Jobs:**

1. **Backend Engineer (Python)**, Engineering, Bengaluru (Hybrid), 176 words.
   - Required: python, fastapi, sql, rest api, git.
   - Preferred: docker, aws, postgresql, redis, unit testing.
   - At least 2 years; bachelor's degree.
2. **Data Analyst**, Analytics, Gurugram (Hybrid), 175 words.
   - Required: sql, python, excel, data visualization, statistics.
   - Preferred: power bi, tableau, pandas, a/b testing.
   - At least 1 year; bachelor's degree.

**Candidates.** All 10 apply to Job 1. CAND-004, 005, 008 and 010 also apply to Job 2. The "found only in projects" column lists Job 1 skills (or aliases) that appear only in project text and tech, which tests evidence extraction later.

| Code | Name, city | Yrs | Degree | Listed skills (raw spelling) | Found only in projects | Job 1 fit |
|---|---|---|---|---|---|---|
| CAND-001 | Aarav Sharma, Bengaluru | 4.5 | B.Tech CS | Python, FastAPI, SQL, **REST**, Git, Docker, AWS, **Postgres**, Redis, **pytest** | none | **Strong** |
| CAND-002 | Priya Nair, Kochi | 6.0 | M.Tech SE | Python, FastAPI, PostgreSQL, REST API, Git, Docker, Kubernetes, AWS | SQL, Redis, pytest (unit testing) | **Strong** |
| CAND-003 | Rohan Mehta, Pune | 3.0 | B.E. IT | **Py**, FastAPI, MySQL, SQL, REST API, Git, Docker, Unit Testing | AWS Lambda, Redis | **Strong** |
| CAND-004 | Sneha Reddy, Hyderabad | 2.5 | BCA | Python, Django, SQL, **REST**, Git, PostgreSQL, Excel | Docker (and pandas for Job 2) | Partial: Django, not FastAPI |
| CAND-005 | Vikram Singh, Jaipur | 1.5 | B.Tech ECE | Python, Flask, SQL, Git, Redis, Statistics | FastAPI, REST | Partial: under 2 yrs; FastAPI only in a side project |
| CAND-006 | Ananya Iyer, Chennai | 5.0 | MCA | Java, Spring Boot, SQL, REST API, Git, Docker, AWS, **Postgres**, **JUnit** | Python (scripts) | Partial: Java stack |
| CAND-007 | Karthik Menon, Mumbai | 3.5 | B.Sc CS | **Node**, **JS**, Express, **REST**, MongoDB, Git, Docker, Python | SQL | Partial: Node backend, no FastAPI |
| CAND-008 | Ishita Banerjee, Kolkata | 0.0 | B.Tech CS (2025) | C, C++, Java, HTML, Python | none (MySQL in a college project) | **Weak:** fresher |
| CAND-009 | Arjun Patel, Ahmedabad | 4.0 | Diploma | React, **JS**, TypeScript, HTML, CSS, Redux, Figma, Git | none | **Weak:** frontend developer, diploma |
| CAND-010 | Meera Joshi, Indore | 3.0 | B.Sc Statistics | Excel, Power BI, Tableau, SQL, Statistics, Data Visualization, A/B Testing | Python, pandas | **Weak** for Job 1 (data analyst); **strong** for Job 2 |

Alias spellings in bold (`REST`, `Postgres`, `Py`, `JS`, `Node`, `pytest`, `JUnit`) only match the job's skills after normalization with `skill_aliases.json`.

## 8. Commands and results

```bash
# one-time setup (repo root)
python3 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt -r frontend/requirements.txt
cp .env.example .env        # then set JWT_SECRET

# backend
cd backend && uvicorn app.main:app --reload --port 8000

# frontend (second terminal)
cd frontend && streamlit run app.py

# tests
cd backend && pytest -v

# manual (idempotent) seed
cd backend && python -m seed.seed
```

**Test results:** `10 passed in 1.93s`

```
test_login_success_returns_token_and_role       PASSED
test_login_is_case_insensitive_on_email         PASSED
test_login_wrong_password_returns_401           PASSED
test_login_unknown_email_returns_401            PASSED
test_me_returns_current_user                    PASSED
test_missing_or_invalid_token_returns_401       PASSED
test_candidate_blocked_from_candidates_list     PASSED   (403)
test_recruiter_can_list_candidates              PASSED   (10 candidates)
test_recruiter_candidate_detail_and_404         PASSED
test_any_logged_in_user_can_list_jobs           PASSED
```

**End-to-end checks** (both servers running, real Chrome via Playwright):

- **Login page:** renders, and the demo-credentials box loads from the API.
- **Wrong password:** shows "Incorrect email or password."
- **Recruiter login:** reaches "Recruiter Dashboard - coming in L1", with the recruiter notice in the sidebar and at the bottom of the page.
- **Log out:** returns to the login page.
- **Candidate login:** reaches "My Applications - coming in L2", with no recruiter notice.
- **Guards:** a candidate going to `/recruiter_home`, and a logged-out visitor going to `/recruiter_home`, both land on the login page.

**Smoke checks with curl:**

- `GET /health` returns 200.
- A bad login returns 401.
- A candidate calling `GET /candidates` gets 403.
- A recruiter calling `GET /candidates` gets all 10.
- A second run of `python -m seed.seed` logs "Seed skipped".

**Friendly errors:**

- Backend down: "We couldn't reach the server…"
- `API_BASE_URL` missing: "The app isn't set up yet…"

## 9. Deviations from the spec

1. **`frontend/session_utils.py` (new file).** The login flow and both pages share the guard, sidebar, sign-out and recruiter notice. Putting them in one place avoids copying the guard into every page.
2. **`GET /auth/demo-credentials` and `SHOW_DEMO_CREDENTIALS`.** The spec allows reading demo logins from the API. The endpoint reads them from `seed_data.json`, so no credentials live in code or the UI. The flag turns the endpoint off.
3. **`GET /health`.** Added for Render health checks in L4.
4. **Extra support files:** `tests/conftest.py` (isolated temporary DB and fixtures), `pytest.ini`, `frontend/.streamlit/config.toml` (hides stack traces), and `JWT_ALGORITHM` (default HS256).
5. **`education_levels.json` structure.** It is `{"levels": {...}, "degree_aliases": {...}}` rather than one flat object, so ranks and degree-name mappings don't mix.
6. **Newer pinned library versions** (current releases on Python 3.13):
   - SQLAlchemy 2.1.10, written in the 2.0 typed `Mapped` style.
   - FastAPI 0.168.1 and Starlette 1.10.
   - **`httpx2`** instead of `httpx`, because Starlette 1.x marks `httpx` as deprecated for `TestClient`.
7. **`JobOut` leaves out `weights`.** Candidates call `/jobs` too, and the scoring setup shouldn't be shown to them. A recruiter-only job view with weights belongs in L1/L3.
8. **Job visibility.** Recruiters see all jobs; candidates see active jobs only.
9. **Login takes a JSON body**, not an OAuth2 form. In Swagger, use "Authorize" and paste the token.
10. **Role routing uses `st.navigation`** and registers only the signed-in role's page. Streamlit's automatic `pages/` sidebar is therefore off, and other roles' URLs fall back to the login page. Each page also runs its own guard, which calls `/auth/me`.
11. **Data choices:**
    - Job 2 has 4 extra applicants (the spec allows 4–5).
    - The candidate logins are linked to CAND-004 and CAND-010, which both apply to both jobs.
    - The linked profiles use the login email; the other candidates use `@example.com` addresses.
12. **`CORS_ORIGINS` defaults to empty.** Streamlit calls the API from its own server, not from the browser, so CORS doesn't apply to it. The setting is there for any future browser client.

## 10. Known issues, assumptions and L1 to-dos

**Known issues and assumptions:**

- **Refreshing the page logs you out.** The token is kept in Streamlit's in-memory session state, so a refresh or new tab starts a new session. This is acceptable for the demo.
- **Timestamps lose their time zone.** SQLite returns datetimes without one; they are stored as UTC and serialized without a `Z` suffix. A tz-aware column type would fix this if it ever matters.
- **Data resets on Render free tier (L4).** The SQLite file is ephemeral, so each restart reseeds and loses status changes. Either accept this for the demo or set `DATABASE_URL` to Postgres or a persistent disk.
- **No automated frontend test.** `streamlit.testing.AppTest` hangs when the session is cleared after an `st.navigation` run; this is an `AppTest` limitation, not app behaviour. The frontend was checked in a real browser with a throwaway Playwright script, which is not in the repo.
- **No login rate limiting**, and the demo logins are public by design (switch off with `SHOW_DEMO_CREDENTIALS=false`).
- **Not used yet:** `skill_aliases.json`, `education_levels.json`, `Application.interview_questions` and `Application.updated_by`.

**To-dos for L1:**

1. **`services/scoring.py`:**
   - Make scoring deterministic and driven by the JSON config files.
   - Normalize skills with aliases, matching on lowercase, trimmed text.
   - Collect evidence from the skills list and from project text and tech.
   - Map degrees to levels with `degree_aliases`.
   - Return matched skills, missing skills, a per-component breakdown, and rationale lines.
2. **Decide on database skills.** Should MySQL or PostgreSQL count as evidence of SQL? CAND-003 and CAND-008 depend on this.
3. **New endpoints:**
   - `GET /jobs/{id}/applications`: ranked, recruiter only.
   - `PATCH /applications/{id}/status`: sets `updated_by` and `updated_at`.
   - A recruiter-only job view that includes weights.
4. **Recruiter dashboard:** pick a job, see the ranked table and candidate detail, update status. Keep the recruiter notice on every recruiter page.
5. **Tests** for scoring (alias normalization, evidence found only in projects, experience and education edge cases) and for the expected ranking: 001–003 above 004–007 above 008–010.
