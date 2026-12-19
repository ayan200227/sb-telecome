"""Login, refresh-token rotation, logout, and authenticated-account endpoints."""

from datetime import datetime, timedelta, timezone
from typing import Annotated
from uuid import uuid4

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jwt.exceptions import InvalidTokenError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import Business, BusinessMembership, RefreshSession, User
from app.schemas import AccessTokenResponse, RefreshRequest, TokenResponse, UserResponse
from app.security import (
    JWT_AUDIENCE, JWT_ISSUER, REFRESH_TOKEN_DAYS, create_access_token,
    hash_refresh_token, new_refresh_token, verify_password,
)

router = APIRouter(prefix="/auth", tags=["authentication"])
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token")


def _has_approved_business(user: User, db: Session) -> bool:
    """Platform admins or users with at least one approved tenant may authenticate."""
    if user.is_admin:
        return True
    return db.scalar(
        select(BusinessMembership.id)
        .join(Business, Business.id == BusinessMembership.business_id)
        .where(
            BusinessMembership.user_id == user.id,
            Business.status == "approved",
        )
        .limit(1)
    ) is not None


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


@router.post("/token", response_model=TokenResponse)
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], db: Annotated[Session, Depends(get_db)]):
    user = db.scalar(select(User).where(User.email == form.username.lower().strip()))
    if not user or not verify_password(form.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password", headers={"WWW-Authenticate": "Bearer"})
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled")
    if not _has_approved_business(user, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Business approval is required before login")
    session_id, refresh_token = _issue_session(user, db)
    db.commit()
    return TokenResponse(access_token=create_access_token(str(user.id), session_id), refresh_token=refresh_token)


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
    if not _has_approved_business(user, db):
        session.revoked_at = now
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Business approval is required")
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


def get_current_user(token: Annotated[str, Depends(oauth2_scheme)], db: Annotated[Session, Depends(get_db)]) -> User:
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
    if user is None or not user.is_active or not _has_approved_business(user, db):
        raise credentials_error
    return user


@router.get("/me", response_model=UserResponse)
def read_current_user(user: Annotated[User, Depends(get_current_user)]):
    return user
