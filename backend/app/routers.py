"""Admin-managed router hardware catalog."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import audit
from app.auth import get_current_user
from app.database import get_db
from app.models import RouterModel, User

router = APIRouter(prefix="/router-models", tags=["router catalog"])


class RouterModelCreate(BaseModel):
    vendor: str = Field(min_length=1, max_length=80)
    model: str = Field(min_length=1, max_length=120)
    hardware_revision: str = Field(min_length=1, max_length=80)
    openwrt_target: str = Field(min_length=1, max_length=120)
    profile: str = Field(min_length=1, max_length=120)
    notes: str | None = Field(default=None, max_length=1000)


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
    admin: Annotated[User, Depends(require_admin)],
):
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
    db.flush()
    audit(db, admin, "router_model.create", f"router_model:{item.id}", f"{item.vendor} {item.model} {item.hardware_revision}")
    db.commit()
    db.refresh(item)
    return item
