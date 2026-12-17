# Level 5 report: offers, pre-onboarding, onboarding, tracker, notifications

## Summary
Hiring now continues past "Shortlisted":

1. **Offer.** The recruiter sends an offer letter, rendered from a template (no AI), with a PDF.
2. **Candidate's answer.** The candidate accepts or declines.
3. **On acceptance:**
   - a pre-onboarding checklist is created: uploads, forms, policies and HR tasks;
   - a first-days plan is created: buddy, Day-1 schedule and 30-60-90 plan.
4. **Review.** HR verifies submissions or requests changes.
5. **Joining.** HR marks the person as joined, and the status becomes **Hired**.

The Onboarding Tracker, the 🔔 notifications and the History tab tie it together. Scoring is unchanged and has no AI in it. AI only drafts task ideas and 30-60-90 plans, and a person reviews both.

Commits (not pushed):

| Phase | Commit |
|---|---|
| 1 | `3ed29a6` |
| 2 | `0ab2686` |
| 3 | `8074aaa` |
| 4 + docs | this commit |

## New statuses and tables
- **Statuses:** `Offered`, `Offer Declined` and `Hired`. They are set only by the offer process; the manual status menu keeps New/Shortlisted/Hold/Rejected.
- **Tables:**
  - `offers`
  - `onboarding_tasks`
  - `onboarding_plans`
  - `activity_events`
  - `notifications`
- **Seed:** CAND-004 Sneha has an accepted Data Analyst offer, joins in 21 days, has 4 of 10 tasks done and 1 waiting for review, and her buddy is Karan Mehta. All of it is fictional.

## Endpoints

| Area | Endpoint |
|---|---|
| Offer (recruiter) | `GET/POST /applications/{id}/offer`, `POST …/offer/send`, `POST …/offer/withdraw`, `GET …/offer/pdf` |
| Offer (candidate) | `GET /me/offers`, `POST /me/offers/{id}/accept`, `POST /me/offers/{id}/decline` |
| Checklist (recruiter) | `GET /applications/{id}/onboarding`, `POST …/onboarding/tasks`, `POST …/onboarding/suggestions` (AI), `PATCH/DELETE /onboarding/tasks/{id}`, `POST …/verify`, `POST …/request-changes`, `POST …/complete`, `GET …/file` |
| Checklist (candidate) | `GET /me/onboarding`, `POST /me/onboarding/tasks/{id}/submit` (note / form / acknowledge / file) |
| Plan and joining | `PUT /applications/{id}/onboarding/plan`, `POST …/onboarding/plan/draft` (AI), `POST /applications/{id}/joined` |
| Tracker and history | `GET /onboarding/tracker`, `GET /applications/{id}/events` |
| Notifications | `GET /me/notifications`, `POST /notifications/{id}/read`, `POST /notifications/read-all` |

## Walkthrough (browser-verified end to end)

1. **Recruiter offer.** Recruiter → Candidate Review → Data Analyst → Meera:
   - Shortlist her.
   - On the **Offer** tab, set CTC to ₹12,00,000, preview and edit the letter, download the PDF, then **Send offer**.
2. **Candidate accepts.** Meera's sidebar shows 🔔 2. She clicks the offer notification, lands on My Offer, and accepts (with a confirmation).
3. **Candidate works the checklist.** On My Onboarding she uploads her ID proof (a fictional PDF) and ticks the e-learning task.
4. **Recruiter reviews.**
   - The bell shows 🔔 2. The Onboarding Tracker shows the metrics.
   - The **Onboarding** tab on Meera's application: **Request changes** on the ID proof.
5. **Candidate resubmits.** Meera sees "HR asked: …" and uploads again.
6. **Recruiter finishes onboarding.**
   - **Verify** the ID proof. Pre-onboarding reaches 100%; the remaining fictional tasks were completed through the same API to keep the check short.
   - **Draft 30-60-90 plan**, edit it, set the buddy, **Save plan**.
   - **Mark as joined**, confirming the early-join dialog. The status becomes **Hired**.
7. **Results.**
   - The History tab lists every step, newest first.
   - The Tracker shows Meera as Accepted · 100% · Hired.
   - Meera sees "Joined 🎉", her first days, and "Welcome aboard! 🎉" on My Applications.

The real-Gemini plan draft and the task suggestions were checked in phase 3, and the template fallback in the final run. The DB was reset to the seed afterwards.

## Where AI is used
- **AI drafts:**
  - interview questions;
  - resume autofill;
  - up to 3 onboarding task ideas, which are never added automatically;
  - the 30-60-90 plan, which uses the job description, required skills and the candidate's missing skills and is edited before saving.
- **Safeguards:** every AI result is validated and has a template fallback, and the screen shows which source was used.
- **Never AI:** scoring, offer terms or CTC, letter text, status, or any hiring decision.

## Tests
`cd backend && ../.venv/bin/pytest -q` → **142 passed**.

| File | Tests | What they cover |
|---|---|---|
| `test_offers.py` | 7 | Create, validate, INR formatting, render, PDF, send, withdraw, accept, decline, expired offers, 403s |
| `test_onboarding.py` | 8 | Generation is idempotent with correct due dates; submit flows; upload type/size checks; verify and needs-changes; isolation; AI suggestions (fallback and mocked AI) |
| `test_plan.py` | 7 | Template plan; missing skills; AI mock and fallback; save plan; mark joined → Hired; ranking and CSV with Hired |
| `test_tracker.py` | 4 | Tracker metrics; notification privacy; history events; compare with offer statuses |

## Deviations and known issues
- **Extra task columns:** `action`, `details` and `file_name`.
  - `POST /onboarding/tasks/{id}/complete` handles HR-owned tasks.
  - Candidates see only candidate-owned tasks. After-joining tasks appear once they're Hired.
- **Manual status changes:** limited to the 4 review statuses, and blocked while an offer is Sent or Accepted.
- **PDF currency:** the PDF shows "Rs." because the built-in PDF fonts have no ₹ sign.
- **Seeded uploads:** they show a placeholder file name with no stored file.
- **Notifications:** they are polled on each page load; there is no live push. The bell lists the latest 10.
- **Uploads on Render:** files are stored on Render's temporary disk, so they are lost when the service redeploys (fine for a demo).
- **Tracker metrics:** "Acceptance rate" counts answered offers only. "Joining this month" counts accepted offers with a joining date in the current calendar month.
