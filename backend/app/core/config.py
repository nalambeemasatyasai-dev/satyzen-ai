"""Application configuration loaded from environment variables."""
from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Centralized, validated runtime settings for Satyzen AI."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "Satyzen AI"
    app_env: str = "development"
    debug: bool = True
    frontend_url: str = "http://localhost:5173"
    backend_url: str = "http://localhost:8000"

    # PostgreSQL database connection URL (asyncpg async driver)
    database_url: str = "postgresql+asyncpg://satyzen:satyzen_dev_password@localhost:5432/satyzen_ai"

    # JWT Authentication
    jwt_secret_key: str = Field(default="dev-only-change-me-in-production-satyzen-secret-key-2026")
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 1440

    # Fernet Encryption Key (32 url-safe base64-encoded bytes) for OAuth tokens & secrets
    encryption_key: str = ""

    # AI Provider settings (Groq default + configurable provider)
    llm_provider: str = "groq"
    groq_api_key: str = ""
    groq_default_model: str = "openai/gpt-oss-120b"

    # Optional OpenAI-compatible provider
    openai_compatible_base_url: str = ""
    openai_compatible_api_key: str = ""
    openai_compatible_model: str = ""

    # Google OAuth 2.0 (Gmail + Google Calendar)
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/v1/integrations/google/callback"

    # Background Scheduler
    scheduler_timezone: str = "UTC"
    scheduler_enabled: bool = True

    @property
    def cors_origins(self) -> List[str]:
        origins = {
            self.frontend_url.rstrip("/"),
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
        }
        return sorted(origins)

    @property
    def is_groq_configured(self) -> bool:
        key = self.groq_api_key.strip()
        return bool(key) and not key.startswith("gsk_your_")

    @property
    def is_google_configured(self) -> bool:
        cid = self.google_client_id.strip()
        csec = self.google_client_secret.strip()
        return (
            bool(cid)
            and bool(csec)
            and not cid.startswith("your_google_")
            and not csec.startswith("your_google_")
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
