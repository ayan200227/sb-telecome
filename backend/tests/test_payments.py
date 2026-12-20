import json

import pytest

from app.config import settings
from app.payments import sign_webhook
from tests.conftest import make_plan, register_customer

SECRET = "w" * 40


@pytest.fixture()
def pay(monkeypatch):
    monkeypatch.setattr(settings, "payments_enabled", True)
    monkeypatch.setattr(settings, "payment_webhook_secret", SECRET)


def webhook(client, event, secret=SECRET, signature=None):
    body = json.dumps(event).encode()
    sig = signature if signature is not None else sign_webhook(secret, body)
    return client.post("/payments/webhook", content=body, headers={"X-SB-Signature": sig, "Content-Type": "application/json"})


def event(order, **kw):
    return {"event_id": "evt-1", "order_id": order["id"], "status": "paid", "amount_paisa": order["amount_paisa"], "currency": "BDT", **kw}


def test_payments_are_disabled_by_default(api, admin):
    customer = register_customer(api.client)
    plan = make_plan(api.client, admin)
    assert api.client.post("/payments/orders", json={"plan_id": plan["id"]}, headers=customer).status_code == 503
    assert api.client.post("/payments/webhook", content=b"{}").status_code == 503


def test_paid_webhook_issues_exactly_one_voucher(api, admin, pay):
    customer = register_customer(api.client)
    plan = make_plan(api.client, admin, price_paisa=5000)
    order = api.client.post("/payments/orders", json={"plan_id": plan["id"]}, headers=customer).json()
    assert order["amount_paisa"] == 5000 and order["status"] == "pending" and order["voucher_code"] is None
    assert webhook(api.client, event(order)).json() == {"result": "paid"}
    assert webhook(api.client, event(order)).json() == {"result": "duplicate"}  # same event id
    assert webhook(api.client, event(order, event_id="evt-2")).json() == {"result": "already_paid"}
    done = api.client.get(f"/payments/orders/{order['id']}", headers=customer).json()
    assert done["status"] == "paid" and done["voucher_code"].startswith("SB-")
    assert len(api.client.get("/hotspot/vouchers", headers=admin).json()) == 1


def test_invalid_or_missing_signature_is_rejected(api, admin, pay):
    customer = register_customer(api.client)
    plan = make_plan(api.client, admin)
    order = api.client.post("/payments/orders", json={"plan_id": plan["id"]}, headers=customer).json()
    assert webhook(api.client, event(order), secret="x" * 40).status_code == 401
    assert webhook(api.client, event(order), signature="").status_code == 401
    assert api.client.get(f"/payments/orders/{order['id']}", headers=customer).json()["status"] == "pending"


def test_amount_mismatch_holds_order_and_issues_nothing(api, admin, pay):
    customer = register_customer(api.client)
    plan = make_plan(api.client, admin, price_paisa=5000)
    order = api.client.post("/payments/orders", json={"plan_id": plan["id"]}, headers=customer).json()
    assert webhook(api.client, event(order, amount_paisa=1)).json() == {"result": "rejected"}
    assert api.client.get(f"/payments/orders/{order['id']}", headers=customer).json()["status"] == "review"
    assert api.client.get("/hotspot/vouchers", headers=admin).json() == []


def test_failed_status_and_malformed_events(api, admin, pay):
    customer = register_customer(api.client)
    plan = make_plan(api.client, admin)
    order = api.client.post("/payments/orders", json={"plan_id": plan["id"]}, headers=customer).json()
    assert webhook(api.client, event(order, status="failed")).json() == {"result": "failed"}
    assert webhook(api.client, {"nonsense": True}).status_code == 422


def test_customers_cannot_read_each_others_orders_or_buy_free_plans(api, admin, pay):
    c1 = register_customer(api.client)
    c2 = register_customer(api.client, email="other@example.com")
    plan = make_plan(api.client, admin)
    order = api.client.post("/payments/orders", json={"plan_id": plan["id"]}, headers=c1).json()
    assert api.client.get(f"/payments/orders/{order['id']}", headers=c2).status_code == 404
    assert api.client.get(f"/payments/orders/{order['id']}", headers=admin).status_code == 200
    free = make_plan(api.client, admin, name="Free", price_paisa=0)
    assert api.client.post("/payments/orders", json={"plan_id": free["id"]}, headers=c1).status_code == 422
    assert api.client.post("/payments/orders", json={"plan_id": 999}, headers=c1).status_code == 404


def test_enabling_payments_without_a_secret_fails_closed():
    from app.config import Settings
    with pytest.raises(ValueError):
        Settings(jwt_secret_key="k" * 40, payments_enabled=True)
