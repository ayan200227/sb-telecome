"""Voucher redemption, live session lifecycle, data-limit enforcement, and admin session controls."""

import re
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.audit import audit
from app.database import get_db
from app.models import HotspotPlan, HotspotSession, HotspotVoucher, RouterDevice, User
from app.router_commands import queue_command
from app.routers import require_admin
from app.timeutil import aware, utcnow

router = APIRouter(prefix="/hotspot", tags=["hotspot sessions"])

MAC_RE = re.compile(r"^([0-9a-f]{2}:){5}[0-9a-f]{2}$")
INVALID_VOUCHER = "Invalid, expired, or already used voucher code"


def normalize_mac(value: str) -> str:
    mac = value.strip().lower().replace("-", ":")
    if not MAC_RE.match(mac):
        raise ValueError("client_mac must look like aa:bb:cc:dd:ee:ff")
    return mac


class RedeemRequest(BaseModel):
    code: str = Field(min_length=6, max_length=32)
    client_mac: str
    router_id: int = Field(gt=0)

    @field_validator("client_mac")
    @classmethod
    def _mac(cls, value: str) -> str:
        return normalize_mac(value)


class SessionResponse(BaseModel):
    id: int
    plan_id: int
    router_id: int
    client_mac: str
    status: str
    started_at: datetime
    expires_at: datetime
    bytes_used: int
    ended_reason: str | None = None
    model_config = ConfigDict(from_attributes=True)


def _authorize_payload(session: HotspotSession, plan: HotspotPlan) -> dict:
    return {
        "session_id": session.id,
        "client_mac": session.client_mac,
        "expires_at": int(aware(session.expires_at).timestamp()),
        "download_kbps": plan.download_kbps,
        "upload_kbps": plan.upload_kbps,
        "data_limit_mb": plan.data_limit_mb,
    }


def end_session(db: Session, session: HotspotSession, reason: str, status_value: str = "expired") -> None:
    """Mark a session finished and ask its router to cut the device off."""
    if session.status != "active":
        return
    session.status = status_value
    session.ended_reason = reason
    router_device = db.get(RouterDevice, session.router_id)
    if router_device is not None and router_device.is_active:
        queue_command(db, router_device, "deauthorize_session",
                      {"session_id": session.id, "client_mac": session.client_mac}, ttl_minutes=24 * 60)


def expire_sessions(db: Session) -> int:
    """Expire every active session past its end time; returns how many were ended."""
    now = utcnow()
    sessions = db.scalars(
        select(HotspotSession).where(HotspotSession.status == "active", HotspotSession.expires_at <= now)
    ).all()
    for session in sessions:
        end_session(db, session, "time_expired")
    if sessions:
        db.commit()
    return len(sessions)


def enforce_data_limit(db: Session, voucher_id: int | None) -> None:
    """End all active sessions of a voucher once combined usage reaches the plan's data limit."""
    if voucher_id is None:
        return
    sessions = db.scalars(select(HotspotSession).where(HotspotSession.voucher_id == voucher_id)).all()
    if not sessions:
        return
    plan = db.get(HotspotPlan, sessions[0].plan_id)
    if plan is None or plan.data_limit_mb is None:
        return
    if sum(s.bytes_used for s in sessions) >= plan.data_limit_mb * 1024 * 1024:
        for session in sessions:
            end_session(db, session, "data_limit_reached")


@router.post("/redeem", response_model=SessionResponse, status_code=status.HTTP_201_CREATED)
def redeem_voucher(payload: RedeemRequest, db: Annotated[Session, Depends(get_db)]):
    """Public endpoint used by the captive portal. Every failure returns the same message."""
    now = utcnow()
    code = payload.code.strip().upper()
    fail = HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=INVALID_VOUCHER)

    router_device = db.get(RouterDevice, payload.router_id)
    if router_device is None or not router_device.is_active:
        raise fail
    voucher = db.scalar(select(HotspotVoucher).where(HotspotVoucher.code == code).with_for_update())
    if voucher is None:
        raise fail
    plan = db.get(HotspotPlan, voucher.plan_id)
    if plan is None or not plan.is_active:
        raise fail

    if voucher.redeemed_at is None:
        if voucher.expires_at is not None and aware(voucher.expires_at) <= now:
            raise fail
        # Atomic claim: only one concurrent request can flip redeemed_at from NULL.
        claimed = db.execute(
            update(HotspotVoucher)
            .where(HotspotVoucher.id == voucher.id, HotspotVoucher.redeemed_at.is_(None))
            .values(redeemed_at=now, redeemed_by=payload.client_mac)
        )
        if claimed.rowcount != 1:
            db.rollback()
            raise fail
        window_end = now + timedelta(minutes=plan.duration_minutes)
    else:
        window_end = aware(voucher.redeemed_at) + timedelta(minutes=plan.duration_minutes)
        if window_end <= now:
            raise fail
        existing = db.scalar(select(HotspotSession).where(
            HotspotSession.voucher_id == voucher.id, HotspotSession.client_mac == payload.client_mac,
            HotspotSession.status == "active"))
        if existing is not None:
            return existing
        active_devices = db.scalar(select(func.count()).select_from(HotspotSession).where(
            HotspotSession.voucher_id == voucher.id, HotspotSession.status == "active"))
        if active_devices == 0 or active_devices >= plan.device_limit:
            # A used-up voucher with no live session (revoked/ended) cannot be reused.
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=INVALID_VOUCHER if active_devices == 0 else "Device limit reached for this voucher")

    session = HotspotSession(
        voucher_id=voucher.id, plan_id=plan.id, router_id=router_device.id,
        client_mac=payload.client_mac, started_at=now, expires_at=window_end,
    )
    db.add(session)
    db.flush()
    queue_command(db, router_device, "authorize_session", _authorize_payload(session, plan),
                  ttl_minutes=max(1, min(plan.duration_minutes, 24 * 60)))
    db.commit()
    db.refresh(session)
    return session


@router.get("/sessions", response_model=list[SessionResponse])
def list_sessions(
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
    status_filter: str | None = Query(default=None, alias="status", pattern="^(active|expired|revoked)$"),
    limit: int = Query(default=100, ge=1, le=500),
):
    query = select(HotspotSession).order_by(HotspotSession.id.desc()).limit(limit)
    if status_filter:
        query = query.where(HotspotSession.status == status_filter)
    return db.scalars(query).all()


@router.post("/sessions/{session_id}/revoke", response_model=SessionResponse)
def revoke_session(
    session_id: int,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(require_admin)],
):
    session = db.get(HotspotSession, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")
    if session.status != "active":
        raise HTTPException(status_code=409, detail="Session is not active")
    end_session(db, session, "revoked_by_admin", status_value="revoked")
    audit(db, admin, "session.revoke", f"session:{session.id}")
    db.commit()
    db.refresh(session)
    return session
