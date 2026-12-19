"""Tenant-scoped network-node enrollment and heartbeat API.

This first stage registers nodes and receives authenticated health heartbeats.
It does not yet execute router configuration commands or collect live sessions.
"""
import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import Business, NetworkNode, User
from app.routers import require_admin
from app.router_adapters import get_adapter_catalog

router = APIRouter(prefix="/network/nodes", tags=["network nodes"])
PROTOCOLS = {"routeros_api", "routeros_rest", "openwrt_ssh", "openwrt_ubus", "snmpv3", "agent"}


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class NodeCreate(BaseModel):
    business_id: int = Field(gt=0)
    node_name: str = Field(min_length=2, max_length=120)
    vendor: str = Field(pattern="^(mikrotik|openwrt|other)$")
    model: str | None = Field(default=None, max_length=120)
    hardware_revision: str | None = Field(default=None, max_length=80)
    management_protocol: str


class NodeEnroll(BaseModel):
    enrollment_token: str = Field(min_length=32, max_length=128)
    firmware_version: str | None = Field(default=None, max_length=120)


class NodeHeartbeat(BaseModel):
    uptime_seconds: int = Field(ge=0, le=10**9)
    cpu_percent: float | None = Field(default=None, ge=0, le=100)
    memory_percent: float | None = Field(default=None, ge=0, le=100)
    wan_status: str = Field(default="unknown", pattern="^(online|offline|unknown)$")
    agent_version: str | None = Field(default=None, max_length=64)


class NodeResponse(BaseModel):
    id: int
    business_id: int
    node_name: str
    vendor: str
    model: str | None
    hardware_revision: str | None
    firmware_version: str | None
    management_protocol: str
    status: str
    last_seen_at: datetime | None
    created_at: datetime
    model_config = {"from_attributes": True}


@router.post("/enrollment", status_code=status.HTTP_201_CREATED)
def create_enrollment(
    payload: NodeCreate,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
):
    protocol = payload.management_protocol.strip().lower()
    if protocol not in PROTOCOLS:
        raise HTTPException(status_code=422, detail="Unsupported management protocol")
    business = db.get(Business, payload.business_id)
    if not business or business.status != "approved":
        raise HTTPException(status_code=404, detail="Approved tenant not found")
    token = secrets.token_urlsafe(36)
    node = NetworkNode(
        business_id=business.id,
        node_name=payload.node_name.strip(),
        vendor=payload.vendor,
        model=payload.model,
        hardware_revision=payload.hardware_revision,
        management_protocol=protocol,
        enrollment_token_hash=_digest(token),
        enrollment_expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        status="pending",
    )
    db.add(node)
    db.commit()
    db.refresh(node)
    return {"node_id": node.id, "enrollment_token": token, "expires_in_seconds": 900,
            "instruction": "Use once over HTTPS. Store securely; it is not a router password."}


@router.post("/enroll", status_code=status.HTTP_200_OK)
def enroll_node(payload: NodeEnroll, db: Annotated[Session, Depends(get_db)]):
    node = db.scalar(select(NetworkNode).where(NetworkNode.enrollment_token_hash == _digest(payload.enrollment_token)))
    if not node or node.status != "pending" or not node.enrollment_expires_at or node.enrollment_expires_at.replace(tzinfo=timezone.utc) <= datetime.now(timezone.utc):
        raise HTTPException(status_code=401, detail="Invalid or already-used enrollment token")
    node_token = secrets.token_urlsafe(48)
    node.enrollment_token_hash = None
    node.enrollment_expires_at = None
    node.node_token_hash = _digest(node_token)
    node.firmware_version = payload.firmware_version
    node.status = "offline"
    db.commit()
    return {"node_id": node.id, "node_token": node_token,
            "instruction": "Save this token securely. It is shown only once and is used for heartbeat authentication."}


@router.post("/{node_id}/heartbeat")
def node_heartbeat(
    node_id: int,
    payload: NodeHeartbeat,
    db: Annotated[Session, Depends(get_db)],
    authorization: Annotated[str | None, Header()] = None,
):
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=401, detail="Node bearer token required")
    node = db.get(NetworkNode, node_id)
    if not node or not node.node_token_hash or not secrets.compare_digest(node.node_token_hash, _digest(token)):
        raise HTTPException(status_code=401, detail="Invalid node credentials")
    node.last_seen_at = datetime.now(timezone.utc)
    node.status = "online" if payload.wan_status != "offline" else "degraded"
    node.telemetry_json = json.dumps(payload.model_dump(), separators=(",", ":"), sort_keys=True)
    db.commit()
    return {"node_id": node.id, "status": node.status, "last_seen_at": node.last_seen_at}


@router.get("", response_model=list[NodeResponse])
def list_nodes(
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
):
    return db.scalars(select(NetworkNode).order_by(NetworkNode.id.desc()).limit(500)).all()


@router.delete("/{node_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_node(
    node_id: int,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
):
    node = db.get(NetworkNode, node_id)
    if not node:
        raise HTTPException(status_code=404, detail="Network node not found")
    node.status = "revoked"
    node.enrollment_token_hash = None
    node.enrollment_expires_at = None
    node.node_token_hash = None
    db.commit()
    return None


@router.get("/adapters/catalog")
def adapter_catalog(
    _admin: Annotated[User, Depends(require_admin)],
):
    """Show supported adapter families and current integration readiness."""
    return get_adapter_catalog()
