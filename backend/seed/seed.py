"""Idempotent database seeder. Reads all content from seed_data.json.

Run manually from the backend/ folder:  python -m seed.seed
"""

import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import hash_password
from app.database import Base, SessionLocal, engine
from datetime import date, datetime, timedelta, timezone

from app.models import Application, ApplicationStatus, Candidate, Job, Offer, OfferStatus, Role, User
from app.services.offers import render_letter

SEED_FILE = Path(__file__).resolve().parent / "seed_data.json"
logger = logging.getLogger(__name__)


@lru_cache
def load_seed_data() -> dict[str, Any]:
    with SEED_FILE.open(encoding="utf-8") as f:
        return json.load(f)


def load_demo_credentials() -> list[dict[str, str]]:
    return [
        {"role": u["role"], "email": u["email"], "password": u["password"]}
        for u in load_seed_data()["users"]
    ]


def seed_if_empty(db: Session) -> bool:
    """Insert seed data only when the users table is empty. Returns True if data was added."""
    if db.scalar(select(User.id).limit(1)) is not None:
        logger.info("Seed skipped: database already has data.")
        return False

    data = load_seed_data()
    users = {
        u["email"]: User(
            email=u["email"].strip().lower(),
            password_hash=hash_password(u["password"]),
            role=Role(u["role"]),
            full_name=u["full_name"],
        )
        for u in data["users"]
    }
    jobs = {j["title"]: Job(**j) for j in data["jobs"]}
    candidates = {c["candidate_code"]: Candidate(**c) for c in data["candidates"]}

    # Insert unlinked rows first so IDs follow seed-file order (relationship cascades
    # would otherwise reorder inserts), then link everything by ID.
    db.add_all([*users.values(), *jobs.values(), *candidates.values()])
    db.flush()

    for u in data["users"]:
        if code := u.get("candidate_code"):
            candidates[code].user_id = users[u["email"]].id
    applications = [
        Application(
            candidate_id=candidates[a["candidate_code"]].id, job_id=jobs[a["job_title"]].id
        )
        for a in data["applications"]
    ]
    db.add_all(applications)
    db.flush()
    recruiter = next(u for u in users.values() if u.role == Role.RECRUITER)
    for spec in data.get("offers", []):
        _seed_offer(db, spec, candidates, jobs, recruiter)
    db.commit()
    logger.info(
        "Seeded %d users, %d jobs, %d candidates, %d applications.",
        len(users), len(jobs), len(candidates), len(applications),
    )
    return True


def _seed_offer(
    db: Session, spec: dict[str, Any], candidates: dict[str, Candidate], jobs: dict[str, Job], recruiter: User
) -> None:
    """A ready-made offer (and, once accepted, its onboarding) so the demo works instantly."""
    candidate, job = candidates[spec["candidate_code"]], jobs[spec["job_title"]]
    application = db.scalar(
        select(Application).where(Application.candidate_id == candidate.id, Application.job_id == job.id)
    )
    today = date.today()
    values = {
        "designation": job.title,
        "department": job.department,
        "work_location": job.location,
        "annual_ctc": spec["annual_ctc"],
        "joining_date": today + timedelta(days=spec["joining_in_days"]),
        "offer_expiry_date": today + timedelta(days=spec["expires_in_days"]),
        "probation_months": spec["probation_months"],
        "reporting_manager": spec["reporting_manager"],
        "additional_terms": spec["additional_terms"],
    }
    sent_at = datetime.now(timezone.utc) - timedelta(days=spec["sent_days_ago"])
    offer = Offer(
        application=application, **values, created_by=recruiter.id,
        letter_text=render_letter(values, candidate.name, today - timedelta(days=spec["sent_days_ago"])),
        status=OfferStatus(spec["status"]), sent_at=sent_at,
        responded_at=sent_at + timedelta(days=1) if spec["status"] != "Sent" else None,
    )
    db.add(offer)
    application.status = ApplicationStatus.OFFERED
    application.updater = recruiter
    db.flush()
    if offer.status == OfferStatus.ACCEPTED:
        from app.services.onboarding import seed_progress, start_onboarding

        start_onboarding(db, application)
        seed_progress(db, application, spec)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_if_empty(db)


if __name__ == "__main__":
    main()
