from tests.conftest import login, register_customer


def test_customer_registration_login_and_profile(api):
    headers = register_customer(api.client)
    me = api.client.get("/customers/me", headers=headers)
    assert me.status_code == 200 and me.json()["email"] == "cust@example.com"
    assert api.client.get("/auth/me", headers=headers).json()["is_admin"] is False


def test_customer_registration_rejects_duplicates_and_weak_passwords(api):
    register_customer(api.client)
    dup = api.client.post("/customers/register", json={"email": "CUST@example.com", "password": "customer-password-1", "full_name": "Again"})
    assert dup.status_code == 409
    weak = api.client.post("/customers/register", json={"email": "x@example.com", "password": "short", "full_name": "Xy"})
    assert weak.status_code == 422
    bad_phone = api.client.post("/customers/register", json={"email": "y@example.com", "password": "customer-password-1", "full_name": "Yy", "phone": "abc"})
    assert bad_phone.status_code == 422


def test_customer_cannot_use_admin_endpoints(api):
    headers = register_customer(api.client)
    for path in ("/customers", "/hotspot/plans", "/router-devices", "/audit-logs", "/firmware/builds", "/payments/orders", "/hotspot/sessions"):
        assert api.client.get(path, headers=headers).status_code == 403, path


def test_admin_ui_is_served_with_strict_csp(api):
    r = api.client.get("/admin/")
    assert r.status_code == 200 and "SB TELECOME Admin" in r.text
    csp = r.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp
    assert api.client.get("/admin/admin.js").status_code == 200


def test_admin_actions_are_audited(api, admin):
    from tests.conftest import make_plan
    make_plan(api.client, admin)
    entries = api.client.get("/audit-logs", headers=admin).json()
    assert any(e["action"] == "plan.create" for e in entries)
