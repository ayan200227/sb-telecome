"""Admin-managed router hardware catalog."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import FirmwareArtifact, RouterModel, User

router = APIRouter(prefix="/router-models", tags=["router catalog"])


class RouterModelCreate(BaseModel):
    vendor: str = Field(min_length=1, max_length=80)
    model: str = Field(min_length=1, max_length=120)
    hardware_revision: str = Field(min_length=1, max_length=80)
    openwrt_target: str = Field(min_length=1, max_length=120)
    profile: str = Field(min_length=1, max_length=120)
    notes: str | None = Field(default=None, max_length=1000)


class RouterModelUpdate(BaseModel):
    vendor: str | None = Field(default=None, min_length=1, max_length=80)
    model: str | None = Field(default=None, min_length=1, max_length=120)
    hardware_revision: str | None = Field(default=None, min_length=1, max_length=80)
    openwrt_target: str | None = Field(default=None, min_length=1, max_length=120)
    profile: str | None = Field(default=None, min_length=1, max_length=120)
    notes: str | None = Field(default=None, max_length=1000)
    supported: bool | None = None


class RouterModelResponse(RouterModelCreate):
    id: int
    supported: bool

    model_config = {"from_attributes": True}


def require_admin(user: Annotated[User, Depends(get_current_user)]) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Administrator access required")
    return user


@router.get("", response_model=list[RouterModelResponse])
def list_router_models(
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
):
    return db.scalars(select(RouterModel).order_by(RouterModel.vendor, RouterModel.model)).all()


@router.post("", response_model=RouterModelResponse, status_code=status.HTTP_201_CREATED)
def create_router_model(
    payload: RouterModelCreate,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
):
    for field in ("vendor", "model", "hardware_revision", "openwrt_target", "profile"):
        value = getattr(payload, field).strip()
        if not value:
            raise HTTPException(status_code=422, detail=f"{field} must not be blank")
        setattr(payload, field, value)
    duplicate = db.scalar(
        select(RouterModel).where(
            RouterModel.vendor == payload.vendor,
            RouterModel.model == payload.model,
            RouterModel.hardware_revision == payload.hardware_revision,
        )
    )
    if duplicate:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This exact hardware revision is already registered")
    item = RouterModel(**payload.model_dump(), supported=False)
    db.add(item)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="This exact hardware revision is already registered")
    db.refresh(item)
    return item


@router.patch("/{router_id}", response_model=RouterModelResponse)
def update_router_model(
    router_id: int,
    payload: RouterModelUpdate,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
):
    item = db.get(RouterModel, router_id)
    if not item:
        raise HTTPException(status_code=404, detail="Router model not found")
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=422, detail="At least one field must be provided")
    if "supported" in changes and changes["supported"] is None:
        raise HTTPException(status_code=422, detail="supported must not be null")

    for field, value in changes.items():
        if field in {"vendor", "model", "hardware_revision", "openwrt_target", "profile"}:
            if value is None:
                raise HTTPException(status_code=422, detail=f"{field} must not be null")
            value = value.strip()
            if not value:
                raise HTTPException(status_code=422, detail=f"{field} must not be blank")
            changes[field] = value

    identity_fields = {"vendor", "model", "hardware_revision", "openwrt_target", "profile"}
    identity_changes = {
        field for field in identity_fields
        if field in changes and changes[field] != getattr(item, field)
    }
    if identity_changes and db.scalar(
        select(FirmwareArtifact.id).where(FirmwareArtifact.router_model_id == router_id).limit(1)
    ):
        raise HTTPException(
            status_code=409,
            detail="Create a new router catalog entry to change hardware identity after uploading firmware",
        )

    for field, value in changes.items():
        setattr(item, field, value)

    with db.no_autoflush:
        duplicate = db.scalar(
            select(RouterModel).where(
                RouterModel.id != router_id,
                RouterModel.vendor == item.vendor,
                RouterModel.model == item.model,
                RouterModel.hardware_revision == item.hardware_revision,
            )
        )
    if duplicate:
        raise HTTPException(status_code=409, detail="This exact hardware revision is already registered")

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="This exact hardware revision is already registered")
    db.refresh(item)
    return item
