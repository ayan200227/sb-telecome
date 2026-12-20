"""Customer self-registration and profile. Customers are non-admin users and log in via /auth/token."""

import re
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import CustomerProfile, User
from app.routers import require_admin
from app.security import hash_password

router = APIRouter(prefix="/customers", tags=["customers"])
PHONE_RE = re.compile(r"^\+?[0-9]{7,15}$")


class CustomerRegister(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    full_name: str = Field(min_length=2, max_length=120)
    phone: str | None = None

    @field_validator("phone")
    @classmethod
    def _phone(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        cleaned = value.strip().replace(" ", "").replace("-", "")
        if not PHONE_RE.match(cleaned):
            raise ValueError("phone must be 7-15 digits, optionally starting with +")
        return cleaned


class CustomerResponse(BaseModel):
    id: int
    email: EmailStr
    full_name: str
    phone: str | None
    created_at: datetime


def _to_response(user: User, profile: CustomerProfile) -> CustomerResponse:
    return CustomerResponse(id=user.id, email=user.email, full_name=profile.full_name, phone=profile.phone, created_at=profile.created_at)


@router.post("/register", response_model=CustomerResponse, status_code=status.HTTP_201_CREATED)
def register_customer(payload: CustomerRegister, db: Annotated[Session, Depends(get_db)]):
    email = payload.email.lower().strip()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists")
    user = User(email=email, password_hash=hash_password(payload.password), is_admin=False)  # never admin here
    db.add(user)
    try:
        db.flush()
        profile = CustomerProfile(user_id=user.id, full_name=payload.full_name.strip(), phone=payload.phone)
        db.add(profile)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists")
    db.refresh(profile)
    return _to_response(user, profile)


@router.get("/me", response_model=CustomerResponse)
def my_profile(user: Annotated[User, Depends(get_current_user)], db: Annotated[Session, Depends(get_db)]):
    profile = db.scalar(select(CustomerProfile).where(CustomerProfile.user_id == user.id))
    if profile is None:
        raise HTTPException(status_code=404, detail="No customer profile for this account")
    return _to_response(user, profile)


@router.get("", response_model=list[CustomerResponse])
def list_customers(
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
    limit: int = Query(default=100, ge=1, le=500),
):
    rows = db.execute(
        select(User, CustomerProfile).join(CustomerProfile, CustomerProfile.user_id == User.id).order_by(User.id.desc()).limit(limit)
    ).all()
    return [_to_response(u, p) for u, p in rows]
