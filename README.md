# SB TELECOME

SB TELECOME is a staged router and hotspot management platform built around OpenWrt-compatible hardware.

## Current implementation status

Feature-complete backend foundation (v0.6.0). Still pre-production: see "Before going live" below.

- **Accounts**: admin login (Argon2, short-lived JWT, refresh rotation, logout revocation), one-time CLI admin creation, and customer self-registration (`POST /customers/register`; customers can never become admins through the API).
- **Router catalog and firmware**: exact-hardware catalog; a model is `supported` only after an admin records flash layout and evidence (`POST /router-models/{id}/verify`). Build requests (`POST /firmware/builds`) are refused for unverified hardware and accept only pinned releases such as `23.05.5`. A separate worker (`python -m app.firmware_worker`) downloads the official ImageBuilder, verifies its SHA-256, builds with a fixed argv (no shell) and records image checksum and log.
- **Router management**: enroll deployed routers (`/router-devices`), per-router signing key shown once, key rotation, deactivation, and remote `reboot`. Routers call `/agent/*` with HMAC-signed, timestamped, nonce-protected requests; commands they receive are signed by the server so the router can verify them. A reference agent for OpenWrt + openNDS is in `router-agent/`.
- **Hotspot sessions**: plans and vouchers, public voucher redemption (`POST /hotspot/redeem`, atomic single-use claim, device limit per plan, uniform error message), live sessions, automatic expiry sweep, per-voucher data-limit enforcement from router usage reports, admin revoke.
- **Payments**: orders priced server-side, signed-webhook confirmation (HMAC-SHA256), idempotent events, amount re-check, voucher issued only after a verified paid event. Disabled until `PAYMENTS_ENABLED=true` and `PAYMENT_WEBHOOK_SECRET` are set.
- **Admin web UI**: `/admin/` (plans, vouchers, routers, sessions, customers, orders, firmware, audit log) with a strict CSP and no inline scripts.
- **Audit log** for privileged actions (`GET /audit-logs`), tests (60+), and GitHub Actions CI.

## Before going live

Not done because it needs things this repository cannot supply: a payment-gateway adapter for your merchant (bKash, SSLCommerz, etc. need credentials and their own callback format; map it onto the signed event in `app/payments.py`), testing the firmware worker and router agent on real hardware (the signature code is verified, the `ndsctl` and ImageBuilder steps are not), `sha256sums.sig` (usign) verification in the worker, Alembic migrations, MFA for admins, a customer-facing portal UI, and the production items listed under the security baseline.

## Repository layout

```text
backend/
  app/                  FastAPI application (app/static/admin = admin UI)
  tests/                API tests
router-agent/
  sb-agent.sh           Reference OpenWrt router agent
  requirements.txt      Runtime dependencies
  requirements-dev.txt  Test dependencies
docs/
  architecture.md       System design and delivery phases
.github/workflows/
  backend-ci.yml        Automated test workflow
```

## Run locally

Requirements: Python 3.11+

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/docs` for the API documentation and `http://127.0.0.1:8000/health` for the health check.

Run tests:

```bash
pip install -r requirements-dev.txt
PYTHONPATH=. pytest -q
```

## First administrator

From the `backend/` directory, set `INITIAL_ADMIN_EMAIL` and `INITIAL_ADMIN_PASSWORD` in the environment. Use a unique password of at least 12 characters, then run:

```bash
python -m app.create_admin
```

This is a one-time CLI operation. Never commit `.env`, passwords, JWT secrets, payment credentials, or router credentials. Production requires a strong random `JWT_SECRET_KEY`, PostgreSQL, HTTPS, migrations, backups, rate limiting, and monitoring.

## Security baseline and production gate

Security controls currently in the code:
- Passwords are hashed with Argon2 via pwdlib; there is no public administrator-registration endpoint.
- JWT signing requires a deployment-provided secret of at least 32 characters; placeholder secrets are rejected.
- Access tokens expire within 5–60 minutes (15 minutes by default) and require issuer, audience, expiry, issued-at, and not-before claims.
- The signing algorithm is fixed to HS256 in code; the token cannot select its own algorithm.
- Redis-backed shared rate limits: 5 login attempts/minute per client IP and 120 API requests/minute per client IP. Production startup requires Redis and PostgreSQL; configuration fails closed if SQLite or a missing Redis URL is selected.
- API responses include baseline browser security headers. In production, HTTPS redirect, HSTS, trusted-host allowlisting, and disabled interactive API docs are enabled.
- GitHub Actions runs automated API tests and a scheduled Python dependency vulnerability audit.

This is a security baseline, not a claim of complete production security. Before handling real customers or money, still implement and independently test: MFA for privileged accounts, account lockout and recovery, CSRF protection if cookie-based sessions are introduced, Alembic database migrations, least-privilege database credentials, encrypted backups and restore drills, centralized monitoring/alerting, formal secret scanning and incident response, router mutual authentication and signed commands, and payment webhook signature/idempotency checks. Refresh-token rotation and revocation are implemented in the API but still require production-grade concurrency testing and operational monitoring. Production deployment must set `APP_ENV=production`, a unique random `JWT_SECRET_KEY`, and exact `ALLOWED_HOSTS`; terminate HTTPS correctly at the trusted proxy and configure proxy headers safely.

## Router and firmware safety

Set `ROUTER_MASTER_KEY` (separate from `JWT_SECRET_KEY`) in production; per-router keys are derived from it. A router must not be offered a firmware image until its exact model, hardware revision, flash layout, and OpenWrt target are verified. Similar model names do not prove compatibility. The catalog currently stores candidate profiles as unsupported by default; adding a record does not mean a firmware image exists or is safe to flash.

## Hotspot API

Authenticated administrators manage plans at `GET/POST /hotspot/plans`, issue up to 100 voucher codes per request at `POST /hotspot/vouchers`, and list codes at `GET /hotspot/vouchers`. Captive portals redeem codes at `POST /hotspot/redeem` (`code`, `client_mac`, `router_id`); admins list and revoke sessions at `/hotspot/sessions`.

## Payments

Payments are off by default. Payment success must be verified server-to-server using official provider integration and signed webhooks; a browser redirect or client-side status is not proof of payment.

## License

Not selected yet.
