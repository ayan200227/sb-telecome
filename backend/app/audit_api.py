"""Read-only admin view of the audit trail."""
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuditLog, User
from app.routers import require_admin

router = APIRouter(prefix="/audit-logs", tags=["audit"])


class AuditEntry(BaseModel):
    id: int
    actor_user_id: int | None
    action: str
    target: str | None
    detail: str | None
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


@router.get("", response_model=list[AuditEntry])
def list_audit_logs(
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
    limit: int = Query(default=100, ge=1, le=500),
):
    return db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)).all()
