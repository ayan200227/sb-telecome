"""Environment-backed application settings."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str = "sqlite:///./sb_telecome.db"
    jwt_secret_key: str = "CHANGE-ME-BEFORE-DEPLOYMENT-USE-A-LONG-RANDOM-SECRET"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 30

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()

if settings.app_env.lower() == "production" and settings.jwt_secret_key.startswith("CHANGE-ME"):
    raise RuntimeError("Set a strong JWT_SECRET_KEY before running in production.")
