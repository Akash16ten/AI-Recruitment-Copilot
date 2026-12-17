# Level 3 Report: Compare, CSV Export, Job Management, Polish and Docs

## 1. Summary

- **Compare candidates:** a new tab on Candidate Review shows 2–3 applicants side by side and highlights the best value in each row. It reuses `GET /applications/{id}`, so there is no new scoring logic.
- **Shortlist CSV:**
  - Endpoint: `GET /jobs/{id}/export.csv?status=…`, repeatable, default Shortlisted.
  - A "Download shortlist (CSV)" tab with a status choice.
  - Ranks are the same numbers shown on screen.
- **Manage Jobs:** a new recruiter page to create, edit, close and reopen jobs.
  - Fields: skills (from a list or free text), minimum experience, education level, and 4 weights with a live "Total: X / 100" check. Save stays disabled until the total is 100; there is also a "Reset to default weights" button.
  - Scores are live, so edits re-rank applicants straight away.
  - Closed jobs disappear from candidates' Open Positions and can't be applied to (404); recruiters still see them marked "(closed)".
- **Stale questions are cleared when:**
  - a candidate edits their profile;
  - a job's skills, title, description or minimum experience change.
- **Interview questions:**
  - Q1 follows a strict priority: missing required → half-credit required → project-only required → missing preferred.
  - `focus_skill` must be a known skill and never a project title; anything else falls back to the template.
- **Polish:**
  - Privacy note on My Profile.
  - Friendly empty states: no jobs, no applicants, fewer than 2 to compare, nothing to export, no open jobs to add candidates to.
  - Helper captions under every step, and the remaining technical wording removed.
- **Docs:** README rewritten; new SCORING.md and AI_USAGE.md.
- **Tests:** **116 passed** (98 → 116).
- **Browser check:** the full flow passed in Chrome, from creating a job to the candidate no longer seeing it. The dev database was reset to seed state afterwards.

## 2. New and changed files

| File | Status | Purpose |
|---|---|---|
| `backend/app/services/jobs.py` | new | Job validation (friendly messages), skill normalisation, stale-question clearing, form options, CSV builder with a formula-injection guard, export filename |
| `backend/app/routers/jobs.py` | changed | `POST /jobs`, `PUT /jobs/{id}`, `PATCH /jobs/{id}/active`, `GET /jobs/manage`, `GET /jobs/form-options`, `GET /jobs/{id}/export.csv`; ranking logic moved into a shared `_ranked()` helper (still one query) |
| `backend/app/routers/me.py` | changed | A profile update clears cached interview questions on that candidate's applications |
| `backend/app/services/ai.py` | changed | Q1 priority in the prompt and the template; `allowed_focus_skills` sent to the model; `focus_skills_are_valid` check |
| `backend/app/schemas.py` | changed | `JobIn`, `JobActiveUpdate`, `JobManageOut` (+ `applicant_count`), `LabelledOption`, `JobFormOptions` |
| `backend/tests/test_jobs.py`, `test_export.py` | new | 8 + 5 tests |
| `backend/tests/test_ai.py`, `test_portal.py` | changed | +4 tests (focus_skill validator, prompt contents, Q1 priority) and +1 (profile update clears questions) |
| `frontend/pages/recruiter_jobs.py` | new | Manage Jobs page |
| `frontend/pages/recruiter_home.py` | changed | Tabs: Ranked list, Compare candidates, Download shortlist. Empty states and captions. "Standard questions" wording |
| `frontend/app.py` | changed | Recruiter navigation: Candidate Review, Add Candidate, Manage Jobs |
| `frontend/api_client.py` | changed | `export_csv` (cached, cleared on any change), job management calls, `raw=` responses, cold-start timeout message |
| `frontend/pages/candidate_profile.py` | changed | Privacy note |
| `frontend/pages/recruiter_add_candidate.py` | changed | Captions; "no open jobs" empty state links to Manage Jobs |
| `README.md` | rewritten | See section 5 |
| `SCORING.md`, `AI_USAGE.md` | new | See section 5 |

