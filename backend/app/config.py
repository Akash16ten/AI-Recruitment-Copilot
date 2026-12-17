"""Application settings (environment variables / .env) and JSON config loaders."""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
CONFIG_DIR = BACKEND_DIR / "config"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(PROJECT_ROOT / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = f"sqlite:///{BACKEND_DIR / 'recruitment.db'}"
    jwt_secret: str = Field(min_length=32)
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.5-flash-lite"
    ai_timeout_seconds: int = 20
    resume_max_mb: float = 5.0
    upload_dir: str = str(BACKEND_DIR / "uploads")  # onboarding documents (fictional only)
    upload_max_mb: float = 5.0
    cors_origins: str = ""
    seed_on_startup: bool = True
    show_demo_credentials: bool = True

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


@lru_cache
def load_json_config(filename: str) -> Any:
    """Load a JSON file from backend/config (cached; callers must not mutate the result)."""
    with (CONFIG_DIR / filename).open(encoding="utf-8") as f:
        return json.load(f)
