import json
from datetime import datetime, timedelta, timezone

from app.hotspot_sessions import expire_sessions
from app.models import HotspotSession, HotspotVoucher, RouterCommand
from tests.conftest import agent_call, make_device, make_plan, make_voucher

MAC1, MAC2 = "AA:BB:CC:00:00:01", "aa-bb-cc-00-00-02"


def redeem(api, code, mac, router_id):
    return api.client.post("/hotspot/redeem", json={"code": code, "client_mac": mac, "router_id": router_id})


def setup(api, admin, **plan):
    p = make_plan(api.client, admin, **plan)
    d = make_device(api.client, admin)
    return p, d, make_voucher(api.client, admin, p["id"])


def test_redeem_creates_session_and_signed_authorize_command(api, admin):
    plan, device, code = setup(api, admin, download_kbps=5000, data_limit_mb=100)
    r = redeem(api, code, MAC1, device["id"])
    assert r.status_code == 201, r.text
    session = r.json()
    assert session["client_mac"] == "aa:bb:cc:00:00:01" and session["status"] == "active"
    cmds = agent_call(api.client, device, "GET", "/agent/commands").json()
    assert [c["type"] for c in cmds] == ["authorize_session"]
    payload = json.loads(cmds[0]["payload"])
    assert payload["session_id"] == session["id"] and payload["download_kbps"] == 5000 and payload["data_limit_mb"] == 100


def test_voucher_is_single_use_for_a_second_device_over_the_limit(api, admin):
    plan, device, code = setup(api, admin, device_limit=1)
    assert redeem(api, code, MAC1, device["id"]).status_code == 201
    assert redeem(api, code, MAC2, device["id"]).status_code == 409
    again = redeem(api, code, MAC1, device["id"])  # same device is idempotent
    assert again.status_code == 201


def test_voucher_allows_extra_devices_up_to_plan_limit(api, admin):
    plan, device, code = setup(api, admin, device_limit=2)
    assert redeem(api, code, MAC1, device["id"]).status_code == 201
    assert redeem(api, code, MAC2, device["id"]).status_code == 201
    assert redeem(api, code, "aa:bb:cc:00:00:03", device["id"]).status_code == 409


def test_invalid_inputs_give_one_generic_error(api, admin):
    plan, device, code = setup(api, admin)
    for payload in (
        {"code": "SB-DOESNOTEXIST", "client_mac": MAC1, "router_id": device["id"]},
        {"code": code, "client_mac": MAC1, "router_id": 9999},
    ):
        r = api.client.post("/hotspot/redeem", json=payload)
        assert r.status_code == 400 and "Invalid" in r.json()["detail"]
    assert api.client.post("/hotspot/redeem", json={"code": code, "client_mac": "bad", "router_id": device["id"]}).status_code == 422


def test_expired_and_inactive_vouchers_cannot_be_redeemed(api, admin):
    plan, device, code = setup(api, admin)
    with api.Session() as db:
        v = db.query(HotspotVoucher).one()
        v.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    assert redeem(api, code, MAC1, device["id"]).status_code == 400


def test_sessions_expire_and_router_is_told_to_deauthorize(api, admin):
    plan, device, code = setup(api, admin)
    sid = redeem(api, code, MAC1, device["id"]).json()["id"]
    with api.Session() as db:
        db.get(HotspotSession, sid).expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
        assert expire_sessions(db) == 1
        assert expire_sessions(db) == 0
        types = sorted(c.command_type for c in db.query(RouterCommand))
    assert types == ["authorize_session", "deauthorize_session"]
    assert api.client.get("/hotspot/sessions?status=expired", headers=admin).json()[0]["ended_reason"] == "time_expired"
    assert redeem(api, code, MAC2, device["id"]).status_code in (400, 409)  # window over


def test_admin_can_revoke_session(api, admin):
    plan, device, code = setup(api, admin)
    sid = redeem(api, code, MAC1, device["id"]).json()["id"]
    r = api.client.post(f"/hotspot/sessions/{sid}/revoke", headers=admin)
    assert r.status_code == 200 and r.json()["status"] == "revoked"
    assert api.client.post(f"/hotspot/sessions/{sid}/revoke", headers=admin).status_code == 409
    assert redeem(api, code, MAC1, device["id"]).status_code == 409  # revoked voucher is not reusable


def test_usage_report_enforces_data_limit_across_devices(api, admin):
    plan, device, code = setup(api, admin, device_limit=2, data_limit_mb=10)
    s1 = redeem(api, code, MAC1, device["id"]).json()["id"]
    s2 = redeem(api, code, MAC2, device["id"]).json()["id"]
    mb = 1024 * 1024
    r = agent_call(api.client, device, "POST", "/agent/usage", {"sessions": [{"session_id": s1, "bytes_used": 6 * mb}, {"session_id": s2, "bytes_used": 3 * mb}]})
    assert r.status_code == 200
    assert {s["status"] for s in api.client.get("/hotspot/sessions", headers=admin).json()} == {"active"}
    agent_call(api.client, device, "POST", "/agent/usage", {"sessions": [{"session_id": s2, "bytes_used": 5 * mb}]})
    sessions = api.client.get("/hotspot/sessions", headers=admin).json()
    assert {s["status"] for s in sessions} == {"expired"} and {s["ended_reason"] for s in sessions} == {"data_limit_reached"}


def test_usage_counters_never_decrease_and_other_routers_sessions_are_ignored(api, admin):
    plan, device, code = setup(api, admin)
    other = make_device(api.client, admin, model_id=device["router_model_id"], mac="aa:bb:cc:dd:ee:09", name="Other")
    sid = redeem(api, code, MAC1, device["id"]).json()["id"]
    agent_call(api.client, device, "POST", "/agent/usage", {"sessions": [{"session_id": sid, "bytes_used": 500}]})
    agent_call(api.client, device, "POST", "/agent/usage", {"sessions": [{"session_id": sid, "bytes_used": 100}]})
    agent_call(api.client, other, "POST", "/agent/usage", {"sessions": [{"session_id": sid, "bytes_used": 10**9}]})
    assert api.client.get("/hotspot/sessions", headers=admin).json()[0]["bytes_used"] == 500