## 3. New endpoints (all recruiter-only; candidates get 403, anonymous users 401)

| Method | Path | Request | Response |
|---|---|---|---|
| POST | `/jobs` | `{title, department, location, description, required_skills[], preferred_skills[], min_experience_years, education_level, weights?}` | 201 job, with weights, labels and canonical skills. 422 with a plain-language message |
| PUT | `/jobs/{id}` | same as POST | 200 job. Clears cached questions if the skills, title, description or minimum experience changed. 404 / 422 |
| PATCH | `/jobs/{id}/active` | `{is_active}` | 200 job; 404 |
| GET | `/jobs/manage` | none | Every job with `applicant_count` (one grouped query) |
| GET | `/jobs/form-options` | none | `{skills: [{value, label}], education_levels: [...], default_weights, criteria}` |
| GET | `/jobs/{id}/export.csv?status=Shortlisted&status=Hold` | `status` is repeatable (default Shortlisted) | `text/csv`, `attachment; filename="<job-slug>_<statuses>_<YYYY-MM-DD>.csv"`; 404 / 422 |

**Validation messages (422):**

| Problem | Message |
|---|---|
| No title | "Please give the job a title." |
| No required skills | "Add at least one required skill." |
| Minimum experience out of range | "Minimum experience must be between 0 and 60 years." |
| Unknown education level | "Choose an education level from: Diploma, Bachelor's, Master's, PhD." |
| Bad weights | "Scoring weights: Weights must add up to 100 (got 90)." (from `resolve_weights`) |

**CSV columns:** `rank, candidate_code, name, total_score, fit_label, status, matched_required, missing_required, matched_preferred, missing_preferred, years_experience, education, updated_by, updated_at`. Skill lists are joined with `; `.

## 4. Walkthroughs

### Manage Jobs (sidebar → Manage Jobs)

1. **Your jobs** lists one card per job:
   - Title with an **Open** / **Closed** badge.
   - "Department · Location · N applicants".
   - Buttons: **Edit**, **Close** / **Reopen** (tooltip: closed jobs are hidden from candidates), and **Review candidates**.
2. **Create a job** opens the form:
   - Title, department, location and description.
   - **Required skills** and **Preferred skills** pickers: choose from known skills or type a new one.
   - Minimum experience, and a **Minimum education level** dropdown (Diploma / Bachelor's / Master's / PhD).
3. **Scoring weights:**
   - Four number boxes with the hint "Higher weight = matters more in the match score."
   - A live badge: green "Total: 100 / 100 ✓", or red "Total: 90 / 100" with "Adjust the weights so they add up to exactly 100."
   - **Save job** is disabled until the total is 100 and a title and one required skill are present.
   - **Reset to default weights** restores 50 / 20 / 20 / 10.
4. **Save** shows "Saved “…”." and a link, **See the ranked candidates for this job**, which opens Candidate Review with that job selected.
5. **Edit** reloads the form with the job's values. For a job with applicants it notes that applicants are re-scored straight away and that saved questions are cleared if the skills change.

### Compare (Candidate Review → step 2 → "Compare candidates" tab)

1. Choose 2–3 applicants from "#rank Name (code)"; a fourth can't be added.
2. Each candidate gets a column, and each row shows one measure:
   - Match score with a fit badge.
   - Points for each criterion ("45 points" under "Required skills (of 50)").
   - **Matched required skills** ("5 of 5"), listing each skill with its evidence tag.
   - Missing required and missing preferred skills.
   - Experience, education and status.
3. The best value in each row gets a green highlight and ⭐. Ties at the top are all highlighted; if everyone is equal, nothing is.
   - Fewer missing skills is better.
   - Matched-required is compared by total credit, so half credit counts.
4. **Empty states:** "At least two people need to apply before you can compare them." / "Choose at least two candidates to start comparing."

