# Architecture

Three diagrams: how the pieces fit together, the hire-to-Day-1 workflow, and the database.
GitHub renders them directly from the Mermaid source below.

## 1. System architecture

```mermaid
flowchart LR
    subgraph Browser
        R[Recruiter]
        C[Candidate]
    end
    subgraph Frontend["Streamlit frontend (Streamlit Community Cloud)"]
        UI["Pages: Candidate Review, Onboarding Tracker,<br/>Manage Jobs, My Offer, My Onboarding …"]
        AC[api_client.py]
    end
    subgraph Backend["FastAPI backend (Render)"]
        AUTH["JWT auth + role checks"]
        ROUTERS["Routers: jobs, applications, offers,<br/>onboarding, tracker, me, resume"]
        SCORE["Rule-based scoring<br/>(no AI)"]
        AI["AI drafts<br/>(validated, with template fallback)"]
        CFG[("backend/config/*.json<br/>+ offer_letter_template.md")]
        PDF["reportlab<br/>offer PDF"]
    end
    DB[("SQLite<br/>SQLAlchemy 2")]
    FILES[("UPLOAD_DIR<br/>onboarding documents")]
    GEM["Google Gemini<br/>(optional)"]

    R --> UI
    C --> UI
    UI --> AC
    AC -- "HTTPS + Bearer JWT" --> AUTH
    AUTH --> ROUTERS
    ROUTERS --> SCORE
    ROUTERS --> AI
    ROUTERS --> PDF
    ROUTERS --> DB
    ROUTERS --> FILES
    SCORE --> CFG
    AI --> CFG
    AI -. "only if GEMINI_API_KEY is set" .-> GEM
```

The frontend never touches the database: everything goes through the API. AI only drafts
interview questions, resume profiles, onboarding task ideas and 30-60-90 plans. A person
reviews every draft. Scoring, offers and status changes never use AI.

## 2. Hire-to-Day-1 workflow

```mermaid
flowchart TD
    A([Candidate applies]) --> N[Status: New]
    N --> REV{Recruiter reviews<br/>score + evidence}
    REV -->|Not a fit| REJ([Rejected])
    REV -->|Maybe later| HOLD[Hold]
    HOLD --> REV
    REV -->|Good fit| S[Shortlisted]
    S --> D["Offer drafted<br/>(template letter, PDF preview)"]
    D -->|Withdraw| S
    D -->|Send| O[Status: Offered<br/>candidate notified 🔔]
    O -->|Withdraw| S
    O --> RESP{Candidate responds<br/>before expiry}
    RESP -->|Decline + reason| DEC([Offer Declined<br/>recruiters notified])
    RESP -->|No answer by expiry| EXP([Offer expired])
    RESP -->|Accept| ACC["Offer accepted<br/>checklist + first-days plan created"]
    ACC --> T[Candidate submits tasks:<br/>uploads, forms, policies]
    T --> V{HR reviews}
    V -->|Request changes| T
    V -->|Verify| P["HR saves buddy, Day-1 schedule<br/>and 30-60-90 plan (AI draft or template)"]
    P --> J{Mark as joined<br/>on/after joining date,<br/>or confirm early}
    J --> H([Hired 🎉<br/>after-joining tasks start])
```

Every step is written to `activity_events` (the History tab) and, where someone needs to act,
to `notifications` (the 🔔 bell).

## 3. Data model

Generated from the SQLAlchemy models in `backend/app/models.py` (`Base.metadata`).

```mermaid
erDiagram
    jobs {
        int id PK
        string title
        string department
        string location
        text description
        json required_skills
        json preferred_skills
        float min_experience_years
        string education_level
        json weights
        bool is_active
        datetime created_at
    }
    users {
        int id PK
        string email UK
        string password_hash
        enum role
        string full_name
        datetime created_at
    }
    candidates {
        int id PK
        string candidate_code UK
        string name
        string email UK
        string location
        float years_experience
        json education
        json skills
        json projects
        text resume_text
        int user_id FK, UK
        datetime created_at
    }
    notifications {
        int id PK
        int user_id FK
        text message
        string link_page
        bool is_read
        datetime created_at
    }
    applications {
        int id PK
        int candidate_id FK
        int job_id FK
        enum status
        json interview_questions
        int updated_by FK
        datetime created_at
        datetime updated_at
    }
    activity_events {
        int id PK
        int application_id FK
        int actor_user_id FK
        string event_type
        text message
        datetime created_at
    }
    offers {
        int id PK
        int application_id FK, UK
        string designation
        string department
        string work_location
        float annual_ctc
        date joining_date
        date offer_expiry_date
        int probation_months
        string reporting_manager
        text additional_terms
        text letter_text
        enum status
        text decline_reason
        int created_by FK
        datetime sent_at
        datetime responded_at
        datetime created_at
        datetime updated_at
    }
    onboarding_plans {
        int id PK
        int application_id FK, UK
        string buddy_name
        json day1_schedule
        json plan_30_60_90
        string source
        int updated_by FK
        datetime updated_at
    }
    onboarding_tasks {
        int id PK
        int application_id FK
        string title
        text description
        string category
        string owner
        string stage
        string action
        json details
        date due_date
        bool requires_upload
        bool requires_verification
        enum status
        text candidate_note
        text hr_comment
        string file_path
        string file_name
        datetime completed_at
        int verified_by FK
        string source
        int sort_order
    }
    users ||--o| candidates : "user_id"
    users ||--o{ notifications : "user_id"
    candidates ||--o{ applications : "candidate_id"
    jobs ||--o{ applications : "job_id"
    users ||--o{ applications : "updated_by"
    applications ||--o{ activity_events : "application_id"
    users ||--o{ activity_events : "actor_user_id"
    applications ||--o| offers : "application_id"
    users ||--o{ offers : "created_by"
    applications ||--o| onboarding_plans : "application_id"
    users ||--o{ onboarding_plans : "updated_by"
    applications ||--o{ onboarding_tasks : "application_id"
    users ||--o{ onboarding_tasks : "verified_by"
```
