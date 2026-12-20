"""API smoke, authorization, and token-lifecycle tests."""

import hashlib
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth import get_current_user
from app.config import settings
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


def test_admin_interface_is_served_with_a_restrictive_csp(client):
    response = client.get("/admin")
    assert response.status_code == 200
    assert "Admin dashboard" in response.text
    assert "Device licenses" in response.text
    assert "Generate claim code" in response.text
    assert "script-src 'self'" in response.headers["content-security-policy"]

    script = client.get("/admin/assets/admin.js")
    stylesheet = client.get("/admin/assets/admin.css")
    assert script.status_code == stylesheet.status_code == 200
    assert "localStorage" not in script.text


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


def test_voucher_redeems_once_and_cannot_be_reused(client):
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="admin@example.com", password_hash="not-used", is_admin=True
    )
    plan = client.post("/hotspot/plans", json={
        "name": "Hourly 10 Mbps",
        "price_paisa": 5000,
        "duration_minutes": 60,
        "download_kbps": 10240,
        "upload_kbps": 2048,
    })
    assert plan.status_code == 201

    expires_at = (datetime.now(timezone(timedelta(hours=5, minutes=30))) + timedelta(days=1)).isoformat()
    issued = client.post("/hotspot/vouchers", json={
        "plan_id": plan.json()["id"],
        "quantity": 1,
        "expires_at": expires_at,
    })
    assert issued.status_code == 201
    code = issued.json()[0]["code"]

    assert client.patch(f"/hotspot/plans/{plan.json()['id']}", json={"is_active": False}).status_code == 200
    unavailable = client.post("/hotspot/vouchers/redeem", json={"code": code})
    assert unavailable.status_code == 409
    assert client.patch(f"/hotspot/plans/{plan.json()['id']}", json={"is_active": True}).status_code == 200

    redeemed = client.post("/hotspot/vouchers/redeem", json={
        "code": code,
        "customer_reference": "Customer 1",
    })
    assert redeemed.status_code == 200
    assert redeemed.json()["code"] == code
    assert redeemed.json()["plan"]["name"] == "Hourly 10 Mbps"

    reused = client.post("/hotspot/vouchers/redeem", json={"code": code})
    assert reused.status_code == 409
    app.dependency_overrides.pop(get_current_user, None)


def test_admin_can_update_router_and_plan(client):
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="admin@example.com", password_hash="not-used", is_admin=True
    )
    router = client.post("/router-models", json={
        "vendor": "Example",
        "model": "Router Y",
        "hardware_revision": "v2",
        "openwrt_target": "ramips/mt7621",
        "profile": "example_router-y",
    })
    assert router.status_code == 201
    updated_router = client.patch(f"/router-models/{router.json()['id']}", json={
        "supported": True,
        "notes": "Verified candidate profile",
    })
    assert updated_router.status_code == 200
    assert updated_router.json()["supported"] is True

    plan = client.post("/hotspot/plans", json={
        "name": "Original Plan",
        "price_paisa": 2500,
        "duration_minutes": 30,
    })
    assert plan.status_code == 201
    updated_plan = client.patch(f"/hotspot/plans/{plan.json()['id']}", json={
        "price_paisa": 3000,
        "is_active": False,
    })
    assert updated_plan.status_code == 200
    assert updated_plan.json()["price_paisa"] == 3000
    assert updated_plan.json()["is_active"] is False
    app.dependency_overrides.pop(get_current_user, None)


def test_update_rejects_null_required_text(client):
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="admin@example.com", password_hash="not-used", is_admin=True
    )
    router = client.post("/router-models", json={
        "vendor": "Example",
        "model": "Router Z",
        "hardware_revision": "v3",
        "openwrt_target": "ramips/mt7621",
        "profile": "example_router-z",
    })
    assert router.status_code == 201
    assert client.patch(f"/router-models/{router.json()['id']}", json={"model": None}).status_code == 422

    plan = client.post("/hotspot/plans", json={
        "name": "Null-safe Plan",
        "price_paisa": 1000,
        "duration_minutes": 30,
    })
    assert plan.status_code == 201
    assert client.patch(f"/hotspot/plans/{plan.json()['id']}", json={"name": None}).status_code == 422
    assert client.patch(f"/hotspot/plans/{plan.json()['id']}", json={"device_limit": None}).status_code == 422
    assert client.patch(f"/router-models/{router.json()['id']}", json={"supported": None}).status_code == 422
    app.dependency_overrides.pop(get_current_user, None)


