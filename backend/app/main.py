"""FastAPI application: CORS, routers, and startup (create tables + seed if empty)."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.database import Base, SessionLocal, engine
from app.routers import applications, auth, candidates, jobs, me, offers, onboarding, resume, tracker
from app.services.scoring import InvalidWeightsError
from seed.seed import seed_if_empty

logging.basicConfig(level=logging.INFO)


def _prepare_upload_dir() -> None:
    """Create UPLOAD_DIR (default backend/uploads) so the first onboarding upload works."""
    path = Path(get_settings().upload_dir)
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        logging.getLogger(__name__).warning("UPLOAD_DIR %s is not writable; onboarding uploads will fail", path)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    Base.metadata.create_all(bind=engine)
    _prepare_upload_dir()
    if get_settings().seed_on_startup:
        with SessionLocal() as db:
            seed_if_empty(db)
    yield


app = FastAPI(title="AI Recruitment Copilot API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origin_list,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(jobs.router)
app.include_router(candidates.router)
app.include_router(applications.router)
app.include_router(resume.router)
app.include_router(me.router)
app.include_router(offers.router)
app.include_router(onboarding.router)
app.include_router(tracker.router)


@app.exception_handler(InvalidWeightsError)
def invalid_weights_handler(_request: Request, exc: InvalidWeightsError) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={"detail": f"This job's scoring setup needs fixing: {exc}"},
    )


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    return {"status": "ok"}
