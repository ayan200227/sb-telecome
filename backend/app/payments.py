"""Plan purchases with server-verified payment confirmation.

Security rules enforced here:
 * The amount is taken from the plan on the server, never from the client.
 * A payment counts only when a webhook with a valid HMAC-SHA256 signature says so; browser
   redirects or client-reported status are never trusted.
 * Webhook events are idempotent (unique event id) and amount/currency are re-checked.
 * Payments are disabled unless PAYMENTS_ENABLED=true and PAYMENT_WEBHOOK_SECRET is set.

Provider note: this implements a provider-agnostic signed webhook. A specific gateway (for
example bKash or SSLCommerz) needs a small adapter that creates the checkout session and maps
that provider's callback onto the same event shape, once merchant credentials exist.
"""

import hashlib
import hmac
from datetime import datetime
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import audit
from app.auth import get_current_user
from app.config import settings
from app.database import get_db
from app.hotspot import _new_code
from app.models import HotspotPlan, HotspotVoucher, PaymentEvent, PaymentOrder, User
from app.routers import require_admin
from app.timeutil import utcnow

router = APIRouter(prefix="/payments", tags=["payments"])
PROVIDER = "signed-webhook"


class OrderCreate(BaseModel):
    plan_id: int = Field(gt=0)


class OrderResponse(BaseModel):
    id: str
    plan_id: int
    amount_paisa: int
    currency: str = "BDT"
    status: str
    created_at: datetime
    paid_at: datetime | None = None
    voucher_code: str | None = None
    model_config = ConfigDict(from_attributes=True)


class WebhookEvent(BaseModel):
    event_id: str = Field(min_length=1, max_length=128)
    order_id: str = Field(min_length=36, max_length=36)
    status: Literal["paid", "failed"]
    amount_paisa: int = Field(ge=0)
    currency: Literal["BDT"]


def payments_ready() -> bool:
    return bool(settings.payments_enabled and settings.payment_webhook_secret)


def sign_webhook(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def _order_response(db: Session, order: PaymentOrder) -> OrderResponse:
    code = None
    if order.status == "paid" and order.voucher_id is not None:
        voucher = db.get(HotspotVoucher, order.voucher_id)
        code = voucher.code if voucher else None
    return OrderResponse(id=order.id, plan_id=order.plan_id, amount_paisa=order.amount_paisa, status=order.status,
                         created_at=order.created_at, paid_at=order.paid_at, voucher_code=code)


@router.post("/orders", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
def create_order(
    payload: OrderCreate,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(get_current_user)],
):
    if not payments_ready():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Payments are not enabled")
    plan = db.get(HotspotPlan, payload.plan_id)
    if plan is None or not plan.is_active:
        raise HTTPException(status_code=404, detail="Active hotspot plan not found")
    if plan.price_paisa <= 0:
        raise HTTPException(status_code=422, detail="This plan is free and cannot be purchased")
    order = PaymentOrder(id=str(uuid4()), user_id=user.id, plan_id=plan.id, amount_paisa=plan.price_paisa, provider=PROVIDER)
    db.add(order)
    db.commit()
    db.refresh(order)
    return _order_response(db, order)


@router.get("/orders/{order_id}", response_model=OrderResponse)
def read_order(order_id: str, db: Annotated[Session, Depends(get_db)], user: Annotated[User, Depends(get_current_user)]):
    order = db.get(PaymentOrder, order_id)
    if order is None or (order.user_id != user.id and not user.is_admin):
        raise HTTPException(status_code=404, detail="Order not found")
    return _order_response(db, order)


@router.get("/orders", response_model=list[OrderResponse])
def list_orders(
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
    limit: int = Query(default=100, ge=1, le=500),
):
    rows = db.scalars(select(PaymentOrder).order_by(PaymentOrder.created_at.desc()).limit(limit)).all()
    return [_order_response(db, o) for o in rows]


@router.post("/webhook")
async def payment_webhook(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    x_sb_signature: Annotated[str | None, Header()] = None,
):
    if not payments_ready():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Payments are not enabled")
    body = await request.body()
    expected = sign_webhook(settings.payment_webhook_secret, body)
    if not x_sb_signature or not hmac.compare_digest(expected, x_sb_signature.strip().lower()):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid signature")
    try:
        event = WebhookEvent.model_validate_json(body)
    except ValidationError:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Malformed event")

    # Idempotency: the unique event id makes a redelivered event a no-op.
    db.add(PaymentEvent(event_id=event.event_id, order_id=event.order_id, status=event.status, outcome="received"))
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return {"result": "duplicate"}
    record = db.scalar(select(PaymentEvent).where(PaymentEvent.event_id == event.event_id))

    order = db.scalar(select(PaymentOrder).where(PaymentOrder.id == event.order_id).with_for_update())
    if order is None:
        record.outcome = "unknown_order"
        db.commit()
        return {"result": "ignored"}
    if order.status == "paid":
        record.outcome = "already_paid"
        db.commit()
        return {"result": "already_paid"}
    if event.status == "failed":
        order.status = "failed"
        record.outcome = "failed"
        db.commit()
        return {"result": "failed"}
    if event.amount_paisa != order.amount_paisa:
        order.status = "review"  # paid amount differs from the order: hold for a human, issue nothing
        record.outcome = "amount_mismatch"
        audit(db, None, "payment.amount_mismatch", f"order:{order.id}", f"expected={order.amount_paisa} got={event.amount_paisa}")
        db.commit()
        return {"result": "rejected"}

    voucher = HotspotVoucher(code=_new_code(), plan_id=order.plan_id)
    db.add(voucher)
    db.flush()
    order.status = "paid"
    order.paid_at = utcnow()
    order.voucher_id = voucher.id
    record.outcome = "paid"
    db.commit()  # order, voucher and event commit atomically; a failure replays safely
    return {"result": "paid"}
