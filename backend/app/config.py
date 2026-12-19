"""Environment-backed application settings."""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    database_url: str = "sqlite:///./sb_telecome.db"
    # No built-in fallback: every environment must provide its own secret.
    jwt_secret_key: str = Field(min_length=32)
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = Field(default=30, ge=5, le=1440)

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    

settings = Settings()
