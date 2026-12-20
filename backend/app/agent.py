"""Signed endpoints called by the router agent (heartbeat, command polling, acknowledgements, usage)."""

import hmac
import re
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.hotspot_sessions import enforce_data_limit, expire_sessions
from app.models import HotspotSession, RouterCommand, RouterDevice, RouterNonce
from app.router_commands import request_signature, router_key
from app.timeutil import aware, utcnow

router = APIRouter(prefix="/agent", tags=["router agent"])

MAX_CLOCK_SKEW_SECONDS = 60
NONCE_RE = re.compile(r"^[A-Za-z0-9]{16,64}$")
SIG_RE = re.compile(r"^[0-9a-f]{64}$")


def _unauthorized() -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid router credentials")


async def authenticate_router(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    x_router_id: Annotated[int, Header()],
    x_timestamp: Annotated[int, Header()],
    x_nonce: Annotated[str, Header()],
    x_signature: Annotated[str, Header()],
) -> RouterDevice:
    if not NONCE_RE.match(x_nonce) or not SIG_RE.match(x_signature):
        raise _unauthorized()
    router_device = db.get(RouterDevice, x_router_id)
    if router_device is None or not router_device.is_active:
        raise _unauthorized()
    now = utcnow()
    if abs(int(now.timestamp()) - x_timestamp) > MAX_CLOCK_SKEW_SECONDS:
        raise _unauthorized()
    body = await request.body()
    expected = request_signature(
        router_key(router_device.id, router_device.key_version),
        request.method, request.url.path, x_timestamp, x_nonce, body,
    )
    if not hmac.compare_digest(expected, x_signature):
        raise _unauthorized()
    # Only authenticated requests consume nonce storage; a repeated nonce is a replay.
    db.add(RouterNonce(router_id=router_device.id, nonce=x_nonce))
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise _unauthorized()
    db.execute(delete(RouterNonce).where(RouterNonce.created_at < now - timedelta(minutes=10)))
    db.commit()
    return router_device


Router = Annotated[RouterDevice, Depends(authenticate_router)]


class Heartbeat(BaseModel):
    firmware_version: str | None = Field(default=None, max_length=80)


class AgentCommand(BaseModel):
    id: str
    type: str
    payload: str  # exact signed JSON string; the router verifies the signature over these bytes
    expires_at: int
    signature: str


class Ack(BaseModel):
    success: bool
    detail: str | None = Field(default=None, max_length=300)


class UsageItem(BaseModel):
    session_id: int = Field(gt=0)
    bytes_used: int = Field(ge=0, le=10**15)


class UsageReport(BaseModel):
    sessions: list[UsageItem] = Field(max_length=500)


@router.post("/heartbeat")
def heartbeat(payload: Heartbeat, router_device: Router, db: Annotated[Session, Depends(get_db)]):
    router_device.last_seen_at = utcnow()
    if payload.firmware_version:
        router_device.firmware_version = payload.firmware_version
    db.commit()
    expire_sessions(db)
    return {"server_time": int(utcnow().timestamp())}


@router.get("/commands", response_model=list[AgentCommand])
def pending_commands(router_device: Router, db: Annotated[Session, Depends(get_db)]):
    now = utcnow()
    rows = db.scalars(
        select(RouterCommand)
        .where(RouterCommand.router_id == router_device.id, RouterCommand.status == "pending", RouterCommand.expires_at > now)
        .order_by(RouterCommand.issued_at).limit(100)
    ).all()
    return [
        AgentCommand(id=c.id, type=c.command_type, payload=c.payload,
                     expires_at=int(aware(c.expires_at).timestamp()), signature=c.signature)
        for c in rows
    ]


@router.post("/commands/{command_id}/ack", status_code=status.HTTP_204_NO_CONTENT)
def acknowledge(command_id: str, payload: Ack, router_device: Router, db: Annotated[Session, Depends(get_db)]):
    command = db.get(RouterCommand, command_id)
    if command is None or command.router_id != router_device.id:
        raise HTTPException(status_code=404, detail="Command not found")
    if command.status != "pending":
        raise HTTPException(status_code=409, detail="Command already handled")
    command.status = "acked" if payload.success else "failed"
    command.acked_at = utcnow()
    command.detail = payload.detail
    db.commit()
    return None


@router.post("/usage")
def report_usage(payload: UsageReport, router_device: Router, db: Annotated[Session, Depends(get_db)]):
    now = utcnow()
    touched_vouchers: set[int] = set()
    for item in payload.sessions:
        session = db.get(HotspotSession, item.session_id)
        if session is None or session.router_id != router_device.id:
            continue  # ignore sessions that belong to other routers
        session.bytes_used = max(session.bytes_used, item.bytes_used)  # counters never go backwards
        session.last_seen_at = now
        if session.voucher_id is not None:
            touched_vouchers.add(session.voucher_id)
    db.flush()
    for voucher_id in touched_vouchers:
        enforce_data_limit(db, voucher_id)
    db.commit()
    return {"accepted": len(payload.sessions)}
