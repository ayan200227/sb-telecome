"""Shared fixtures for the platform tests (in-memory SQLite, admin and customer helpers)."""

import json
import secrets
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import app
from app.models import User
from app.router_commands import request_signature
from app.security import hash_password

ADMIN_EMAIL, ADMIN_PASSWORD = "admin@example.com", "a-long-test-password"


@pytest.fixture()
def api():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        with Session() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    with Session() as session:
        session.add(User(email=ADMIN_EMAIL, password_hash=hash_password(ADMIN_PASSWORD), is_admin=True))
        session.commit()
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, Session=Session)
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def login(client, email, password) -> dict:
    r = client.post("/auth/token", data={"username": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["access_token"]}


@pytest.fixture()
def admin(api):
    return login(api.client, ADMIN_EMAIL, ADMIN_PASSWORD)


def register_customer(client, email="cust@example.com", password="customer-password-1") -> dict:
    r = client.post("/customers/register", json={"email": email, "password": password, "full_name": "Test Customer", "phone": "+8801700000000"})
    assert r.status_code == 201, r.text
    return login(client, email, password)


def make_plan(client, admin, **overrides) -> dict:
    body = {"name": "1 Hour", "price_paisa": 2000, "duration_minutes": 60, "device_limit": 1, **overrides}
    r = client.post("/hotspot/plans", json=body, headers=admin)
    assert r.status_code == 201, r.text
    return r.json()


def make_model(client, admin, **overrides) -> dict:
    body = {"vendor": "TP-Link", "model": "Archer C7", "hardware_revision": "v2", "openwrt_target": "ath79/generic", "profile": "tplink_archer-c7-v2", **overrides}
    r = client.post("/router-models", json=body, headers=admin)
    assert r.status_code == 201, r.text
    return r.json()


def make_device(client, admin, model_id=None, mac="aa:bb:cc:dd:ee:01", name="Router 1") -> dict:
    model_id = model_id or make_model(client, admin)["id"]
    r = client.post("/router-devices", json={"router_model_id": model_id, "name": name, "hardware_id": mac}, headers=admin)
    assert r.status_code == 201, r.text
    return r.json()


def make_voucher(client, admin, plan_id, **overrides) -> str:
    r = client.post("/hotspot/vouchers", json={"plan_id": plan_id, "quantity": 1, **overrides}, headers=admin)
    assert r.status_code == 201, r.text
    return r.json()[0]["code"]


def signed_headers(device: dict, method: str, path: str, body: dict | None = None, *, timestamp=None, nonce=None):
    """Build the headers a real router agent would send; returns (headers, raw_body)."""
    raw = json.dumps(body).encode() if body is not None else b""
    ts = int(time.time()) if timestamp is None else timestamp
    nonce = nonce or secrets.token_hex(16)
    sig = request_signature(bytes.fromhex(device["device_secret_hex"]), method, path, ts, nonce, raw)
    headers = {"X-Router-Id": str(device["id"]), "X-Timestamp": str(ts), "X-Nonce": nonce, "X-Signature": sig}
    if body is not None:
        headers["Content-Type"] = "application/json"
    return headers, raw


def agent_call(client, device, method, path, body=None, **kw):
    headers, raw = signed_headers(device, method, path, body, **kw)
    return client.request(method, path, headers=headers, content=raw)
