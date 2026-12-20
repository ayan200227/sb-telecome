"""Admin management of deployed routers (enrollment, key rotation, remote commands)."""

import re
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import audit
from app.database import get_db
from app.hotspot_sessions import normalize_mac
from app.models import RouterCommand, RouterDevice, RouterModel, User
from app.router_commands import queue_command, router_key
from app.routers import require_admin
from app.timeutil import utcnow

router = APIRouter(prefix="/router-devices", tags=["router devices"])


class DeviceCreate(BaseModel):
    router_model_id: int = Field(gt=0)
    name: str = Field(min_length=2, max_length=120)
    hardware_id: str  # the router's primary MAC address

    @field_validator("hardware_id")
    @classmethod
    def _mac(cls, value: str) -> str:
        return normalize_mac(value)


class DeviceResponse(BaseModel):
    id: int
    router_model_id: int
    name: str
    hardware_id: str
    key_version: int
    is_active: bool
    firmware_version: str | None
    last_seen_at: datetime | None
    model_config = ConfigDict(from_attributes=True)


class DeviceWithSecret(DeviceResponse):
    # Shown exactly once; store it on the router and never in the repository.
    device_secret_hex: str


class CommandRequest(BaseModel):
    command_type: Literal["reboot"]


class CommandResponse(BaseModel):
    id: str
    router_id: int
    command_type: str
    status: str
    expires_at: datetime
    model_config = ConfigDict(from_attributes=True)


def _get_device(db: Session, device_id: int) -> RouterDevice:
    device = db.get(RouterDevice, device_id)
    if device is None:
        raise HTTPException(status_code=404, detail="Router device not found")
    return device


@router.get("", response_model=list[DeviceResponse])
def list_devices(db: Annotated[Session, Depends(get_db)], _admin: Annotated[User, Depends(require_admin)]):
    return db.scalars(select(RouterDevice).order_by(RouterDevice.id)).all()


@router.post("", response_model=DeviceWithSecret, status_code=status.HTTP_201_CREATED)
def enroll_device(
    payload: DeviceCreate,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(require_admin)],
):
    if db.get(RouterModel, payload.router_model_id) is None:
        raise HTTPException(status_code=404, detail="Router model not found")
    device = RouterDevice(router_model_id=payload.router_model_id, name=payload.name.strip(), hardware_id=payload.hardware_id)
    db.add(device)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A router with this name or hardware ID already exists")
    audit(db, admin, "device.enroll", f"device:{device.id}", device.name)
    db.commit()
    db.refresh(device)
    secret = router_key(device.id, device.key_version).hex()
    return DeviceWithSecret(**DeviceResponse.model_validate(device).model_dump(), device_secret_hex=secret)


@router.post("/{device_id}/rotate-key", response_model=DeviceWithSecret)
def rotate_key(
    device_id: int,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(require_admin)],
):
    device = _get_device(db, device_id)
    device.key_version += 1
    # Commands signed with the old key would be rejected by the router; cancel them.
    for command in db.scalars(select(RouterCommand).where(RouterCommand.router_id == device.id, RouterCommand.status == "pending")):
        command.status = "cancelled"
    audit(db, admin, "device.rotate_key", f"device:{device.id}")
    db.commit()
    db.refresh(device)
    secret = router_key(device.id, device.key_version).hex()
    return DeviceWithSecret(**DeviceResponse.model_validate(device).model_dump(), device_secret_hex=secret)


@router.post("/{device_id}/deactivate", response_model=DeviceResponse)
def deactivate_device(
    device_id: int,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(require_admin)],
):
    device = _get_device(db, device_id)
    device.is_active = False
    audit(db, admin, "device.deactivate", f"device:{device.id}")
    db.commit()
    db.refresh(device)
    return device


@router.post("/{device_id}/commands", response_model=CommandResponse, status_code=status.HTTP_201_CREATED)
def send_command(
    device_id: int,
    payload: CommandRequest,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(require_admin)],
):
    device = _get_device(db, device_id)
    if not device.is_active:
        raise HTTPException(status_code=409, detail="Router device is deactivated")
    command = queue_command(db, device, payload.command_type, {}, ttl_minutes=15)
    audit(db, admin, "device.command", f"device:{device.id}", payload.command_type)
    db.commit()
    db.refresh(command)
    return command
