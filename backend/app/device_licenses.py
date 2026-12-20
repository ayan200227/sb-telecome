"""Router enrollment and administrator-managed hotspot licenses."""

import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import RouterDevice, RouterLicense, RouterModel, User
from app.routers import require_admin
from app.security import hash_refresh_token

router = APIRouter(prefix="/router-devices", tags=["router licensing"])
device_bearer = HTTPBearer()
CLAIM_CODE_HOURS = 24


class EnrollmentCreate(BaseModel):
    router_model_id: int = Field(gt=0)


class EnrollmentResponse(BaseModel):
    device_id: int
    router_model: str
    claim_code: str
    claim_expires_at: datetime


class DeviceClaimRequest(BaseModel):
    claim_code: str = Field(min_length=32, max_length=64)
    device_uid: UUID
    firmware_version: str | None = Field(default=None, max_length=64)


class DeviceClaimResponse(BaseModel):
    device_token: str
    license_check_path: str = "/router-devices/license/check"


class LicenseIssueRequest(BaseModel):
    expires_at: datetime | None = None


class DeviceLicenseStatus(BaseModel):
    licensed: bool
    hotspot_enabled: bool
    expires_at: datetime | None = None
    reason: str | None = None


class RouterDeviceResponse(BaseModel):
    id: int
    router_model_id: int
    router_model: str
    device_uid: str | None
    firmware_version: str | None
    is_enrolled: bool
    is_active: bool
    enrolled_at: datetime | None
    last_seen_at: datetime | None
    created_at: datetime
    license_active: bool
    license_expires_at: datetime | None
    license_revoked_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _current_license(db: Session, device_id: int) -> RouterLicense | None:
    return db.scalar(
        select(RouterLicense)
        .where(RouterLicense.device_id == device_id)
        .order_by(RouterLicense.id.desc())
        .limit(1)
    )


def _device_response(db: Session, device: RouterDevice) -> RouterDeviceResponse:
    router_model = db.get(RouterModel, device.router_model_id)
    license_record = _current_license(db, device.id)
    now = datetime.now(timezone.utc)
    license_active = bool(
        device.is_active
        and router_model
        and router_model.supported
        and license_record
        and license_record.revoked_at is None
        and (license_record.expires_at is None or _utc(license_record.expires_at) > now)
    )
    return RouterDeviceResponse(
        id=device.id,
        router_model_id=device.router_model_id,
        router_model=f"{router_model.vendor} {router_model.model}" if router_model else "Unknown",
        device_uid=device.device_uid,
        firmware_version=device.firmware_version,
        is_enrolled=device.enrolled_at is not None,
        is_active=device.is_active,
        enrolled_at=device.enrolled_at,
        last_seen_at=device.last_seen_at,
        created_at=device.created_at,
        license_active=license_active,
        license_expires_at=license_record.expires_at if license_record else None,
        license_revoked_at=license_record.revoked_at if license_record else None,
    )


def _authenticated_device(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(device_bearer)],
    db: Annotated[Session, Depends(get_db)],
) -> RouterDevice:
    token_hash = hash_refresh_token(credentials.credentials)
    device = db.scalar(select(RouterDevice).where(RouterDevice.device_token_hash == token_hash))
    if not device or not device.is_active or device.enrolled_at is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid router credentials")
    return device


@router.get("", response_model=list[RouterDeviceResponse])
def list_devices(
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
):
    devices = db.scalars(select(RouterDevice).order_by(RouterDevice.id.desc())).all()
    return [_device_response(db, device) for device in devices]


@router.post("/enrollments", response_model=EnrollmentResponse, status_code=status.HTTP_201_CREATED)
def create_enrollment(
    payload: EnrollmentCreate,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
):
    router_model = db.get(RouterModel, payload.router_model_id)
    if not router_model or not router_model.supported:
        raise HTTPException(status_code=409, detail="Only verified router models can be enrolled")

    claim_code = secrets.token_urlsafe(32)
    claim_expires_at = datetime.now(timezone.utc) + timedelta(hours=CLAIM_CODE_HOURS)
    device = RouterDevice(
        router_model_id=router_model.id,
        claim_token_hash=hash_refresh_token(claim_code),
        claim_expires_at=claim_expires_at,
    )
    db.add(device)
    db.commit()
    db.refresh(device)
    return EnrollmentResponse(
        device_id=device.id,
        router_model=f"{router_model.vendor} {router_model.model}",
        claim_code=claim_code,
        claim_expires_at=claim_expires_at,
    )


