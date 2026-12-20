"""Administrator-managed, model-specific firmware artifact uploads."""

import hashlib
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.config import settings
from app.database import get_db
from app.models import FirmwareArtifact, RouterModel, User
from app.routers import require_admin

router = APIRouter(prefix="/firmware-images", tags=["firmware images"])
MAX_IMAGE_SIZE_BYTES = 128 * 1024 * 1024
ALLOWED_SUFFIXES = {".bin", ".img", ".itb", ".trx"}


class FirmwareVerificationRequest(BaseModel):
    verification_notes: str = Field(min_length=10, max_length=1000)


class FirmwareArtifactResponse(BaseModel):
    id: int
    router_model_id: int
    vendor: str
    model: str
    hardware_revision: str
    openwrt_target: str
    profile: str
    filename: str
    firmware_version: str
    image_type: str
    sha256: str
    size_bytes: int
    is_verified: bool
    verification_notes: str | None
    verified_at: datetime | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


def _storage_root() -> Path:
    if settings.firmware_storage_dir:
        return settings.firmware_storage_dir
    return Path(__file__).resolve().parents[1] / "firmware"


def _response(db: Session, artifact: FirmwareArtifact) -> FirmwareArtifactResponse:
    model = db.get(RouterModel, artifact.router_model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Router model not found")
    return FirmwareArtifactResponse(
        id=artifact.id,
        router_model_id=artifact.router_model_id,
        vendor=model.vendor,
        model=model.model,
        hardware_revision=model.hardware_revision,
        openwrt_target=model.openwrt_target,
        profile=model.profile,
        filename=artifact.filename,
        firmware_version=artifact.firmware_version,
        image_type=artifact.image_type,
        sha256=artifact.sha256,
        size_bytes=artifact.size_bytes,
        is_verified=artifact.is_verified,
        verification_notes=artifact.verification_notes,
        verified_at=artifact.verified_at,
        created_at=artifact.created_at,
    )


@router.get("", response_model=list[FirmwareArtifactResponse])
def list_firmware_images(
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
    router_model_id: int | None = None,
):
    query = select(FirmwareArtifact).order_by(FirmwareArtifact.id.desc())
    if router_model_id is not None:
        if router_model_id < 1:
            raise HTTPException(status_code=422, detail="router_model_id must be positive")
        query = query.where(FirmwareArtifact.router_model_id == router_model_id)
    artifacts = db.scalars(query).all()
    return [_response(db, artifact) for artifact in artifacts]


@router.post("", response_model=FirmwareArtifactResponse, status_code=status.HTTP_201_CREATED)
def upload_firmware_image(
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(require_admin)],
    router_model_id: Annotated[int, Form(gt=0)],
    firmware_version: Annotated[str, Form(min_length=1, max_length=80)],
    image_type: Annotated[Literal["factory", "sysupgrade", "recovery"], Form()],
    file: Annotated[UploadFile, File()],
):
    model = db.get(RouterModel, router_model_id)
    if not model:
        raise HTTPException(status_code=404, detail="Router model not found")

    original_name = (file.filename or "").replace("\\", "/")
    filename = PurePosixPath(original_name).name
    suffix = Path(filename).suffix.lower()
    if not filename or suffix not in ALLOWED_SUFFIXES:
        raise HTTPException(status_code=422, detail="Upload a .bin, .img, .itb, or .trx firmware image")
    firmware_version = firmware_version.strip()
    if not firmware_version:
        raise HTTPException(status_code=422, detail="Firmware version must not be blank")

    storage_root = _storage_root()
    try:
        storage_root.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise HTTPException(status_code=503, detail="Firmware storage is unavailable") from error

    storage_key = str(uuid.uuid4())
    temporary_path = storage_root / f".{storage_key}.part"
    final_path = storage_root / f"{storage_key}{suffix}"
    digest = hashlib.sha256()
    size = 0
    try:
        with temporary_path.open("xb") as destination:
            while chunk := file.file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_IMAGE_SIZE_BYTES:
                    raise HTTPException(status_code=413, detail="Firmware image exceeds the 128 MiB upload limit")
                digest.update(chunk)
                destination.write(chunk)
        if size == 0:
            raise HTTPException(status_code=422, detail="Firmware image cannot be empty")
        os.replace(temporary_path, final_path)
    except HTTPException:
        temporary_path.unlink(missing_ok=True)
        raise
    except OSError as error:
        temporary_path.unlink(missing_ok=True)
        raise HTTPException(status_code=503, detail="Could not store firmware image") from error

    safe_filename = "".join(character for character in filename if character.isprintable())[:255]
    artifact = FirmwareArtifact(
        router_model_id=model.id,
        uploaded_by_id=admin.id,
        storage_key=storage_key,
        filename=safe_filename,
        firmware_version=firmware_version.strip(),
        image_type=image_type,
        sha256=digest.hexdigest(),
        size_bytes=size,
    )
    db.add(artifact)
    try:
        db.commit()
    except SQLAlchemyError as error:
        db.rollback()
        final_path.unlink(missing_ok=True)
        raise HTTPException(status_code=503, detail="Could not register firmware image") from error
    db.refresh(artifact)
    return _response(db, artifact)


@router.post("/{artifact_id}/verify", response_model=FirmwareArtifactResponse)
def verify_firmware_image(
    artifact_id: int,
    payload: FirmwareVerificationRequest,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(require_admin)],
):
    artifact = db.get(FirmwareArtifact, artifact_id)
    if not artifact:
        raise HTTPException(status_code=404, detail="Firmware image not found")
    model = db.get(RouterModel, artifact.router_model_id)
    if not model or not model.supported:
        raise HTTPException(status_code=409, detail="Verify the exact router hardware profile before approving its image")
    notes = payload.verification_notes.strip()
    if len(notes) < 10:
        raise HTTPException(status_code=422, detail="Verification notes must contain at least 10 characters")
    artifact.is_verified = True
    artifact.verification_notes = notes
    artifact.verified_by_id = admin.id
    artifact.verified_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(artifact)
    return _response(db, artifact)


@router.delete("/{artifact_id}/verification", response_model=FirmwareArtifactResponse)
def unverify_firmware_image(
    artifact_id: int,
    payload: FirmwareVerificationRequest,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
):
    artifact = db.get(FirmwareArtifact, artifact_id)
    if not artifact:
        raise HTTPException(status_code=404, detail="Firmware image not found")
    notes = payload.verification_notes.strip()
    if len(notes) < 10:
        raise HTTPException(status_code=422, detail="Verification notes must contain at least 10 characters")
    artifact.is_verified = False
    artifact.verification_notes = notes
    artifact.verified_by_id = None
    artifact.verified_at = None
    db.commit()
    db.refresh(artifact)
    return _response(db, artifact)


@router.get("/{artifact_id}/download")
def download_firmware_image(
    artifact_id: int,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
):
    artifact = db.get(FirmwareArtifact, artifact_id)
    if not artifact:
        raise HTTPException(status_code=404, detail="Firmware image not found")
    image_path = _storage_root() / f"{artifact.storage_key}{Path(artifact.filename).suffix.lower()}"
    if not image_path.is_file():
        raise HTTPException(status_code=404, detail="Firmware image file is missing from storage")
    return FileResponse(
        image_path,
        media_type="application/octet-stream",
        filename=artifact.filename,
        headers={"X-Firmware-SHA256": artifact.sha256},
    )
