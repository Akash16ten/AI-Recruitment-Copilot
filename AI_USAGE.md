# How AI is used

> **The score is a decision-support signal, not an objective hiring decision. Recruiters make all decisions.**

This app uses Google Gemini (`google-genai`, default model `gemini-3.5-flash-lite`) for **two helper tasks only**. Both work without AI: when no `GEMINI_API_KEY` is set, or the AI call fails, a non-AI fallback runs and the screen says which one was used.

## Where AI is used

### 1. Suggested interview questions (recruiter only)

`POST /applications/{id}/questions` → 3 questions, each with `question`, `focus_skill` and `why_asked`.

**What is sent:**
- The job's title, description (first 2,000 characters), required and preferred skills, and minimum years.
- The candidate's years of experience, degree, skills and projects.
- The rule-based score facts: matched skills with their evidence and credit, and missing skills.
- The list of allowed focus skills.

**What is NOT sent:** the candidate's **name, email or location**, other applicants, the recruiter's identity, or the application status.

**Rules given to the model:**
- Use only the given facts; never invent experience.
- Ask only fair, job-related questions; never ask about age, gender, religion, caste, marital status, family, health, disability, nationality or any other personal attribute.
- Question 1 targets the biggest gap, in this order:
  1. a missing required skill;
  2. a half-credit (inferred) required skill;
  3. a required skill seen only in a project;
  4. a missing preferred skill.
- Question 2 is about one named project; question 3 is a role scenario.

**Checks:**
- The answer must be valid JSON in the expected shape, with exactly 3 questions.
- Each `focus_skill` must be a known skill for this job or candidate, **never a project title**.

**Fallback:** if any check fails, template questions are built with the same priority rules (`source="template"`, shown as "Standard questions").

**Use:** results are cached on the application and labelled "AI-generated suggestions, review before use." The cache is cleared when the candidate edits their profile or the job's skills, title, description or minimum experience change.

### 2. Resume autofill (any signed-in user)

`POST /resume/parse` → a draft profile (name, email, location, years, education, skills, projects).

**What is sent:** the text extracted from the uploaded PDF (first 15,000 characters). **This is the whole resume, so use fictional resumes only.** The My Profile and Add Candidate pages both warn about this.

**Rules given to the model:** extract only what is written; never guess; leave unknown fields empty.

**Fallback:** keyword parsing finds the email, known skills and "X years of experience"; everything else is left blank.

**Use:** **nothing is saved by this call.** A person checks and edits the draft, then clicks Save.

### 3. Role-specific onboarding tasks (recruiter only)

`POST /applications/{id}/onboarding/suggestions` → up to 3 extra checklist tasks for the role.

**What is sent:** job title, designation, department, job description, required skills and the existing checklist titles. No candidate details.

**Rules given to the model:** practical preparation only; no legal, financial, medical or personal-data requests (never bank, ID or health details); no duplicates of existing tasks.

**Fallback:** keyword rules in `role_task_suggestions.json` (for example "data"/"analyst" → "Share your preferred SQL client").

**Use:** **nothing is added automatically.** The recruiter ticks the ones they want; added tasks carry an "AI suggestion" badge.

### 4. 30-60-90 day plan draft (recruiter only)

`POST /applications/{id}/onboarding/plan/draft` → 3–4 bullet points for each of days 30, 60 and 90.

**What is sent:** designation, department, job description, required skills, the skills the rule-based score found **missing**, and the reporting manager's name. No candidate name, email, score or rank.

**Rules given to the model:** use only the given facts; cover the missing skills early; never mention scores or comparisons; no personal content.

**Fallback:** a template from `onboarding_plan_template.json`, filled in with the role and the missing skills.

**Use:** the draft fills the editor only. The recruiter edits it and clicks **Save plan**, and only then does the candidate see it (read-only). The saved plan records whether it started as an AI draft.

## Where AI is NOT used

- **Scoring, evidence matching, fit labels and ranking.** These are rule-based and deterministic ([SCORING.md](SCORING.md)).
- **Application status.** Only a recruiter changes it, and every change is recorded with who made it and when.
- **Anything a candidate sees about their application.** Status words and messages come from `status_messages.json`.
- **The rationale text** under each score, which is written by the rules, not by AI.
- **Offers.** Designation, CTC, dates, terms and the letter text come from the recruiter and `offer_letter_template.md`; AI never writes or changes them.
- **Offer, onboarding and hiring decisions.** Sending, withdrawing, verifying documents and marking someone as joined are always a person's action.

## Safety summary

| Risk | What we do |
|---|---|
| AI is down, slow or wrong | 20-second limit (2 attempts), validation, and an automatic non-AI fallback that the screen discloses |
| Invented facts | The prompt allows only the given facts; questions are suggestions, reviewed before use |
| Unfair questions | The prompt bans personal and protected topics; identity fields are not sent |
| Personal data leaving the app | Questions: no name, email or location. Resumes: demo data only, with on-screen warnings |
| Over-reliance on the score | Every page reminds recruiters that the score assists and they decide; the score is explained point by point |
