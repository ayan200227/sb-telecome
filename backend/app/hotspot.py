"""Admin APIs for hotspot plans and single-use voucher issuance."""

import secrets
import string
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import HotspotPlan, HotspotVoucher, User
from app.routers import require_admin

router = APIRouter(prefix="/hotspot", tags=["hotspot management"])


class HotspotPlanCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    price_paisa: int = Field(ge=0, le=100_000_000)
    duration_minutes: int = Field(gt=0, le=525_600)
    download_kbps: int | None = Field(default=None, gt=0, le=10_000_000)
    upload_kbps: int | None = Field(default=None, gt=0, le=10_000_000)
    data_limit_mb: int | None = Field(default=None, gt=0, le=10_000_000)
    device_limit: int = Field(default=1, ge=1, le=100)
    is_active: bool = True


class HotspotPlanUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    price_paisa: int | None = Field(default=None, ge=0, le=100_000_000)
    duration_minutes: int | None = Field(default=None, gt=0, le=525_600)
    download_kbps: int | None = Field(default=None, gt=0, le=10_000_000)
    upload_kbps: int | None = Field(default=None, gt=0, le=10_000_000)
    data_limit_mb: int | None = Field(default=None, gt=0, le=10_000_000)
    device_limit: int | None = Field(default=None, ge=1, le=100)
    is_active: bool | None = None


class HotspotPlanResponse(HotspotPlanCreate):
    id: int
    model_config = ConfigDict(from_attributes=True)


class VoucherBatchCreate(BaseModel):
    plan_id: int = Field(gt=0)
    quantity: int = Field(default=1, ge=1, le=100)
    expires_at: datetime | None = None


class VoucherResponse(BaseModel):
    id: int
    code: str
    plan_id: int
    expires_at: datetime | None
    redeemed_at: datetime | None
    redeemed_by: str | None
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class VoucherRedeemRequest(BaseModel):
    code: str = Field(min_length=15, max_length=32)
    customer_reference: str | None = Field(default=None, max_length=120)


class VoucherRedemptionResponse(BaseModel):
    code: str
    redeemed_at: datetime
    plan: HotspotPlanResponse


def _new_code() -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "SB-" + "".join(secrets.choice(alphabet) for _ in range(12))


@router.get("/plans", response_model=list[HotspotPlanResponse])
def list_plans(
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
):
    return db.scalars(select(HotspotPlan).order_by(HotspotPlan.id)).all()


@router.post("/plans", response_model=HotspotPlanResponse, status_code=status.HTTP_201_CREATED)
def create_plan(
    payload: HotspotPlanCreate,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
):
    name = payload.name.strip()
    if len(name) < 2:
        raise HTTPException(status_code=422, detail="Plan name must contain at least 2 characters")
    if db.scalar(select(HotspotPlan).where(HotspotPlan.name == name)):
        raise HTTPException(status_code=409, detail="A plan with this name already exists")
    item = HotspotPlan(**payload.model_dump(exclude={"name"}), name=name)
    db.add(item)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A plan with this name already exists")
    db.refresh(item)
    return item


@router.patch("/plans/{plan_id}", response_model=HotspotPlanResponse)
def update_plan(
    plan_id: int,
    payload: HotspotPlanUpdate,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
):
    plan = db.get(HotspotPlan, plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="Hotspot plan not found")
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="At least one field must be provided")
    for field in ("price_paisa", "duration_minutes", "device_limit", "is_active"):
        if field in changes and changes[field] is None:
            raise HTTPException(status_code=422, detail=f"{field} must not be null")
    if "name" in changes:
        if changes["name"] is None:
            raise HTTPException(status_code=422, detail="Plan name must not be null")
        changes["name"] = changes["name"].strip()
        if len(changes["name"]) < 2:
            raise HTTPException(status_code=422, detail="Plan name must contain at least 2 characters")
        with db.no_autoflush:
            duplicate = db.scalar(
                select(HotspotPlan).where(HotspotPlan.id != plan_id, HotspotPlan.name == changes["name"])
            )
        if duplicate:
            raise HTTPException(status_code=409, detail="A plan with this name already exists")
    for field, value in changes.items():
        setattr(plan, field, value)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A plan with this name already exists")
    db.refresh(plan)
    return plan


@router.post("/vouchers", response_model=list[VoucherResponse], status_code=status.HTTP_201_CREATED)
def create_vouchers(
    payload: VoucherBatchCreate,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
):
    plan = db.get(HotspotPlan, payload.plan_id)
    if not plan or not plan.is_active:
        raise HTTPException(status_code=404, detail="Active hotspot plan not found")
    if payload.expires_at is not None:
        expiry = payload.expires_at
        if expiry.tzinfo is None:
            raise HTTPException(status_code=422, detail="expires_at must include a timezone")
        if expiry <= datetime.now(timezone.utc):
            raise HTTPException(status_code=422, detail="expires_at must be in the future")
        expiry = expiry.astimezone(timezone.utc)
    else:
        expiry = None

    vouchers = [
        HotspotVoucher(code=_new_code(), plan_id=plan.id, expires_at=expiry)
        for _ in range(payload.quantity)
    ]
    db.add_all(vouchers)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=503, detail="Could not issue unique voucher codes; please retry")
    for voucher in vouchers:
        db.refresh(voucher)
    return vouchers


@router.post("/vouchers/redeem", response_model=VoucherRedemptionResponse)
def redeem_voucher(payload: VoucherRedeemRequest, db: Annotated[Session, Depends(get_db)]):
    code = payload.code.strip().upper()
    voucher = db.scalar(
        select(HotspotVoucher).where(HotspotVoucher.code == code).with_for_update()
    )
    now = datetime.now(timezone.utc)
    if not voucher:
        raise HTTPException(status_code=404, detail="Voucher code not found")
    if voucher.redeemed_at is not None:
        raise HTTPException(status_code=409, detail="Voucher code has already been redeemed")
    if voucher.expires_at is not None:
        expiry = voucher.expires_at
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        else:
            expiry = expiry.astimezone(timezone.utc)
        if expiry <= now:
            raise HTTPException(status_code=410, detail="Voucher code has expired")

    plan = db.get(HotspotPlan, voucher.plan_id)
    if not plan or not plan.is_active:
        raise HTTPException(status_code=409, detail="Voucher plan is unavailable")

    result = db.execute(
        update(HotspotVoucher)
        .where(
            HotspotVoucher.id == voucher.id,
            HotspotVoucher.redeemed_at.is_(None),
            or_(HotspotVoucher.expires_at.is_(None), HotspotVoucher.expires_at > now),
        )
        .values(
            redeemed_at=now,
            redeemed_by=payload.customer_reference.strip() if payload.customer_reference else None,
        )
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="Voucher code has already been redeemed")
    db.commit()
    return VoucherRedemptionResponse(code=voucher.code, redeemed_at=now, plan=plan)


@router.get("/vouchers", response_model=list[VoucherResponse])
def list_vouchers(
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
    plan_id: int | None = Query(default=None, gt=0),
    limit: int = Query(default=100, ge=1, le=500),
):
    query = select(HotspotVoucher).order_by(HotspotVoucher.id.desc()).limit(limit)
    if plan_id is not None:
        query = query.where(HotspotVoucher.plan_id == plan_id)
    return db.scalars(query).all()
