"""Environment-backed application settings with fail-closed production validation."""

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str = "sqlite:///./sb_telecome.db"
    redis_url: str | None = None
    jwt_secret_key: str = Field(min_length=32)
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = Field(default=15, ge=5, le=60)
    # Master secret for deriving per-router signing keys (falls back to the JWT secret outside production).
    router_master_key: str | None = Field(default=None, min_length=32)
    # Payments stay disabled until a merchant webhook secret is configured and this flag is set.
    payments_enabled: bool = False
    payment_webhook_secret: str | None = Field(default=None, min_length=32)
    session_sweep_seconds: int = Field(default=30, ge=0, le=3600)
    firmware_artifact_dir: str = "./firmware_artifacts"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @field_validator("jwt_secret_key")
    @classmethod
    def reject_placeholder_secrets(cls, value: str) -> str:
        weak_values = {"change-me", "changeme", "secret", "password", "replace-this-with-a-unique-random-secret-at-least-32-chars"}
        if value.strip().lower() in weak_values:
            raise ValueError("JWT_SECRET_KEY must be a unique random secret, not a placeholder.")
        return value

    @field_validator("router_master_key")
    @classmethod
    def reject_placeholder_router_key(cls, value: str | None) -> str | None:
        if value is not None and value.strip().lower().startswith("replace-"):
            raise ValueError("ROUTER_MASTER_KEY must be a unique random secret, not a placeholder.")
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
            if not self.database_url.startswith(("postgresql://", "postgresql+psycopg://")):
                raise ValueError("Production requires PostgreSQL; SQLite is not supported.")
            if not self.redis_url:
                raise ValueError("Production requires REDIS_URL for shared rate limiting.")
            if not self.router_master_key or self.router_master_key == self.jwt_secret_key:
                raise ValueError("Production requires a ROUTER_MASTER_KEY distinct from JWT_SECRET_KEY.")
        if self.payments_enabled and not self.payment_webhook_secret:
            raise ValueError("PAYMENTS_ENABLED requires PAYMENT_WEBHOOK_SECRET.")
        return self


settings = Settings()
