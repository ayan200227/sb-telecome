"""API smoke, authorization, and token-lifecycle tests."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth import get_current_user
from app.database import Base, get_db
from app.main import app
from app.models import User
from app.security import hash_password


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
    with TestingSession() as session:
        session.add(User(email="admin@example.com", password_hash=hash_password("a-long-test-password"), is_admin=True))
        session.commit()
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
        id=2, email="operator@example.com", password_hash="not-used", is_admin=False
    )
    response = client.get("/router-models")
    assert response.status_code == 403
    app.dependency_overrides.pop(get_current_user, None)


def test_admin_can_register_exact_hardware_revision(client):
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="admin@example.com", password_hash="not-used", is_admin=True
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
    app.dependency_overrides.pop(get_current_user, None)


def test_refresh_token_rotates_and_old_token_is_rejected(client):
    login = client.post("/auth/token", data={"username": "admin@example.com", "password": "a-long-test-password"})
    assert login.status_code == 200
    original = login.json()
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {original['access_token']}"}).status_code == 200

    rotated = client.post("/auth/refresh", json={"refresh_token": original["refresh_token"]})
    assert rotated.status_code == 200
    assert rotated.json()["refresh_token"] != original["refresh_token"]
    assert client.post("/auth/refresh", json={"refresh_token": original["refresh_token"]}).status_code == 401
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {original['access_token']}"}).status_code == 401
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {rotated.json()['access_token']}"}).status_code == 200


def test_logout_revokes_current_session(client):
    login = client.post("/auth/token", data={"username": "admin@example.com", "password": "a-long-test-password"})
    access = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {access}"}
    logout = client.post("/auth/logout", headers=headers)
    assert logout.status_code == 204
    assert client.get("/auth/me", headers=headers).status_code == 401


def test_hotspot_plan_and_voucher_admin_workflow(client):
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="admin@example.com", password_hash="not-used", is_admin=True
    )
    plan = client.post("/hotspot/plans", json={
        "name": "Daily 5 Mbps",
        "price_paisa": 10000,
        "duration_minutes": 1440,
        "download_kbps": 5120,
        "upload_kbps": 1024,
        "data_limit_mb": 2048,
        "device_limit": 1,
    })
    assert plan.status_code == 201
    plan_id = plan.json()["id"]

    duplicate = client.post("/hotspot/plans", json={
        "name": "Daily 5 Mbps",
        "price_paisa": 10000,
        "duration_minutes": 1440,
    })
    assert duplicate.status_code == 409

    issued = client.post("/hotspot/vouchers", json={"plan_id": plan_id, "quantity": 3})
    assert issued.status_code == 201
    codes = [item["code"] for item in issued.json()]
    assert len(codes) == 3
    assert len(set(codes)) == 3
    assert all(code.startswith("SB-") for code in codes)

    listed = client.get(f"/hotspot/vouchers?plan_id={plan_id}")
    assert listed.status_code == 200
    assert len(listed.json()) == 3
    app.dependency_overrides.pop(get_current_user, None)


def test_hotspot_management_requires_admin(client):
    assert client.get("/hotspot/plans").status_code == 401
    app.dependency_overrides[get_current_user] = lambda: User(
        id=2, email="staff@example.com", password_hash="not-used", is_admin=False
    )
    assert client.get("/hotspot/plans").status_code == 403
    app.dependency_overrides.pop(get_current_user, None)


def test_business_registration_creates_pending_tenant_and_owner(client):
    response = client.post("/businesses/register", json={
        "business_name": "North Star Telecom",
        "contact_phone": "01700000000",
        "email": "owner@northstar.example",
        "password": "a-long-business-password",
    })
    assert response.status_code == 201
    assert response.json()["status"] == "pending"
    assert response.json()["slug"] == "north-star-telecom"

    duplicate = client.post("/businesses/register", json={
        "business_name": "Another Business",
        "contact_phone": "01700000001",
        "email": "owner@northstar.example",
        "password": "another-long-password",
    })
    assert duplicate.status_code == 409


def test_only_platform_admin_can_approve_business_and_owner_sees_own_tenant(client):
    registered = client.post("/businesses/register", json={
        "business_name": "River Telecom",
        "contact_phone": "01700000002",
        "email": "river@business.example",
        "password": "a-long-business-password",
    })
    business_id = registered.json()["id"]

    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="admin@example.com", password_hash="not-used", is_admin=True
    )
    listed = client.get("/businesses?business_status=pending")
    assert listed.status_code == 200
    assert any(item["id"] == business_id for item in listed.json())

    approved = client.patch(f"/businesses/{business_id}/status", json={"status": "approved"})
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    app.dependency_overrides.pop(get_current_user, None)

    # A normal authenticated owner can see their own membership, but cannot approve tenants.
    app.dependency_overrides[get_current_user] = lambda: User(
        id=2, email="river@business.example", password_hash="not-used", is_admin=False
    )
    mine = client.get("/businesses/me")
    assert mine.status_code == 200
    assert [item["id"] for item in mine.json()] == [business_id]
    denied = client.patch(f"/businesses/{business_id}/status", json={"status": "suspended"})
    assert denied.status_code == 403
    app.dependency_overrides.pop(get_current_user, None)


def test_bangla_business_name_is_accepted(client):
    response = client.post("/businesses/register", json={
        "business_name": "এস বি টেলিকম",
        "contact_phone": "01700000003",
        "email": "bangla@business.example",
        "password": "a-long-business-password",
    })
    assert response.status_code == 201
    assert response.json()["name"] == "এস বি টেলিকম"
    assert response.json()["slug"].startswith("business-")


def test_business_owner_cannot_login_until_approved_and_is_blocked_when_suspended(client):
    registered = client.post("/businesses/register", json={
        "business_name": "Secure Telecom",
        "contact_phone": "01700000004",
        "email": "secure@business.example",
        "password": "a-long-business-password",
    })
    assert registered.status_code == 201
    business_id = registered.json()["id"]
    credentials = {"username": "secure@business.example", "password": "a-long-business-password"}

    # Pending tenants must not receive access tokens.
    assert client.post("/auth/token", data=credentials).status_code == 403

    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="admin@example.com", password_hash="not-used", is_admin=True
    )
    approved = client.patch(f"/businesses/{business_id}/status", json={"status": "approved"})
    assert approved.status_code == 200
    app.dependency_overrides.pop(get_current_user, None)

    login = client.post("/auth/token", data=credentials)
    assert login.status_code == 200
    access = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {access}"}
    assert client.get("/auth/me", headers=headers).status_code == 200

    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="admin@example.com", password_hash="not-used", is_admin=True
    )
    suspended = client.patch(f"/businesses/{business_id}/status", json={"status": "suspended"})
    assert suspended.status_code == 200
    app.dependency_overrides.pop(get_current_user, None)

    # Existing access tokens are rejected immediately after tenant suspension.
    assert client.get("/auth/me", headers=headers).status_code == 401
    assert client.post("/auth/refresh", json={"refresh_token": login.json()["refresh_token"]}).status_code == 401

def test_business_phone_validation_counts_digits_and_rejects_letters(client):
    valid = client.post("/businesses/register", json={
        "business_name": "Phone Validation Telecom",
        "contact_phone": "+880 (170) 000-0005",
        "email": "phone-validation@business.example",
        "password": "a-long-business-password",
    })
    assert valid.status_code == 201
    assert valid.json()["contact_phone"] == "+880 (170) 000-0005"

    too_short = client.post("/businesses/register", json={
        "business_name": "Short Phone Telecom",
        "contact_phone": "1234567",
        "email": "short-phone@business.example",
        "password": "a-long-business-password",
    })
    assert too_short.status_code == 422

    invalid_chars = client.post("/businesses/register", json={
        "business_name": "Invalid Phone Telecom",
        "contact_phone": "01700abc000",
        "email": "invalid-phone@business.example",
        "password": "a-long-business-password",
    })
    assert invalid_chars.status_code == 422


def test_business_name_whitespace_is_normalized(client):
    response = client.post("/businesses/register", json={
        "business_name": "  North   Star   Telecom  ",
        "contact_phone": "01700000006",
        "email": "normalized-name@business.example",
        "password": "a-long-business-password",
    })
    assert response.status_code == 201
    assert response.json()["name"] == "North Star Telecom"


def test_payment_intent_requires_admin_and_signed_callback_is_idempotent(client, monkeypatch):
    assert client.post("/payments/intents", json={"provider":"bkash","amount_paisa":2500}).status_code == 401
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="admin@example.com", password_hash="not-used", is_admin=True
    )
    created = client.post("/payments/intents", json={"provider":"bkash","amount_paisa":2500})
    assert created.status_code == 201
    invoice = created.json()["invoice_ref"]
    assert created.json()["status"] == "pending"
    qr = client.get(f"/payments/{invoice}/qr.svg")
    assert qr.status_code == 200
    assert "image/svg+xml" in qr.headers["content-type"]
    assert b"<svg" in qr.content
    app.dependency_overrides.pop(get_current_user, None)

    monkeypatch.setenv("PAYMENT_WEBHOOK_SECRET", "test-webhook-secret-12345678901234567890")
    import hashlib
    import hmac
    canonical = f"{invoice}|provider-tx-0001|2500|paid"
    signature = hmac.new(
        b"test-webhook-secret-12345678901234567890",
        canonical.encode(),
        hashlib.sha256,
    ).hexdigest()
    payload = {
        "invoice_ref": invoice,
        "transaction_id": "provider-tx-0001",
        "amount_paisa": 2500,
        "status": "paid",
    }
    first = client.post("/payments/bkash/webhook", json=payload, headers={"X-SB-Signature": signature})
    assert first.status_code == 200
    assert first.json()["status"] == "paid"

    replay = client.post("/payments/bkash/webhook", json=payload, headers={"X-SB-Signature": signature})
    assert replay.status_code == 200
    assert replay.json()["status"] == "paid"

    changed_amount = {**payload, "amount_paisa": 2501}
    changed_canonical = f"{invoice}|provider-tx-0001|2501|paid"
    changed_signature = hmac.new(
        b"test-webhook-secret-12345678901234567890",
        changed_canonical.encode(),
        hashlib.sha256,
    ).hexdigest()
    mismatch = client.post(
        "/payments/bkash/webhook",
        json=changed_amount,
        headers={"X-SB-Signature": changed_signature},
    )
    assert mismatch.status_code == 409


def test_payment_callback_rejects_invalid_signature(client, monkeypatch):
    monkeypatch.setenv("PAYMENT_WEBHOOK_SECRET", "test-webhook-secret-12345678901234567890")
    response = client.post(
        "/payments/bkash/webhook",
        json={"invoice_ref":"SBP-ABCDEFGH123456789012","transaction_id":"tx-001","amount_paisa":100,"status":"paid"},
        headers={"X-SB-Signature":"bad-signature"},
    )
    assert response.status_code == 401


def test_network_node_one_time_enrollment_heartbeat_and_revoke(client):
    registered = client.post("/businesses/register", json={
        "business_name": "Node Test ISP",
        "contact_phone": "01700000008",
        "email": "node-owner@business.example",
        "password": "a-long-business-password",
    })
    business_id = registered.json()["id"]
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="admin@example.com", password_hash="not-used", is_admin=True
    )
    approved = client.patch(f"/businesses/{business_id}/status", json={"status": "approved"})
    assert approved.status_code == 200

    created = client.post("/network/nodes/enrollment", json={
        "business_id": business_id,
        "node_name": "Branch MikroTik",
        "vendor": "mikrotik",
        "model": "hEX",
        "hardware_revision": "v1",
        "management_protocol": "routeros_rest",
    })
    assert created.status_code == 201
    enrollment = created.json()["enrollment_token"]
    node_id = created.json()["node_id"]

    enrolled = client.post("/network/nodes/enroll", json={
        "enrollment_token": enrollment,
        "firmware_version": "RouterOS 7",
    })
    assert enrolled.status_code == 200
    node_token = enrolled.json()["node_token"]
    assert client.post("/network/nodes/enroll", json={"enrollment_token": enrollment}).status_code == 401

    heartbeat = client.post(
        f"/network/nodes/{node_id}/heartbeat",
        json={"uptime_seconds": 3600, "cpu_percent": 12.5, "memory_percent": 44, "wan_status": "online"},
        headers={"Authorization": f"Bearer {node_token}"},
    )
    assert heartbeat.status_code == 200
    assert heartbeat.json()["status"] == "online"
    assert client.post(
        f"/network/nodes/{node_id}/heartbeat",
        json={"uptime_seconds": 10},
        headers={"Authorization": "Bearer wrong-token"},
    ).status_code == 401

    listed = client.get("/network/nodes")
    assert listed.status_code == 200
    assert any(node["id"] == node_id and node["vendor"] == "mikrotik" for node in listed.json())
    revoked = client.delete(f"/network/nodes/{node_id}")
    assert revoked.status_code == 204
    assert client.post(
        f"/network/nodes/{node_id}/heartbeat",
        json={"uptime_seconds": 3601},
        headers={"Authorization": f"Bearer {node_token}"},
    ).status_code == 401
    app.dependency_overrides.pop(get_current_user, None)