def test_update_rejects_duplicate_plan_and_router_keys(client):
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="admin@example.com", password_hash="not-used", is_admin=True
    )
    first_router = client.post("/router-models", json={
        "vendor": "Example",
        "model": "Router A",
        "hardware_revision": "v1",
        "openwrt_target": "ramips/mt7621",
        "profile": "example_router-a",
    })
    second_router = client.post("/router-models", json={
        "vendor": "Example",
        "model": "Router B",
        "hardware_revision": "v1",
        "openwrt_target": "ramips/mt7621",
        "profile": "example_router-b",
    })
    assert first_router.status_code == second_router.status_code == 201
    assert client.patch(f"/router-models/{second_router.json()['id']}", json={
        "model": "Router A",
    }).status_code == 409

    first_plan = client.post("/hotspot/plans", json={
        "name": "First Plan",
        "price_paisa": 1000,
        "duration_minutes": 30,
    })
    second_plan = client.post("/hotspot/plans", json={
        "name": "Second Plan",
        "price_paisa": 1000,
        "duration_minutes": 30,
    })
    assert first_plan.status_code == second_plan.status_code == 201
    assert client.patch(f"/hotspot/plans/{second_plan.json()['id']}", json={
        "name": "First Plan",
    }).status_code == 409
    app.dependency_overrides.pop(get_current_user, None)


def test_router_enrollment_license_issue_and_revocation(client):
    assert client.get("/router-devices").status_code == 401
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="admin@example.com", password_hash="not-used", is_admin=True
    )
    assert client.get("/router-devices").status_code == 200
    unverified_model = client.post("/router-models", json={
        "vendor": "Example",
        "model": "License Router",
        "hardware_revision": "v1",
        "openwrt_target": "test/target",
        "profile": "license_router",
    })
    assert unverified_model.status_code == 201
    model_id = unverified_model.json()["id"]
    assert client.post("/router-devices/enrollments", json={"router_model_id": model_id}).status_code == 409
    assert client.patch(f"/router-models/{model_id}", json={"supported": True}).status_code == 200

    enrollment = client.post("/router-devices/enrollments", json={"router_model_id": model_id})
    assert enrollment.status_code == 201
    claim_code = enrollment.json()["claim_code"]
    assert len(claim_code) >= 40
    assert "claim_code" not in client.get("/router-devices").json()[0]

    claimed = client.post("/router-devices/enroll", json={
        "claim_code": claim_code,
        "device_uid": "b8957f13-965c-49cc-a3d0-84936d88620d",
        "firmware_version": "test-build",
    })
    assert claimed.status_code == 200
    device_token = claimed.json()["device_token"]
    headers = {"Authorization": f"Bearer {device_token}"}
    assert client.post("/router-devices/enroll", json={
        "claim_code": claim_code,
        "device_uid": "b8957f13-965c-49cc-a3d0-84936d88620d",
    }).status_code == 404

    check_url = "/router-devices/license/check"
    status_before_license = client.post(check_url, headers=headers)
    assert status_before_license.status_code == 200
    assert status_before_license.json() == {
        "licensed": False,
        "hotspot_enabled": False,
        "expires_at": None,
        "reason": "license_missing",
    }
    inventory = client.get("/router-devices").json()[0]
    assert inventory["firmware_version"] == "test-build"
    assert inventory["last_seen_at"] is not None

    device_id = enrollment.json()["device_id"]
    expired = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    assert client.post(f"/router-devices/{device_id}/license", json={"expires_at": expired}).status_code == 422
    expiry = (datetime.now(timezone(timedelta(hours=5, minutes=30))) + timedelta(days=2)).isoformat()
    licensed = client.post(f"/router-devices/{device_id}/license", json={"expires_at": expiry})
    assert licensed.status_code == 200
    assert licensed.json()["license_active"] is True
    assert client.post(check_url, headers=headers).json()["hotspot_enabled"] is True

    other_model = client.post("/router-models", json={
        "vendor": "Example",
        "model": "Another License Router",
        "hardware_revision": "v2",
        "openwrt_target": "other/target",
        "profile": "another_license_router",
    })
    assert other_model.status_code == 201
    other_model_id = other_model.json()["id"]
    assert client.patch(f"/router-models/{other_model_id}", json={"supported": True}).status_code == 200
    other_enrollment = client.post("/router-devices/enrollments", json={"router_model_id": other_model_id})
    assert other_enrollment.status_code == 201
    other_claim = client.post("/router-devices/enroll", json={
        "claim_code": other_enrollment.json()["claim_code"],
        "device_uid": "359f73f2-4c96-4ab9-a711-110f53eae8df",
    })
    assert other_claim.status_code == 200
    assert client.post(
        f"/router-devices/{other_enrollment.json()['device_id']}/license",
        json={},
    ).status_code == 200
    assert client.post(check_url, headers={
        "Authorization": f"Bearer {other_claim.json()['device_token']}",
    }).json()["hotspot_enabled"] is True

    revoked = client.delete(f"/router-devices/{device_id}/license")
    assert revoked.status_code == 200
    assert revoked.json()["license_active"] is False
    assert client.post(check_url, headers=headers).json()["reason"] == "license_revoked"
    assert client.post(f"/router-devices/{device_id}/revoke").status_code == 200
    assert client.post(check_url, headers=headers).status_code == 401
    app.dependency_overrides.pop(get_current_user, None)


