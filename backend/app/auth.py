"""Login, MFA (TOTP and recovery codes), account lockout, password reset, refresh rotation, and logout."""

import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated
from uuid import uuid4

import jwt
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jwt.exceptions import InvalidTokenError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.mailer import send_password_reset_email
from app.models import PasswordResetToken, RefreshSession, User
from app.recovery_codes import consume_recovery_code, encode_hashes, new_recovery_codes
from app.schemas import (
    LoginResponse, MfaCodeRequest, MfaRecoveryRequest, MfaSetupConfirmResponse, MfaSetupResponse,
    MfaVerifyRequest, PasswordForgotRequest, PasswordResetRequest, RefreshRequest, TokenResponse, UserResponse,
)
from app.secretbox import decrypt_secret, encrypt_secret
from app.security import (
    JWT_AUDIENCE, JWT_ISSUER, REFRESH_TOKEN_DAYS, create_access_token, create_mfa_token,
    decode_mfa_token, hash_password, hash_refresh_token, new_refresh_token, verify_password,
)
from app.totp import new_totp_secret, provisioning_uri, verify_totp

router = APIRouter(prefix="/auth", tags=["authentication"])
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token")

# Per-account lockout. Wrong passwords, wrong TOTP codes and wrong recovery codes all count together.
MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15

INVALID_CREDENTIALS = "Incorrect email or password"
LOCKED_DETAIL = "Account temporarily locked after repeated failed sign-ins. Try again later."
RESET_GENERIC = "If an account exists for that email, a reset link has been sent."


def _aware(value: datetime) -> datetime:
    # SQLite returns naive datetimes; treat them as UTC, as the rest of the codebase does.
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _is_locked(user: User, now: datetime) -> bool:
    return user.locked_until is not None and _aware(user.locked_until) > now


def _record_failure(user: User, db: Session, now: datetime) -> None:
    user.failed_login_count += 1
    if user.failed_login_count >= MAX_FAILED_LOGINS:
        user.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
        user.failed_login_count = 0
    db.commit()


def _clear_failures(user: User) -> None:
    user.failed_login_count = 0
    user.locked_until = None


def _locked_error() -> HTTPException:
    return HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=LOCKED_DETAIL, headers={"Retry-After": str(LOCKOUT_MINUTES * 60)})


def _totp_secret(user: User) -> str | None:
    """Decrypt the stored TOTP seed; None if there is none or it cannot be decrypted (for example after a key change)."""
    if not user.mfa_secret:
        return None
    return decrypt_secret(user.mfa_secret)


def _issue_session(user: User, db: Session) -> tuple[str, str]:
    session_id = str(uuid4())
    refresh_token = new_refresh_token()
    db.add(RefreshSession(
        id=session_id,
        user_id=user.id,
        token_hash=hash_refresh_token(refresh_token),
        expires_at=datetime.now(timezone.utc) + timedelta(days=REFRESH_TOKEN_DAYS),
    ))
    return session_id, refresh_token


def _current_user(token: str, db: Session) -> User:
    credentials_error = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired access token", headers={"WWW-Authenticate": "Bearer"})
    try:
        payload = jwt.decode(
            token, settings.jwt_secret_key, algorithms=["HS256"],
            issuer=JWT_ISSUER, audience=JWT_AUDIENCE,
            options={"require": ["exp", "iat", "nbf", "sub", "sid", "iss", "aud"]},
        )
        user_id, session_id = int(payload["sub"]), payload["sid"]
    except (InvalidTokenError, TypeError, ValueError, KeyError):
        raise credentials_error
    session = db.get(RefreshSession, session_id)
    if not session or session.user_id != user_id or session.revoked_at is not None:
        raise credentials_error
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise credentials_error
    return user


def get_current_user(token: Annotated[str, Depends(oauth2_scheme)], db: Annotated[Session, Depends(get_db)]) -> User:
    return _current_user(token, db)


@router.post("/token", response_model=LoginResponse)
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], db: Annotated[Session, Depends(get_db)]):
    now = datetime.now(timezone.utc)
    user = db.scalar(select(User).where(User.email == form.username.lower().strip()))
    if user is not None and _is_locked(user, now):
        raise _locked_error()
    if not user or not verify_password(form.password, user.password_hash):
        if user is not None:
            _record_failure(user, db, now)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=INVALID_CREDENTIALS, headers={"WWW-Authenticate": "Bearer"})
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled")
    if user.mfa_enabled:
        # The password is correct, but no session is issued until the second factor is verified.
        return LoginResponse(mfa_required=True, mfa_token=create_mfa_token(user.id))
    _clear_failures(user)
    session_id, refresh_token = _issue_session(user, db)
    db.commit()
    return LoginResponse(access_token=create_access_token(str(user.id), session_id), refresh_token=refresh_token)


