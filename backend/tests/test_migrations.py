"""Database migration smoke tests."""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings

BACKEND_DIR = Path(__file__).resolve().parents[1]


def test_production_settings_require_infrastructure_and_use_psycopg():
    settings = Settings(
        app_env=" production ",
        database_url="postgresql://user:pass@localhost/db",
        redis_url="redis://localhost/0",
        firmware_storage_dir=Path("/var/lib/sb-telecome/firmware"),
        jwt_secret_key="a-unique-production-secret-with-more-than-32-chars",
    )
    assert settings.app_env == "production"
    assert settings.database_url == "postgresql+psycopg://user:pass@localhost/db"

    with pytest.raises(ValidationError, match="explicitly configured JWT_SECRET_KEY"):
        Settings(
            app_env="production",
            database_url="postgresql://user:pass@localhost/db",
            redis_url="redis://localhost/0",
            firmware_storage_dir=Path("/var/lib/sb-telecome/firmware"),
            jwt_secret_key="development-only-secret-change-before-production",
        )

    with pytest.raises(ValidationError, match="absolute persistent FIRMWARE_STORAGE_DIR"):
        Settings(
            app_env="production",
            database_url="postgresql://user:pass@localhost/db",
            redis_url="redis://localhost/0",
            firmware_storage_dir=Path("./firmware"),
            jwt_secret_key="a-unique-production-secret-with-more-than-32-chars",
        )


def test_fresh_database_migrates_and_matches_models(tmp_path):
    database_path = tmp_path / "migration-test.db"
    environment = os.environ.copy()
    environment.update(
        APP_ENV="test",
        DATABASE_URL=f"sqlite:///{database_path}",
        JWT_SECRET_KEY="migration-tests-only-secret-012345678901234567",
        PYTHONPATH=str(BACKEND_DIR),
    )

    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        [sys.executable, "-m", "alembic", "check"],
        cwd=BACKEND_DIR,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )

    with sqlite3.connect(database_path) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert {
        "alembic_version",
        "users",
        "refresh_sessions",
        "router_models",
        "firmware_artifacts",
        "hotspot_plans",
        "hotspot_vouchers",
    } <= tables
