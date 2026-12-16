"""
Cafind Backend — Application Settings
======================================
All configuration is loaded from environment variables (or a .env file).
Pydantic-Settings validates types and raises on startup if required vars
are missing — fail-fast is intentional.
"""

from functools import lru_cache
from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional

class Settings(BaseSettings):
    BACKEND_URL: Optional[str] = "http://127.0.0.1:8000"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore"
    )

    # ── Database ──────────────────────────────────────────────────────────────
    # Must use the asyncpg driver scheme:
    # postgresql+asyncpg://<user>:<pass>@<host>:<port>/<db>
    DATABASE_URL: str

    # ── Admin Security ────────────────────────────────────────────────────────
    # Sent by the Playwright scraper in the X-API-Key header.
    ADMIN_API_KEY: str
    FCM_PROJECT_ID: Optional[str] = None
    FCM_DEMO_DEVICE_TOKEN: Optional[SecretStr] = None
    FCM_ACCESS_TOKEN: Optional[SecretStr] = None

    # ── Application ───────────────────────────────────────────────────────────
    APP_ENV: str = "development"
    PORT: int = 8000
    # Optional interpreter with machine_learning/requirements.txt installed.
    ML_PYTHON: Optional[str] = None
    ML_EVALUATION_DATA_DIR: Optional[str] = None

    # ── CORS ──────────────────────────────────────────────────────────────────
    # Accepts "*" (wildcard) or a comma-separated list of origins.
    ALLOWED_ORIGINS: str = "*"

    @field_validator("DATABASE_URL")
    @classmethod
    def validate_database_url(cls, v: str) -> str:
        if not v.startswith("postgresql+asyncpg://"):
            raise ValueError(
                "DATABASE_URL must use the asyncpg driver. "
                "Example: postgresql+asyncpg://user:pass@localhost:5432/cafind"
            )
        return v

    @property
    def origins_list(self) -> list[str]:
        """Return ALLOWED_ORIGINS as a Python list for FastAPI's CORSMiddleware."""
        if self.ALLOWED_ORIGINS == "*":
            return ["*"]
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",")]

    @property
    def is_production(self) -> bool:
        return self.APP_ENV.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    """
    Cached settings singleton.
    Use `get_settings()` everywhere instead of importing `settings` directly
    so the cache can be overridden in tests via `get_settings.cache_clear()`.
    """
    return Settings()


# Convenience alias — use in non-DI contexts (e.g., alembic/env.py)
settings = get_settings()