def _mfa_user_from_token(mfa_token: str, db: Session, invalid: HTTPException, now: datetime) -> User:
    try:
        user_id = decode_mfa_token(mfa_token)
    except (InvalidTokenError, TypeError, ValueError, KeyError):
        raise invalid
    user = db.get(User, user_id)
    if user is None or not user.is_active or not user.mfa_enabled:
        raise invalid
    if _is_locked(user, now):
        raise _locked_error()
    return user


@router.post("/mfa/verify", response_model=TokenResponse)
def verify_mfa_login(payload: MfaVerifyRequest, db: Annotated[Session, Depends(get_db)]):
    now = datetime.now(timezone.utc)
    invalid = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired verification", headers={"WWW-Authenticate": "Bearer"})
    user = _mfa_user_from_token(payload.mfa_token, db, invalid, now)
    secret = _totp_secret(user)
    counter = verify_totp(secret, payload.code, last_used_counter=user.mfa_last_counter) if secret else None
    if counter is None:
        _record_failure(user, db, now)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid verification code")
    user.mfa_last_counter = counter
    _clear_failures(user)
    session_id, refresh_token = _issue_session(user, db)
    db.commit()
    return TokenResponse(access_token=create_access_token(str(user.id), session_id), refresh_token=refresh_token)


@router.post("/mfa/recovery", response_model=TokenResponse)
def verify_mfa_recovery(payload: MfaRecoveryRequest, db: Annotated[Session, Depends(get_db)]):
    now = datetime.now(timezone.utc)
    invalid = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired verification", headers={"WWW-Authenticate": "Bearer"})
    user = _mfa_user_from_token(payload.mfa_token, db, invalid, now)
    remaining = consume_recovery_code(user.mfa_recovery_hashes, payload.recovery_code)
    if remaining is None:
        _record_failure(user, db, now)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid recovery code")
    user.mfa_recovery_hashes = remaining  # each recovery code works once
    _clear_failures(user)
    session_id, refresh_token = _issue_session(user, db)
    db.commit()
    return TokenResponse(access_token=create_access_token(str(user.id), session_id), refresh_token=refresh_token)


@router.post("/mfa/setup", response_model=MfaSetupResponse)
def begin_mfa_setup(user: Annotated[User, Depends(get_current_user)], db: Annotated[Session, Depends(get_db)]):
    if user.mfa_enabled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="MFA is already enabled")
    # A new seed replaces any pending one that was never confirmed.
    secret = new_totp_secret()
    user.mfa_secret = encrypt_secret(secret)
    user.mfa_last_counter = None
    db.commit()
    return MfaSetupResponse(secret=secret, otpauth_uri=provisioning_uri(secret, user.email))


@router.post("/mfa/confirm", response_model=MfaSetupConfirmResponse)
def confirm_mfa_setup(payload: MfaCodeRequest, user: Annotated[User, Depends(get_current_user)], db: Annotated[Session, Depends(get_db)]):
    if user.mfa_enabled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="MFA is already enabled")
    secret = _totp_secret(user)
    if not secret:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Start setup with /auth/mfa/setup first")
    counter = verify_totp(secret, payload.code)
    if counter is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid verification code")
    codes = new_recovery_codes()
    user.mfa_enabled = True
    user.mfa_last_counter = counter
    user.mfa_recovery_hashes = encode_hashes(codes)
    db.commit()
    # Recovery codes are returned once and never stored in plaintext.
    return MfaSetupConfirmResponse(mfa_enabled=True, recovery_codes=codes)


@router.post("/mfa/recovery-codes", response_model=dict)
def regenerate_recovery_codes(payload: MfaCodeRequest, user: Annotated[User, Depends(get_current_user)], db: Annotated[Session, Depends(get_db)]):
    if not user.mfa_enabled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="MFA is not enabled")
    now = datetime.now(timezone.utc)
    if _is_locked(user, now):
        raise _locked_error()
    secret = _totp_secret(user)
    counter = verify_totp(secret, payload.code, last_used_counter=user.mfa_last_counter) if secret else None
    if counter is None:
        _record_failure(user, db, now)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid verification code")
    codes = new_recovery_codes()
    user.mfa_last_counter = counter
    user.mfa_recovery_hashes = encode_hashes(codes)  # old codes stop working immediately
    _clear_failures(user)
    db.commit()
    return {"recovery_codes": codes}


