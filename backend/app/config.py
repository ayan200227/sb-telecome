"""Environment-backed application settings with fail-closed production validation."""

from pathlib import Path

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str = "sqlite:///./sb_telecome.db"
    redis_url: str | None = None
    firmware_storage_dir: Path | None = None
    jwt_secret_key: str = Field(
        default="development-only-secret-change-before-production",
        min_length=32,
    )
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = Field(default=15, ge=5, le=60)

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @field_validator("app_env", mode="before")
    @classmethod
    def normalize_app_env(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"development", "test", "production"}:
            raise ValueError("APP_ENV must be development, test, or production.")
        return normalized

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        normalized = value.strip()
        if normalized.startswith("postgresql://"):
            return normalized.replace("postgresql://", "postgresql+psycopg://", 1)
        return normalized

    @field_validator("jwt_secret_key")
    @classmethod
    def reject_placeholder_secrets(cls, value: str) -> str:
        weak_values = {"change-me", "changeme", "secret", "password", "replace-this-with-a-unique-random-secret-at-least-32-chars"}
        if value.strip().lower() in weak_values:
            raise ValueError("JWT_SECRET_KEY must be a unique random secret, not a placeholder.")
        return value

    @field_validator("jwt_algorithm")
    @classmethod
    def enforce_supported_algorithm(cls, value: str) -> str:
        if value != "HS256":
            raise ValueError("Only HS256 is permitted by this deployment configuration.")
        return value

    @model_validator(mode="after")
    def require_production_infrastructure(self):
        if self.app_env.lower() == "production":
            if self.jwt_secret_key.strip() == "development-only-secret-change-before-production":
                raise ValueError("Production requires an explicitly configured JWT_SECRET_KEY.")
            if not self.database_url.startswith("postgresql+psycopg://"):
                raise ValueError("Production requires PostgreSQL; SQLite is not supported.")
            if not self.redis_url:
                raise ValueError("Production requires REDIS_URL for shared rate limiting.")
            if not self.firmware_storage_dir or not self.firmware_storage_dir.is_absolute():
                raise ValueError("Production requires an absolute persistent FIRMWARE_STORAGE_DIR.")
        return self


settings = Settings()
