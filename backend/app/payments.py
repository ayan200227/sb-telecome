"""Payment-intent ledger and HMAC-protected generic provider callback adapter.

This is a provider-neutral integration scaffold, not a live bKash/Nagad/Rocket/upay connector.
Each provider must adapt its official signature/verification rules before production use.
"""
import hashlib
import hmac
import os
import secrets
import string
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import PaymentIntent, User
from app.routers import require_admin

router = APIRouter(prefix="/payments", tags=["payments"])

SUPPORTED_PROVIDERS = {"bkash", "nagad", "rocket", "upay", "bangla_qr", "bank", "card"}


class PaymentIntentCreate(BaseModel):
    provider: str = Field(min_length=2, max_length=32)
    amount_paisa: int = Field(gt=0, le=100_000_000)


class PaymentIntentResponse(BaseModel):
    invoice_ref: str
    provider: str
    amount_paisa: int
    currency: str
    status: str
    created_at: datetime


class ProviderCallback(BaseModel):
    invoice_ref: str = Field(min_length=8, max_length=40)
    transaction_id: str = Field(min_length=3, max_length=120)
    amount_paisa: int = Field(gt=0, le=100_000_000)
    status: str = Field(pattern="^(paid|failed|expired)$")


def _response(item: PaymentIntent) -> PaymentIntentResponse:
    return PaymentIntentResponse(
        invoice_ref=item.invoice_ref,
        provider=item.provider,
        amount_paisa=item.amount_paisa,
        currency=item.currency,
        status=item.status,
        created_at=item.created_at,
    )


@router.post("/intents", response_model=PaymentIntentResponse, status_code=status.HTTP_201_CREATED)
def create_intent(
    payload: PaymentIntentCreate,
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[User, Depends(require_admin)],
):
    provider = payload.provider.strip().lower()
    if provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(status_code=422, detail="Unsupported payment provider")
    alphabet = string.ascii_uppercase + string.digits
    item = PaymentIntent(
        invoice_ref="SBP-" + "".join(secrets.choice(alphabet) for _ in range(20)),
        provider=provider,
        amount_paisa=payload.amount_paisa,
        currency="BDT",
        status="pending",
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return _response(item)


@router.get("/{invoice_ref}", response_model=PaymentIntentResponse)
def get_payment_intent(invoice_ref: str, db: Annotated[Session, Depends(get_db)]):
    item = db.scalar(select(PaymentIntent).where(PaymentIntent.invoice_ref == invoice_ref))
    if not item:
        raise HTTPException(status_code=404, detail="Payment invoice not found")
    return _response(item)


@router.get("/{invoice_ref}/qr.svg", response_class=Response)
def invoice_qr(invoice_ref: str, request: Request, db: Annotated[Session, Depends(get_db)]):
    """Return a QR that opens the invoice status page; it is not a provider payment QR."""
    item = db.scalar(select(PaymentIntent).where(PaymentIntent.invoice_ref == invoice_ref))
    if not item:
        raise HTTPException(status_code=404, detail="Payment invoice not found")
    import io
    import qrcode
    from qrcode.image.svg import SvgPathImage

    target = str(request.base_url).rstrip("/") + f"/payments/{item.invoice_ref}"
    qr = qrcode.QRCode(box_size=8, border=4)
    qr.add_data(target)
    qr.make(fit=True)
    image = qr.make_image(image_factory=SvgPathImage)
    buffer = io.BytesIO()
    image.save(buffer)
    return Response(content=buffer.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


@router.post("/{provider}/webhook", response_model=PaymentIntentResponse)
def provider_webhook(
    provider: str,
    payload: ProviderCallback,
    db: Annotated[Session, Depends(get_db)],
    x_sb_signature: Annotated[str | None, Header()] = None,
):
    """Generic signed callback adapter. Provider-specific production adapters are still required."""
    provider = provider.strip().lower()
    if provider not in SUPPORTED_PROVIDERS:
        raise HTTPException(status_code=404, detail="Provider adapter not found")
    secret = os.getenv("PAYMENT_WEBHOOK_SECRET", "")
    if len(secret) < 32:
        raise HTTPException(status_code=503, detail="Payment callback verification is not configured")
    canonical = f"{payload.invoice_ref}|{payload.transaction_id}|{payload.amount_paisa}|{payload.status}"
    expected = hmac.new(secret.encode(), canonical.encode(), hashlib.sha256).hexdigest()
    if not x_sb_signature or not hmac.compare_digest(expected, x_sb_signature.lower()):
        raise HTTPException(status_code=401, detail="Invalid payment callback signature")

    item = db.scalar(select(PaymentIntent).where(PaymentIntent.invoice_ref == payload.invoice_ref))
    if not item or item.provider != provider:
        raise HTTPException(status_code=404, detail="Payment invoice/provider mismatch")
    if item.amount_paisa != payload.amount_paisa:
        raise HTTPException(status_code=409, detail="Payment amount mismatch")
    if item.status == "paid":
        if item.transaction_id == payload.transaction_id:
            return _response(item)  # idempotent replay
        raise HTTPException(status_code=409, detail="Invoice already paid by another transaction")
    if item.status != "pending":
        raise HTTPException(status_code=409, detail="Payment invoice is no longer pending")
    if payload.status == "paid":
        item.transaction_id = payload.transaction_id
    item.status = payload.status
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Transaction ID has already been used")
    db.refresh(item)
    return _response(item)