def test_admin_can_upload_verify_and_download_model_specific_firmware(client, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "firmware_storage_dir", tmp_path)
    assert client.get("/firmware-images").status_code == 401
    assert client.post("/firmware-images", files={"file": ("image.bin", b"x")}).status_code == 401
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="admin@example.com", password_hash="not-used", is_admin=True
    )
    model = client.post("/router-models", json={
        "vendor": "Example",
        "model": "Image Router",
        "hardware_revision": "v1",
        "openwrt_target": "test/target",
        "profile": "image_router",
    })
    assert model.status_code == 201
    model_id = model.json()["id"]
    content = b"disposable test firmware image"

    upload = client.post("/firmware-images", data={
        "router_model_id": str(model_id),
        "firmware_version": " 25.12.6 ",
        "image_type": "sysupgrade",
    }, files={"file": ("../custom.bin", content, "application/octet-stream")})
    assert upload.status_code == 201
    artifact = upload.json()
    assert artifact["filename"] == "custom.bin"
    assert artifact["firmware_version"] == "25.12.6"
    assert artifact["is_verified"] is False
    assert artifact["sha256"] == hashlib.sha256(content).hexdigest()
    assert client.patch(f"/router-models/{model_id}", json={"profile": "different_profile"}).status_code == 409
    assert client.post("/firmware-images", data={
        "router_model_id": str(model_id),
        "firmware_version": "25.12.6",
        "image_type": "sysupgrade",
    }, files={"file": ("empty.bin", b"", "application/octet-stream")}).status_code == 422
    assert client.post("/firmware-images", data={
        "router_model_id": str(model_id),
        "firmware_version": "25.12.6",
        "image_type": "sysupgrade",
    }, files={"file": ("not-firmware.txt", b"nope", "text/plain")}).status_code == 422

    verification = client.post(f"/firmware-images/{artifact['id']}/verify", json={
        "verification_notes": "Flash-tested on exact revision v1",
    })
    assert verification.status_code == 409
    assert client.patch(f"/router-models/{model_id}", json={"supported": True}).status_code == 200
    verification = client.post(f"/firmware-images/{artifact['id']}/verify", json={
        "verification_notes": "Flash-tested on exact revision v1",
    })
    assert verification.status_code == 200
    assert verification.json()["is_verified"] is True

    downloaded = client.get(f"/firmware-images/{artifact['id']}/download")
    assert downloaded.status_code == 200
    assert downloaded.content == content
    assert downloaded.headers["x-firmware-sha256"] == artifact["sha256"]
    monkeypatch.setattr("app.firmware.MAX_IMAGE_SIZE_BYTES", 4)
    oversized = client.post("/firmware-images", data={
        "router_model_id": str(model_id),
        "firmware_version": "25.12.6",
        "image_type": "sysupgrade",
    }, files={"file": ("oversized.bin", b"12345", "application/octet-stream")})
    assert oversized.status_code == 413
    assert client.request("DELETE", f"/firmware-images/{artifact['id']}/verification", json={
        "verification_notes": "Approval withdrawn for further review",
    }).json()["is_verified"] is False
    app.dependency_overrides.pop(get_current_user, None)
