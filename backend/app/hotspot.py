"""Admin APIs for hotspot plans and single-use voucher issuance."""

import secrets
import string
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import audit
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
    admin: Annotated[User, Depends(require_admin)],
):
    if db.scalar(select(HotspotPlan).where(HotspotPlan.name == payload.name.strip())):
        raise HTTPException(status_code=409, detail="A plan with this name already exists")
    item = HotspotPlan(**payload.model_dump(exclude={"name"}), name=payload.name.strip())
    db.add(item)
    db.flush()
    audit(db, admin, "plan.create", f"plan:{item.id}", item.name)
    db.commit()
    db.refresh(item)
    return item


@router.post("/vouchers", response_model=list[VoucherResponse], status_code=status.HTTP_201_CREATED)
def create_vouchers(
    payload: VoucherBatchCreate,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(require_admin)],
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

    vouchers = [
        HotspotVoucher(code=_new_code(), plan_id=plan.id, expires_at=payload.expires_at)
        for _ in range(payload.quantity)
    ]
    db.add_all(vouchers)
    audit(db, admin, "voucher.issue", f"plan:{plan.id}", f"quantity={payload.quantity}")
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=503, detail="Could not issue unique voucher codes; please retry")
    for voucher in vouchers:
        db.refresh(voucher)
    return vouchers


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