@router.post("/enroll", response_model=DeviceClaimResponse)
def claim_device(payload: DeviceClaimRequest, db: Annotated[Session, Depends(get_db)]):
    claim_hash = hash_refresh_token(payload.claim_code)
    device = db.scalar(
        select(RouterDevice).where(RouterDevice.claim_token_hash == claim_hash).with_for_update()
    )
    if not device:
        raise HTTPException(status_code=404, detail="Enrollment code is invalid or already used")

    now = datetime.now(timezone.utc)
    if not device.claim_expires_at or _utc(device.claim_expires_at) <= now:
        raise HTTPException(status_code=410, detail="Enrollment code has expired")
    router_model = db.get(RouterModel, device.router_model_id)
    if not device.is_active or not router_model or not router_model.supported:
        raise HTTPException(status_code=409, detail="Router model is unavailable for enrollment")

    device_token = secrets.token_urlsafe(48)
    result = db.execute(
        update(RouterDevice)
        .where(
            RouterDevice.id == device.id,
            RouterDevice.claim_token_hash == claim_hash,
            RouterDevice.device_uid.is_(None),
            RouterDevice.claim_expires_at > now,
            RouterDevice.is_active.is_(True),
        )
        .values(
            device_uid=str(payload.device_uid),
            device_token_hash=hash_refresh_token(device_token),
            firmware_version=payload.firmware_version,
            claim_token_hash=None,
            enrolled_at=now,
        )
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="Enrollment code has already been used")
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Router identity is already enrolled")
    return DeviceClaimResponse(device_token=device_token)


@router.post("/license/check", response_model=DeviceLicenseStatus)
def check_device_license(
    device: Annotated[RouterDevice, Depends(_authenticated_device)],
    db: Annotated[Session, Depends(get_db)],
):
    now = datetime.now(timezone.utc)
    device.last_seen_at = now
    router_model = db.get(RouterModel, device.router_model_id)
    license_record = _current_license(db, device.id)
    db.commit()
    if not router_model or not router_model.supported:
        return DeviceLicenseStatus(licensed=False, hotspot_enabled=False, reason="hardware_unsupported")
    if not license_record:
        return DeviceLicenseStatus(licensed=False, hotspot_enabled=False, reason="license_missing")
    if license_record.revoked_at is not None:
        return DeviceLicenseStatus(licensed=False, hotspot_enabled=False, reason="license_revoked")
    if license_record.expires_at is not None and _utc(license_record.expires_at) <= now:
        return DeviceLicenseStatus(
            licensed=False,
            hotspot_enabled=False,
            expires_at=license_record.expires_at,
            reason="license_expired",
        )
    return DeviceLicenseStatus(
        licensed=True,
        hotspot_enabled=True,
        expires_at=license_record.expires_at,
    )


@router.post("/{device_id}/license", response_model=RouterDeviceResponse)
def issue_license(
    device_id: int,
    payload: LicenseIssueRequest,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
):
    device = db.scalar(
        select(RouterDevice).where(RouterDevice.id == device_id).with_for_update()
    )
    if not device:
        raise HTTPException(status_code=404, detail="Router not found")
    router_model = db.get(RouterModel, device.router_model_id)
    if not device.is_active or device.enrolled_at is None:
        raise HTTPException(status_code=409, detail="Router must be active and enrolled before licensing")
    if not router_model or not router_model.supported:
        raise HTTPException(status_code=409, detail="Only verified router models can be licensed")
    if payload.expires_at is not None:
        if payload.expires_at.tzinfo is None:
            raise HTTPException(status_code=422, detail="expires_at must include a timezone")
        if _utc(payload.expires_at) <= datetime.now(timezone.utc):
            raise HTTPException(status_code=422, detail="expires_at must be in the future")

    now = datetime.now(timezone.utc)
    previous_licenses = db.scalars(
        select(RouterLicense)
        .where(RouterLicense.device_id == device.id, RouterLicense.revoked_at.is_(None))
        .with_for_update()
    ).all()
    for existing in previous_licenses:
        existing.revoked_at = now
    db.add(RouterLicense(
        device_id=device.id,
        expires_at=_utc(payload.expires_at) if payload.expires_at else None,
    ))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Could not issue router license")
    db.refresh(device)
    return _device_response(db, device)


@router.delete("/{device_id}/license", response_model=RouterDeviceResponse)
def revoke_license(
    device_id: int,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
):
    device = db.scalar(
        select(RouterDevice).where(RouterDevice.id == device_id).with_for_update()
    )
    if not device:
        raise HTTPException(status_code=404, detail="Router not found")
    current = _current_license(db, device.id)
    if not current or current.revoked_at is not None:
        raise HTTPException(status_code=409, detail="Router has no active license")
    current.revoked_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(device)
    return _device_response(db, device)


@router.post("/{device_id}/revoke", response_model=RouterDeviceResponse)
def revoke_device(
    device_id: int,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
):
    device = db.scalar(
        select(RouterDevice).where(RouterDevice.id == device_id).with_for_update()
    )
    if not device:
        raise HTTPException(status_code=404, detail="Router not found")
    device.is_active = False
    for license_record in db.scalars(
        select(RouterLicense).where(
            RouterLicense.device_id == device.id,
            RouterLicense.revoked_at.is_(None),
        )
    ):
        license_record.revoked_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(device)
    return _device_response(db, device)