### CSV (Candidate Review → step 2 → "Download shortlist" tab)

1. "Include candidates whose status is" (default **Shortlisted**; more than one allowed).
2. The **Download shortlist (CSV)** button downloads without reloading the page, with the caption "N candidates · opens in Excel or Google Sheets."
3. **Nothing to export:** "Nothing to export yet: no candidates are Rejected for this job." No button is shown.

### Browser check (real Chrome, all passed)

1. **Create a job.** Manage Jobs → Create a job:
   - Title "QA Automation Engineer"; required Python, Unit testing and **Selenium (typed in as a new skill)**; preferred Docker; minimum 2 years.
   - Defaults show "Total: 100 / 100 ✓". Setting Required to 40 showed "Total: 90 / 100" with **Save disabled**. Setting Experience to 30 showed "100 / 100 ✓" with **Save enabled**. Saved.
   - The list row showed "Open · Quality · Pune (Hybrid) · 0 applicants". Edit reloaded the title, the 40 weight and the total; Cancel worked.
2. **Candidate1 sees the new job** under Open Positions.
3. **Add candidates.** The recruiter added Tara Fernandes (CAND-011) and Kabir Rao (CAND-012) by hand to the QA job.
4. **Rank.** "View in Candidate Review" opened with the QA job selected: 2 applicants, and "How candidates are scored" showed 40 / 20 / 30 / 10.
5. **Compare:**

   | | Tara | Kabir |
   |---|---|---|
   | Score | **93.3 Strong** ⭐ | 59.2 Moderate |
   | Required skills (of 40) | 33.33 (Unit testing inferred from pytest, half credit) | 26.67 (Selenium missing) |

   9 highlights in total. A second check compared CAND-005, -007 and -006 on Job 1 and was screenshot-verified.
6. **Shortlist.** Opened Tara from the Ranked list and set her to Shortlisted ("Saved: Tara Fernandes is now “Shortlisted”.").
7. **Download.** Got `qa-automation-engineer_shortlisted_2026-12-17.csv`:
   ```
   rank,candidate_code,name,total_score,fit_label,status,matched_required,missing_required,matched_preferred,missing_preferred,years_experience,education,updated_by,updated_at
   1,CAND-011,Tara Fernandes,93.3,Strong,Shortlisted,Python; Unit testing; Selenium,,Docker,,3.0,B.Tech,Riya Kapoor,2026-12-17T08:44:07+00:00
   ```
   Choosing Rejected showed the "Nothing to export yet" message.
8. **Close the job.** Close gave "“QA Automation Engineer” is now closed." and the card showed **Closed** · 2 applicants · **Reopen**. Candidate Review's job list showed "… (closed)" (checked separately with Data Analyst, then reopened).
9. **Candidate1 no longer sees it.** Open Positions lists only Backend Engineer (Python) and Data Analyst. My Profile shows the privacy note.
10. **DB reset to seed state:** "Seeded 3 users, 2 jobs, 10 candidates, 14 applications."

## 5. Docs created

| Doc | Summary |
|---|---|
| **README.md** (rewritten) | What the app is and its features for each role (Recruiter/Admin, Candidate/Self), with screenshot and live-demo placeholders, tech stack, an ASCII architecture diagram, and local setup (venv, install, `.env`, run both servers, tests). Also demo logins, the sample resume, environment and config-file tables, and a Guardrails section. It also fixes an old claim that AI words the rationale; the rationale is rule-based. |
| **SCORING.md** (new) | Starts with a plain-English paragraph and table for HR readers, then the technical rules: weights, formulas, evidence order and credit, aliases and implications, the description blocklist, education levels, fit thresholds, tie-break and the fairness rule. Ends with a worked example: CAND-005 on Job 1 = 45 + 4 + 15 + 10 = **74.0 Moderate**, ranked #6 over CAND-007 on the tie-break. |
| **AI_USAGE.md** (new) | Covers the two AI uses (interview questions and resume autofill): exactly what is and isn't sent, the prompt rules, validation and fallbacks, and caching. Also lists where AI is never used (scoring, ranking, status, rationale) and leads with: "The score is a decision-support signal, not an objective hiring decision. Recruiters make all decisions." |

