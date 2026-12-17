"""Test setup: point the app at a throwaway SQLite DB before anything imports app.*."""

import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

_TEST_DB = Path(tempfile.mkdtemp()) / "test.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB}"
os.environ["JWT_SECRET"] = "test-only-secret-key-that-is-at-least-32-chars"
os.environ["SEED_ON_STARTUP"] = "true"
os.environ["SHOW_DEMO_CREDENTIALS"] = "true"
os.environ["GEMINI_API_KEY"] = ""  # tests never call the real AI provider
os.environ["UPLOAD_DIR"] = str(_TEST_DB.parent / "uploads")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from seed.seed import load_demo_credentials, seed_if_empty  # noqa: E402



@pytest.fixture(autouse=True, scope="module")
def fresh_database() -> None:
    """Every test module starts from the seed state (users keep the same ids, so tokens stay valid)."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_if_empty(db)


@pytest.fixture(scope="session")
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:  # runs startup: create tables + seed
        yield test_client


def _credentials_for(role: str) -> dict[str, str]:
    cred = next(c for c in load_demo_credentials() if c["role"] == role)
    return {"email": cred["email"], "password": cred["password"]}


@pytest.fixture(scope="session")
def recruiter_credentials() -> dict[str, str]:
    return _credentials_for("recruiter")


@pytest.fixture(scope="session")
def candidate_credentials() -> dict[str, str]:
    return _credentials_for("candidate")


def _auth_header(client: TestClient, credentials: dict[str, str]) -> dict[str, str]:
    token = client.post("/auth/login", json=credentials).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="session")
def recruiter_headers(client: TestClient, recruiter_credentials: dict[str, str]) -> dict[str, str]:
    return _auth_header(client, recruiter_credentials)


@pytest.fixture(scope="session")
def candidate_headers(client: TestClient, candidate_credentials: dict[str, str]) -> dict[str, str]:
    return _auth_header(client, candidate_credentials)


@pytest.fixture(scope="session")
def sample_resume_pdf() -> bytes:
    return (Path(__file__).resolve().parents[2] / "sample_data" / "sample_resume.pdf").read_bytes()
