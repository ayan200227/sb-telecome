import hmac

from app.router_commands import command_signature
from tests.conftest import agent_call, make_device


def test_signed_heartbeat_succeeds_and_updates_router(api, admin):
    device = make_device(api.client, admin)
    r = agent_call(api.client, device, "POST", "/agent/heartbeat", {"firmware_version": "23.05.5"})
    assert r.status_code == 200 and "server_time" in r.json()
    listed = api.client.get("/router-devices", headers=admin).json()[0]
    assert listed["firmware_version"] == "23.05.5" and listed["last_seen_at"]


def test_agent_rejects_missing_wrong_stale_and_replayed_requests(api, admin):
    device = make_device(api.client, admin)
    assert api.client.post("/agent/heartbeat", json={}).status_code == 422  # no auth headers at all
    forged = dict(device, device_secret_hex="00" * 32)
    assert agent_call(api.client, forged, "POST", "/agent/heartbeat", {}).status_code == 401
    assert agent_call(api.client, device, "POST", "/agent/heartbeat", {}, timestamp=1).status_code == 401
    assert agent_call(api.client, device, "POST", "/agent/heartbeat", {}, nonce="n" * 16).status_code == 200
    assert agent_call(api.client, device, "POST", "/agent/heartbeat", {}, nonce="n" * 16).status_code == 401  # replay


def test_signature_covers_body_and_path(api, admin):
    from tests.conftest import signed_headers
    device = make_device(api.client, admin)
    headers, _ = signed_headers(device, "POST", "/agent/heartbeat", {"firmware_version": "a"})
    tampered = api.client.post("/agent/heartbeat", headers=headers, json={"firmware_version": "b"})
    assert tampered.status_code == 401
    headers, raw = signed_headers(device, "POST", "/agent/heartbeat", {})
    assert api.client.request("POST", "/agent/usage", headers=headers, content=raw).status_code == 401


def test_key_rotation_invalidates_old_secret_and_cancels_commands(api, admin):
    device = make_device(api.client, admin)
    assert api.client.post(f"/router-devices/{device['id']}/commands", json={"command_type": "reboot"}, headers=admin).status_code == 201
    rotated = api.client.post(f"/router-devices/{device['id']}/rotate-key", headers=admin).json()
    assert rotated["device_secret_hex"] != device["device_secret_hex"]
    assert agent_call(api.client, device, "POST", "/agent/heartbeat", {}).status_code == 401
    assert agent_call(api.client, rotated, "GET", "/agent/commands").json() == []


def test_deactivated_router_is_locked_out(api, admin):
    device = make_device(api.client, admin)
    api.client.post(f"/router-devices/{device['id']}/deactivate", headers=admin)
    assert agent_call(api.client, device, "POST", "/agent/heartbeat", {}).status_code == 401


def test_commands_are_signed_and_router_can_verify_and_ack(api, admin):
    device = make_device(api.client, admin)
    api.client.post(f"/router-devices/{device['id']}/commands", json={"command_type": "reboot"}, headers=admin)
    commands = agent_call(api.client, device, "GET", "/agent/commands").json()
    assert len(commands) == 1
    c = commands[0]
    expected = command_signature(bytes.fromhex(device["device_secret_hex"]), c["id"], device["id"], c["type"], c["payload"], c["expires_at"])
    assert hmac.compare_digest(expected, c["signature"])
    ack = agent_call(api.client, device, "POST", f"/agent/commands/{c['id']}/ack", {"success": True})
    assert ack.status_code == 204
    assert agent_call(api.client, device, "POST", f"/agent/commands/{c['id']}/ack", {"success": True}).status_code == 409
    assert agent_call(api.client, device, "GET", "/agent/commands").json() == []


def test_router_cannot_ack_another_routers_command(api, admin):
    d1 = make_device(api.client, admin)
    d2 = make_device(api.client, admin, model_id=d1["router_model_id"], mac="aa:bb:cc:dd:ee:02", name="Router 2")
    api.client.post(f"/router-devices/{d1['id']}/commands", json={"command_type": "reboot"}, headers=admin)
    c = agent_call(api.client, d1, "GET", "/agent/commands").json()[0]
    assert agent_call(api.client, d2, "POST", f"/agent/commands/{c['id']}/ack", {"success": True}).status_code == 404


def test_enrollment_validates_input_and_uniqueness(api, admin):
    d = make_device(api.client, admin)
    dup = api.client.post("/router-devices", json={"router_model_id": d["router_model_id"], "name": "Other", "hardware_id": "AA-BB-CC-DD-EE-01"}, headers=admin)
    assert dup.status_code == 409
    bad = api.client.post("/router-devices", json={"router_model_id": d["router_model_id"], "name": "Z1", "hardware_id": "nope"}, headers=admin)
    assert bad.status_code == 422
