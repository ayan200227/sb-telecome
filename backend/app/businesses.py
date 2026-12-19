"""Tenant registration and platform-admin business approval APIs."""

import re
from uuid import uuid4
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import Business, BusinessMembership, User
from app.security import hash_password

router = APIRouter(prefix="/businesses", tags=["business tenants"])


class BusinessRegistration(BaseModel):
    business_name: str = Field(min_length=2, max_length=160)
    contact_phone: str = Field(min_length=8, max_length=32)
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)

    @field_validator("business_name")
    @classmethod
    def validate_business_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if len(value) < 2:
            raise ValueError("Business name must contain at least 2 non-space characters")
        return value

    @field_validator("contact_phone")
    @classmethod
    def validate_contact_phone(cls, value: str) -> str:
        value = value.strip()
        if not re.fullmatch(r"[+0-9() .-]+", value):
            raise ValueError("Phone may contain only digits, +, spaces, parentheses, dots, and hyphens")
        digits = re.sub(r"\\D", "", value)
        if not 8 <= len(digits) <= 15:
            raise ValueError("Phone number must contain 8 to 15 digits")
        return value


class BusinessStatusUpdate(BaseModel):
    status: str = Field(pattern="^(approved|suspended)$")


class BusinessResponse(BaseModel):
    id: int
    name: str
    slug: str
    contact_phone: str
    status: str
    created_at: datetime

    model_config = {"from_attributes": True}


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not slug:
        # Accept Bangla and other non-Latin names with a unique URL-safe identifier.
        return f"business-{uuid4().hex[:12]}"
    return slug[:70].rstrip("-")


def _platform_admin(user: Annotated[User, Depends(get_current_user)]) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Platform administrator access required")
    return user


@router.post("/register", response_model=BusinessResponse, status_code=status.HTTP_201_CREATED)
def register_business(payload: BusinessRegistration, db: Annotated[Session, Depends(get_db)]):
    """Create an owner account and a pending tenant; platform approval is required."""
    email = str(payload.email).lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    slug = _slugify(payload.business_name)
    if db.scalar(select(Business).where(Business.slug == slug)):
        raise HTTPException(status_code=409, detail="This business web ID is already taken")
    user = User(email=email, password_hash=hash_password(payload.password), is_admin=False)
    business = Business(name=payload.business_name.strip(), slug=slug, contact_phone=payload.contact_phone.strip(), status="pending")
    db.add(user)
    db.add(business)
    try:
        db.flush()
        db.add(BusinessMembership(business_id=business.id, user_id=user.id, role="owner"))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Account or business web ID already exists")
    db.refresh(business)
    return business


@router.get("/me", response_model=list[BusinessResponse])
def my_businesses(user: Annotated[User, Depends(get_current_user)], db: Annotated[Session, Depends(get_db)]):
    """Return only the businesses the signed-in user belongs to."""
    return db.scalars(
        select(Business).join(BusinessMembership, BusinessMembership.business_id == Business.id)
        .where(BusinessMembership.user_id == user.id).order_by(Business.id)
    ).all()


@router.get("", response_model=list[BusinessResponse])
def list_businesses(_admin: Annotated[User, Depends(_platform_admin)], db: Annotated[Session, Depends(get_db)], business_status: str | None = None):
    query = select(Business).order_by(Business.created_at.desc())
    if business_status is not None:
        if business_status not in {"pending", "approved", "suspended"}:
            raise HTTPException(status_code=422, detail="Invalid business status filter")
        query = query.where(Business.status == business_status)
    return db.scalars(query).all()


@router.patch("/{business_id}/status", response_model=BusinessResponse)
def update_business_status(business_id: int, payload: BusinessStatusUpdate, _admin: Annotated[User, Depends(_platform_admin)], db: Annotated[Session, Depends(get_db)]):
    business = db.get(Business, business_id)
    if business is None:
        raise HTTPException(status_code=404, detail="Business not found")
    business.status = payload.status
    db.commit()
    db.refresh(business)
    return business
