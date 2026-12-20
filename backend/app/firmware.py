"""Firmware build requests for verified router hardware (builds run in a separate worker process)."""

import json
import re
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import audit
from app.database import get_db
from app.models import FirmwareBuild, RouterModel, RouterVerification, User
from app.routers import require_admin

router = APIRouter(tags=["firmware"])

VERSION_RE = re.compile(r"^\d{2}\.\d{2}\.\d{1,2}$")  # exact release such as 23.05.5; no "snapshot"
PACKAGE_RE = re.compile(r"^[a-z0-9][a-z0-9._+-]{0,62}$")
TARGET_RE = re.compile(r"^[a-z0-9_-]+/[a-z0-9_-]+$")
PROFILE_RE = re.compile(r"^[A-Za-z0-9._+-]{1,120}$")


class VerifyRequest(BaseModel):
    flash_layout: str = Field(min_length=3, max_length=200)
    evidence: str = Field(min_length=20, max_length=2000)  # e.g. OpenWrt Table-of-Hardware link + test notes


class BuildRequest(BaseModel):
    router_model_id: int = Field(gt=0)
    openwrt_version: str
    packages: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("openwrt_version")
    @classmethod
    def _version(cls, value: str) -> str:
        if not VERSION_RE.match(value):
            raise ValueError("openwrt_version must be an exact release like 23.05.5")
        return value

    @field_validator("packages")
    @classmethod
    def _packages(cls, value: list[str]) -> list[str]:
        for name in value:
            if not PACKAGE_RE.match(name):
                raise ValueError(f"invalid package name: {name!r}")
        return sorted(set(value))


class BuildResponse(BaseModel):
    id: int
    router_model_id: int
    openwrt_version: str
    packages: list[str]
    status: str
    image_filename: str | None
    image_sha256: str | None
    log: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    model_config = ConfigDict(from_attributes=True)


def _build_response(build: FirmwareBuild) -> BuildResponse:
    return BuildResponse(
        id=build.id, router_model_id=build.router_model_id, openwrt_version=build.openwrt_version,
        packages=json.loads(build.packages or "[]"), status=build.status, image_filename=build.image_filename,
        image_sha256=build.image_sha256, log=build.log, created_at=build.created_at,
        started_at=build.started_at, finished_at=build.finished_at,
    )


@router.post("/router-models/{model_id}/verify", status_code=status.HTTP_200_OK)
def verify_router_model(
    model_id: int,
    payload: VerifyRequest,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(require_admin)],
):
    model = db.get(RouterModel, model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Router model not found")
    if not TARGET_RE.match(model.openwrt_target) or not PROFILE_RE.match(model.profile):
        raise HTTPException(status_code=422, detail="Catalog target/profile format is not buildable; fix the record first")
    existing = db.scalar(select(RouterVerification).where(RouterVerification.router_model_id == model.id))
    if existing:
        existing.verified_by_id = admin.id
        existing.flash_layout = payload.flash_layout
        existing.evidence = payload.evidence
    else:
        db.add(RouterVerification(router_model_id=model.id, verified_by_id=admin.id,
                                  flash_layout=payload.flash_layout, evidence=payload.evidence))
    model.supported = True
    audit(db, admin, "router_model.verify", f"router_model:{model.id}")
    db.commit()
    return {"id": model.id, "supported": True}


@router.post("/router-models/{model_id}/unverify", status_code=status.HTTP_200_OK)
def unverify_router_model(
    model_id: int,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(require_admin)],
):
    model = db.get(RouterModel, model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Router model not found")
    model.supported = False
    audit(db, admin, "router_model.unverify", f"router_model:{model.id}")
    db.commit()
    return {"id": model.id, "supported": False}


@router.post("/firmware/builds", response_model=BuildResponse, status_code=status.HTTP_201_CREATED)
def request_build(
    payload: BuildRequest,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(require_admin)],
):
    model = db.get(RouterModel, payload.router_model_id)
    if model is None:
        raise HTTPException(status_code=404, detail="Router model not found")
    if not model.supported:
        raise HTTPException(status_code=409, detail="This exact hardware revision is not verified; no image may be built")
    build = FirmwareBuild(router_model_id=model.id, openwrt_version=payload.openwrt_version,
                          packages=json.dumps(payload.packages), requested_by_id=admin.id)
    db.add(build)
    db.flush()
    audit(db, admin, "firmware.build_request", f"build:{build.id}", f"model={model.id} v={payload.openwrt_version}")
    db.commit()
    db.refresh(build)
    return _build_response(build)


@router.get("/firmware/builds", response_model=list[BuildResponse])
def list_builds(
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
    limit: int = Query(default=50, ge=1, le=200),
):
    return [_build_response(b) for b in db.scalars(select(FirmwareBuild).order_by(FirmwareBuild.id.desc()).limit(limit))]


@router.get("/firmware/builds/{build_id}", response_model=BuildResponse)
def read_build(build_id: int, db: Annotated[Session, Depends(get_db)], _admin: Annotated[User, Depends(require_admin)]):
    build = db.get(FirmwareBuild, build_id)
    if build is None:
        raise HTTPException(status_code=404, detail="Build not found")
    return _build_response(build)


@router.get("/firmware/builds/{build_id}/artifact")
def download_artifact(build_id: int, db: Annotated[Session, Depends(get_db)], _admin: Annotated[User, Depends(require_admin)]):
    build = db.get(FirmwareBuild, build_id)
    if build is None or build.status != "succeeded" or not build.artifact_path:
        raise HTTPException(status_code=404, detail="No artifact available for this build")
    return FileResponse(build.artifact_path, filename=build.image_filename, headers={"X-Image-SHA256": build.image_sha256 or ""})
