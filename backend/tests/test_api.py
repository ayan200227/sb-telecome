"""API smoke and router-catalog authorization tests."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth import get_current_user
from app.database import Base, get_db
from app.main import app
from app.models import User


@pytest.fixture()
def client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        with TestingSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def test_health_endpoint(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_security_headers_are_present(client):
    response = client.get("/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["cache-control"] == "no-store"


def test_router_catalog_requires_authentication(client):
    response = client.get("/router-models")
    assert response.status_code == 401


def test_non_admin_cannot_read_router_catalog(client):
    app.dependency_overrides[get_current_user] = lambda: User(
        id=2, email="operator@example.test", password_hash="not-used", is_admin=False
    )
    response = client.get("/router-models")
    assert response.status_code == 403


def test_admin_can_register_exact_hardware_revision(client):
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="admin@example.test", password_hash="not-used", is_admin=True
    )
    payload = {
        "vendor": "Example",
        "model": "Router X",
        "hardware_revision": "v1",
        "openwrt_target": "ramips/mt7621",
        "profile": "example_router-x",
    }
    created = client.post("/router-models", json=payload)
    assert created.status_code == 201
    assert created.json()["supported"] is False

    duplicate = client.post("/router-models", json=payload)
    assert duplicate.status_code == 409

    listed = client.get("/router-models")
    assert listed.status_code == 200
    assert len(listed.json()) == 1
