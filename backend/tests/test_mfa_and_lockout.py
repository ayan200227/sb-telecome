"""TOTP MFA enrolment and login, and per-account lockout after repeated failures."""

import base64

from app.models import User
from app.totp import current_counter, totp_at, verify_totp
from tests.conftest import ADMIN_EMAIL, ADMIN_PASSWORD, login


def _code(secret: str, offset: int = 0) -> str:
    return totp_at(secret, current_counter() + offset)


def _enrol_admin(api, admin) -> str:
    setup = api.client.post("/auth/mfa/setup", headers=admin)
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    confirm = api.client.post("/auth/mfa/confirm", json={"code": _code(secret)}, headers=admin)
    assert confirm.status_code == 200, confirm.text
    return secret


def _password_login(client, password=ADMIN_PASSWORD):
    return client.post("/auth/token", data={"username": ADMIN_EMAIL, "password": password})


# --- TOTP primitives (no database) ---

def test_totp_matches_rfc6238_sha1_vectors():
    secret = base64.b32encode(b"12345678901234567890").decode()
    vectors = {59: "287082", 1111111109: "081804", 1111111111: "050471", 1234567890: "005924", 2000000000: "279037"}
    for timestamp, expected in vectors.items():
        assert totp_at(secret, timestamp // 30) == expected


def test_totp_rejects_replayed_and_stale_codes():
    secret = base64.b32encode(b"12345678901234567890").decode()
    now = 1000.0
    counter = current_counter(now)
    code = totp_at(secret, counter)
    assert verify_totp(secret, code, now=now) == counter
    assert verify_totp(secret, code, now=now, last_used_counter=counter) is None
    assert verify_totp(secret, totp_at(secret, counter - 2), now=now) is None


# --- Lockout ---

def test_account_locks_after_repeated_wrong_passwords(api, admin):
    for _ in range(5):
        assert _password_login(api.client, "wrong-password-xx").status_code == 401
    locked = _password_login(api.client)
    assert locked.status_code == 429
    assert locked.headers.get("Retry-After") == "900"


def test_successful_login_resets_failure_count(api):
    for _ in range(4):
        _password_login(api.client, "wrong-password-xx")
    assert _password_login(api.client).status_code == 200
    with api.Session() as db:
        assert db.query(User).filter(User.email == ADMIN_EMAIL).one().failed_login_count == 0
    for _ in range(4):
        assert _password_login(api.client, "wrong-password-xx").status_code == 401
    assert _password_login(api.client).status_code == 200


def test_unknown_email_does_not_create_lock_state(api):
    for _ in range(10):
        r = api.client.post("/auth/token", data={"username": "nobody@example.com", "password": "x" * 12})
        assert r.status_code == 401


# --- MFA enrolment and login ---

def test_mfa_setup_and_confirm_then_login_requires_second_factor(api, admin):
    secret = _enrol_admin(api, admin)

    # Password alone no longer yields a session.
    first = _password_login(api.client)
    assert first.status_code == 200
    body = first.json()
    assert body["mfa_required"] is True
    assert body["access_token"] is None
    assert body["mfa_token"]

    # Enrolment consumed the current step, so the next login uses the following one.
    verified = api.client.post("/auth/mfa/verify", json={"mfa_token": body["mfa_token"], "code": _code(secret, 1)})
    assert verified.status_code == 200, verified.text
    access = verified.json()["access_token"]
    assert api.client.get("/auth/me", headers={"Authorization": f"Bearer {access}"}).status_code == 200


def test_mfa_code_cannot_be_replayed(api, admin):
    secret = _enrol_admin(api, admin)
    code = _code(secret, 1)
    token = _password_login(api.client).json()["mfa_token"]
    assert api.client.post("/auth/mfa/verify", json={"mfa_token": token, "code": code}).status_code == 200
    token2 = _password_login(api.client).json()["mfa_token"]
    assert api.client.post("/auth/mfa/verify", json={"mfa_token": token2, "code": code}).status_code == 401


def test_mfa_token_is_not_an_api_credential(api, admin):
    _enrol_admin(api, admin)
    mfa_token = _password_login(api.client).json()["mfa_token"]
    assert api.client.get("/auth/me", headers={"Authorization": f"Bearer {mfa_token}"}).status_code == 401


def test_access_token_is_not_an_mfa_token(api, admin):
    _enrol_admin(api, admin)
    assert api.client.post("/auth/mfa/verify", json={"mfa_token": admin["Authorization"].split()[1], "code": "000000"}).status_code == 401


def test_wrong_mfa_codes_count_toward_lockout(api, admin):
    _enrol_admin(api, admin)
    for _ in range(5):
        token = _password_login(api.client).json()["mfa_token"]
        assert api.client.post("/auth/mfa/verify", json={"mfa_token": token, "code": "000000"}).status_code in (401, 429)
    assert _password_login(api.client).status_code == 429


def test_mfa_setup_cannot_be_confirmed_with_wrong_code(api, admin):
    assert api.client.post("/auth/mfa/setup", headers=admin).status_code == 200
    assert api.client.post("/auth/mfa/confirm", json={"code": "000000"}, headers=admin).status_code == 400


def test_disable_mfa_requires_valid_code_then_password_login_works(api, admin):
    secret = _enrol_admin(api, admin)
    assert api.client.post("/auth/mfa/disable", json={"code": "000000"}, headers=admin).status_code == 400
    assert api.client.post("/auth/mfa/disable", json={"code": _code(secret, 1)}, headers=admin).status_code == 200
    assert _password_login(api.client).status_code == 200


# --- Recovery codes ---

def test_recovery_code_logs_in_once(api, admin):
    secret = _enrol_admin(api, admin)
    codes = api.client.post("/auth/mfa/recovery-codes", json={"code": _code(secret, 1)}, headers=admin)
    assert codes.status_code == 200, codes.text
    recovery = codes.json()["recovery_codes"]
    assert len(recovery) == 10

    token = _password_login(api.client).json()["mfa_token"]
    r = api.client.post("/auth/mfa/recovery", json={"mfa_token": token, "recovery_code": recovery[0]})
    assert r.status_code == 200, r.text
    token = _password_login(api.client).json()["mfa_token"]
    again = api.client.post("/auth/mfa/recovery", json={"mfa_token": token, "recovery_code": recovery[0]})
    assert again.status_code == 401


def test_regenerating_recovery_codes_invalidates_old_ones(api, admin, monkeypatch):
    # Control the clock so each code is for the next time step. The verifier accepts only one step either side of now.
    import app.totp as totp_module

    clock = {"counter": current_counter()}
    monkeypatch.setattr(totp_module, "current_counter", lambda now=None: clock["counter"])

    setup = api.client.post("/auth/mfa/setup", headers=admin)
    secret = setup.json()["secret"]
    assert api.client.post("/auth/mfa/confirm", json={"code": totp_at(secret, clock["counter"])}, headers=admin).status_code == 200

    clock["counter"] += 1
    first = api.client.post("/auth/mfa/recovery-codes", json={"code": totp_at(secret, clock["counter"])}, headers=admin)
    assert first.status_code == 200, first.text
    first_codes = first.json()["recovery_codes"]

    clock["counter"] += 1
    second = api.client.post("/auth/mfa/recovery-codes", json={"code": totp_at(secret, clock["counter"])}, headers=admin)
    assert second.status_code == 200, second.text
    second_codes = second.json()["recovery_codes"]

    token = _password_login(api.client).json()["mfa_token"]
    assert api.client.post("/auth/mfa/recovery", json={"mfa_token": token, "recovery_code": first_codes[0]}).status_code == 401
    token = _password_login(api.client).json()["mfa_token"]
    assert api.client.post("/auth/mfa/recovery", json={"mfa_token": token, "recovery_code": second_codes[0]}).status_code == 200


def test_mfa_seed_is_stored_encrypted(api, admin):
    secret = _enrol_admin(api, admin)
    with api.Session() as db:
        stored = db.query(User).filter(User.email == ADMIN_EMAIL).one().mfa_secret
    assert stored and secret not in stored


# --- Password reset ---

def _reset_token_for(api, email=ADMIN_EMAIL) -> str:
    """Create a reset token the same way the endpoint does, so the test can use the plaintext."""
    import secrets as _secrets
    from datetime import datetime, timedelta, timezone

    from app.models import PasswordResetToken
    from app.security import hash_refresh_token

    token = _secrets.token_urlsafe(32)
    with api.Session() as db:
        user = db.query(User).filter(User.email == email).one()
        db.add(PasswordResetToken(user_id=user.id, token_hash=hash_refresh_token(token), expires_at=datetime.now(timezone.utc) + timedelta(minutes=30)))
        db.commit()
    return token


def test_forgot_password_gives_same_answer_for_unknown_email(api):
    known = api.client.post("/auth/password/forgot", json={"email": ADMIN_EMAIL})
    unknown = api.client.post("/auth/password/forgot", json={"email": "nobody@example.com"})
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()


def test_reset_sets_new_password_and_revokes_sessions(api, admin):
    token = _reset_token_for(api)
    r = api.client.post("/auth/password/reset", json={"token": token, "new_password": "brand-new-password-1"})
    assert r.status_code == 204, r.text
    assert api.client.get("/auth/me", headers=admin).status_code == 401
    assert _password_login(api.client).status_code == 401
    assert _password_login(api.client, "brand-new-password-1").status_code == 200


def test_reset_token_is_single_use(api):
    token = _reset_token_for(api)
    assert api.client.post("/auth/password/reset", json={"token": token, "new_password": "brand-new-password-1"}).status_code == 204
    assert api.client.post("/auth/password/reset", json={"token": token, "new_password": "another-password-2"}).status_code == 400


def test_reset_does_not_bypass_mfa(api, admin):
    _enrol_admin(api, admin)
    token = _reset_token_for(api)
    api.client.post("/auth/password/reset", json={"token": token, "new_password": "brand-new-password-1"})
    body = _password_login(api.client, "brand-new-password-1").json()
    assert body["mfa_required"] is True and body["access_token"] is None


def test_expired_reset_token_is_rejected(api):
    from datetime import datetime, timedelta, timezone
    import secrets as _secrets

    from app.models import PasswordResetToken
    from app.security import hash_refresh_token

    token = _secrets.token_urlsafe(32)
    with api.Session() as db:
        user = db.query(User).filter(User.email == ADMIN_EMAIL).one()
        db.add(PasswordResetToken(user_id=user.id, token_hash=hash_refresh_token(token), expires_at=datetime.now(timezone.utc) - timedelta(minutes=1)))
        db.commit()
    assert api.client.post("/auth/password/reset", json={"token": token, "new_password": "brand-new-password-1"}).status_code == 400


# --- Readiness ---

def test_readiness_reports_database_ok(api):
    r = api.client.get("/health/ready")
    assert r.status_code == 200
    assert r.json()["checks"]["database"] == "ok"