## 6. Test results

`cd backend && pytest` → **116 passed in 10.7s** (no network calls)

| File | Tests | New in L3 |
|---|---|---|
| `test_jobs.py` | 8 | **New:**<br>• Create normalises skills (`Postgres` → `postgresql`) and drops a preferred skill that is also required; weights kept; defaults when omitted.<br>• Friendly 422 for: sum ≠ 100, a negative weight, wrong keys, bad education, no required skills, blank title, negative experience.<br>• Form options; candidate 403 on all 5 endpoints; 404s.<br>• Closed job: hidden from `/me/jobs` and `/jobs`, applying returns 404, the recruiter still sees it, and it reopens.<br>• Weight-only edit re-ranks and keeps cached questions; a skills edit re-ranks and clears them; restoring brings the original scores back. |
| `test_export.py` | 5 | **New:**<br>• Empty export is the header only; `text/csv`; filename.<br>• Shortlisted rows in rank order with the exact columns and values.<br>• Repeatable status filter; invalid status 422.<br>• Formula-like names neutralised.<br>• 403 for a candidate, 401 anonymous, 404. |
| `test_ai.py` | 15 | **+4:**<br>• A project title as `focus_skill` falls back to the template.<br>• An unknown `focus_skill` falls back to the template.<br>• The prompt lists allowed focus skills and the Q1 priority.<br>• Template Q1 priority order: inferred required > project-only required > missing preferred. |
| `test_portal.py` | 9 | **+1:** a profile update clears cached questions. |
| `test_scoring.py`, `test_applications.py`, `test_auth.py`, `test_resume.py`, `test_add_candidate.py` | 46 + 13 + 10 + 7 + 3 | Unchanged, all passing (ordering checks included). |

## 7. Deviations

1. **Two extra read endpoints.**
   - `GET /jobs/manage` (applicant counts in one grouped query).
   - `GET /jobs/form-options` (known skills, education names, default weights), so the frontend never hard-codes config.
2. **More cache-clearing triggers.** Cached questions are cleared when a job's skills **or** its title, description or minimum experience change, because all of these go into the question prompt. Weight-only edits keep the cache, since weights aren't in the prompt.
3. **Stricter focus_skill check.** `focus_skill` must be one of the job's or candidate's skills or project tech, not merely "not a project title". The allowed list is sent to the model.
4. **Q1 priority continues past the four specified steps:** partial-credit preferred skill, then depth in a required skill. This only applies when nothing weaker exists.
5. **Job validation messages.** Checks live in `services/jobs.py` so the 422 detail is one plain sentence, not a field-error list. A preferred skill that is also required is dropped on save. Weights are optional on create (defaults are used).
6. **CSV details:**
   - Ranks are over **all** applicants, so a shortlist may show ranks 2 and 3, matching the screen.
   - Text starting with `= + - @` gets a leading `'` (formula-injection guard, since candidates type their own names).
   - `education` is "degree, field".
   - The filename includes the statuses.
7. **Compare and Download are tabs inside step 2** (Ranked list | Compare candidates | Download shortlist), not new numbered steps.
8. **Wording changes:**
   - The template caption now reads "Standard questions (AI was unavailable)…", replacing the word "template".
   - The timeout message now says the server "may be waking up" (L4 prep).
9. **Free-text job skills are allowed.** Unknown ones are stored lower-case and shown title-cased, with no aliases or implications.

## 8. Known issues

