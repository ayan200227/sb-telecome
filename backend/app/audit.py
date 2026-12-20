"""Append-only audit trail helper; callers commit together with their own change."""

from sqlalchemy.orm import Session

from app.models import AuditLog, User


def audit(db: Session, actor: User | None, action: str, target: str | None = None, detail: str | None = None) -> None:
    db.add(AuditLog(actor_user_id=actor.id if actor else None, action=action, target=target, detail=(detail or "")[:500] or None))