@router.post("/mfa/disable", response_model=dict)
def disable_mfa(payload: MfaCodeRequest, user: Annotated[User, Depends(get_current_user)], db: Annotated[Session, Depends(get_db)]):
    if not user.mfa_enabled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="MFA is not enabled")
    now = datetime.now(timezone.utc)
    if _is_locked(user, now):
        raise _locked_error()
    secret = _totp_secret(user)
    counter = verify_totp(secret, payload.code, last_used_counter=user.mfa_last_counter) if secret else None
    if counter is None:
        _record_failure(user, db, now)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid verification code")
    user.mfa_enabled = False
    user.mfa_secret = None
    user.mfa_last_counter = None
    user.mfa_recovery_hashes = None
    _clear_failures(user)
    db.commit()
    return {"mfa_enabled": False}


@router.post("/password/forgot", status_code=status.HTTP_202_ACCEPTED, response_model=dict)
def request_password_reset(payload: PasswordForgotRequest, background: BackgroundTasks, db: Annotated[Session, Depends(get_db)]):
    # Same response whether or not the account exists. Email is sent in the background so timing does not reveal it either.
    user = db.scalar(select(User).where(User.email == payload.email.lower().strip()))
    if user is not None and user.is_active:
        token = secrets.token_urlsafe(32)
        db.add(PasswordResetToken(
            user_id=user.id,
            token_hash=hash_refresh_token(token),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=settings.password_reset_minutes),
        ))
        db.commit()
        # The token sits in the URL fragment, so it is not sent to the server in later requests or logs.
        link = f"{settings.public_base_url.rstrip('/')}/portal/#reset={token}"
        background.add_task(send_password_reset_email, user.email, link, settings.password_reset_minutes)
    return {"detail": RESET_GENERIC}


@router.post("/password/reset", status_code=status.HTTP_204_NO_CONTENT)
def reset_password(payload: PasswordResetRequest, db: Annotated[Session, Depends(get_db)]):
    now = datetime.now(timezone.utc)
    invalid = HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired reset link")
    row = db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == hash_refresh_token(payload.token)).with_for_update())
    if row is None or row.used_at is not None or _aware(row.expires_at) <= now:
        raise invalid
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        raise invalid
    user.password_hash = hash_password(payload.new_password)
    row.used_at = now
    # Invalidate other outstanding reset links and every active session, including access tokens.
    # MFA stays required: a reset link alone is not enough to sign in.
    for other in db.scalars(select(PasswordResetToken).where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))):
        other.used_at = now
    for session in db.scalars(select(RefreshSession).where(RefreshSession.user_id == user.id, RefreshSession.revoked_at.is_(None))):
        session.revoked_at = now
    _clear_failures(user)
    db.commit()
    return None


@router.post("/refresh", response_model=TokenResponse)
def refresh_tokens(payload: RefreshRequest, db: Annotated[Session, Depends(get_db)]):
    token_hash = hash_refresh_token(payload.refresh_token)
    session = db.scalar(select(RefreshSession).where(RefreshSession.token_hash == token_hash).with_for_update())
    now = datetime.now(timezone.utc)
    if not session or session.revoked_at is not None or session.expires_at.replace(tzinfo=timezone.utc) <= now:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token")
    user = db.get(User, session.user_id)
    if not user or not user.is_active:
        session.revoked_at = now
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account unavailable")
    # Rotate the opaque secret and revoke the previous one in the same transaction.
    session.revoked_at = now
    new_session_id, new_token = _issue_session(user, db)
    db.commit()
    return TokenResponse(access_token=create_access_token(str(user.id), new_session_id), refresh_token=new_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(token: Annotated[str, Depends(oauth2_scheme)], db: Annotated[Session, Depends(get_db)]):
    try:
        payload = jwt.decode(token, settings.jwt_secret_key, algorithms=["HS256"], issuer=JWT_ISSUER, audience=JWT_AUDIENCE)
        session_id = payload["sid"]
    except (InvalidTokenError, KeyError, TypeError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid access token")
    session = db.get(RefreshSession, session_id)
    if session and session.revoked_at is None:
        session.revoked_at = datetime.now(timezone.utc)
        db.commit()
    return None


@router.get("/me", response_model=UserResponse)
def read_current_user(user: Annotated[User, Depends(get_current_user)]):
    return user