- **Weights total:** the badge updates when a box loses focus or Enter is pressed (Streamlit number inputs), not on every keystroke.
- **Jobs can't be deleted,** only closed. Closing doesn't change existing applications; candidates still see them in My Applications.
- **Free-text skills:**
  - Skills typed in Manage Jobs (e.g. "Selenium") get no aliases or implications, so "Selenium WebDriver" in a profile wouldn't match.
  - Unusual capitalisation is lost ("iOS" → "Ios") unless the skill is added to `skill_display_names.json`.
- **Concurrent edits:** two recruiters editing the same job → last save wins.
- **Delayed refresh:** the frontend caches for 30 seconds, so a recruiter may see a candidate's profile edit (and cleared questions) up to 30 seconds late. Their own actions clear the cache immediately.
- **Carried over:**
  - Gemini 503s and quality variance (now guarded by the focus_skill check).
  - Refreshing logs you out.
  - Frontend checks are ad-hoc Playwright scripts, not committed tests.
  - README screenshots are placeholders.

## 9. Level 4 deploy-readiness checklist

**Backend on Render**

| Item | State | Action |
|---|---|---|
| Config and seed file paths relative to the package | ✅ | `config.py`: `CONFIG_DIR = Path(__file__)…/config`; `seed.py`: `SEED_FILE = Path(__file__).parent / "seed_data.json"`. Works with root directory `backend/`. |
| Start command | ☐ | `uvicorn app.main:app --host 0.0.0.0 --port $PORT`. Build: `pip install -r requirements.txt`. Health check: `/health`. |
| Python version | ☐ | Set `PYTHON_VERSION` (e.g. 3.13) on Render. All requirements are pinned; `requirements-dev.txt` (reportlab) is not needed. |
| SQLite path | ⚠️ | The default is `backend/recruitment.db` on Render's temporary disk, which is wiped on every deploy or restart. Either accept that (`SEED_ON_STARTUP=true` re-seeds the demo) or add a disk and set `DATABASE_URL=sqlite:////var/data/recruitment.db`. |
| Secrets as environment variables | ☐ | `JWT_SECRET` (new random value, 32+ chars), `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-3.5-flash-lite`. Decide `SHOW_DEMO_CREDENTIALS` (true for a demo). |
| CORS | ℹ️ | Streamlit calls the API from its server, not the browser, so CORS isn't strictly needed. Setting `CORS_ORIGINS` to the Streamlit URL is harmless. |

**Frontend on Streamlit Community Cloud**

| Item | State | Action |
|---|---|---|
| Frontend requirements self-contained | ✅ | `frontend/requirements.txt` (streamlit, requests, python-dotenv, pandas); no imports from `backend/`. |
| Main file | ☐ | `frontend/app.py`; pick the Python version in Advanced settings. |
| `API_BASE_URL` | ✅ code / ☐ config | `api_client._base_url()` reads the environment, then `st.secrets["API_BASE_URL"]`. Add it in the app's Secrets as the Render URL. |
| `.streamlit/config.toml` | ⚠️ verify | It lives in `frontend/.streamlit/`. Check that Cloud applies it (5 MB upload limit, hidden error details); if not, copy it to a repo-root `.streamlit/`. |
| Cold-start timeout message | ✅ | 30-second client timeout. The message reads "The server is taking a while to respond (it may be waking up). Please try again in a minute." Optional: ping `/health` from the login page to wake the backend early. |

**Repository**

| Item | State | Action |
|---|---|---|
| `.gitignore` | ✅ | Covers `.env`, `*.db`, `frontend/.streamlit/secrets.toml`, `.venv/`. |
| Secret scan | ✅ | Searched the repo, excluding `.env` and `.venv`, for Google, Gemini and OpenAI-style key patterns: **no matches**. |
| Git setup | ☐ | The project is not a git repo yet: `git init`, then check that `git status` doesn't list `.env` or `*.db` before the first push to GitHub. |

**Smoke test after deploy**

- Both demo logins.
- Register, autofill, apply.
- Ranking, compare, CSV download.
- Create, close and reopen a job.
- Interview questions show AI as the source.
