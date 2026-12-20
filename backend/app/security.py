"""Password hashing, JWT access tokens, and opaque refresh-token helpers."""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from pwdlib import PasswordHash

from app.config import settings

password_hash = PasswordHash.recommended()
JWT_ISSUER = "sb-telecome-api"
JWT_AUDIENCE = "sb-telecome-clients"
REFRESH_TOKEN_DAYS = 30


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    return password_hash.verify(password, hashed)


def new_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_access_token(subject: str, session_id: str) -> str:
    now = datetime.now(timezone.utc)
    expires = now + timedelta(minutes=settings.access_token_minutes)
    payload = {
        "sub": subject,
        "sid": session_id,
        "iss": JWT_ISSUER,
        "aud": JWT_AUDIENCE,
        "iat": now,
        "nbf": now,
        "exp": expires,
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm="HS256")


# Short-lived token issued after a correct password when MFA is enabled. Its audience differs from
# access tokens, so it cannot be used as an API credential, and access tokens cannot be used here.
MFA_AUDIENCE = "sb-telecome-mfa"
MFA_TOKEN_MINUTES = 5


def create_mfa_token(user_id: int) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "purpose": "mfa",
        "iss": JWT_ISSUER,
        "aud": MFA_AUDIENCE,
        "iat": now,
        "nbf": now,
        "exp": now + timedelta(minutes=MFA_TOKEN_MINUTES),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm="HS256")


def decode_mfa_token(token: str) -> int:
    """Return the user id for a valid MFA token; raises jwt.InvalidTokenError otherwise."""
    payload = jwt.decode(
        token, settings.jwt_secret_key, algorithms=["HS256"],
        issuer=JWT_ISSUER, audience=MFA_AUDIENCE,
        options={"require": ["exp", "iat", "nbf", "sub", "iss", "aud", "purpose"]},
    )
    if payload.get("purpose") != "mfa":
        raise jwt.InvalidTokenError("wrong token purpose")
    return int(payload["sub"])
