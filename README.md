# SB TELECOME

SB TELECOME is a staged router and hotspot management platform built around OpenWrt-compatible hardware.

## Current implementation status

This repository is an early backend foundation, not a production service. Implemented:

- FastAPI application with health endpoint and interactive API docs.
- Email/password login with Argon2 password hashing, short-lived JWT access tokens, persisted refresh sessions, refresh-token rotation, and logout revocation.
- One-time command-line creation of the first administrator; no public admin signup.
- Admin-only router hardware catalog. Each record includes exact hardware revision, OpenWrt target, and image profile.
- Duplicate prevention for the same vendor/model/hardware revision.
- Admin-only hotspot plan creation/listing with prices stored in paisa, duration, speed, data, and device limits.
- Admin-only bulk single-use voucher code issuance and listing, linked to active plans.
- Basic API tests for authentication, router catalog, hotspot plans, and voucher issuance; GitHub Actions CI workflow.

Not implemented yet: actual OpenWrt image compilation, device flashing, router connectivity/management, customer accounts, voucher redemption and live hotspot sessions, payment gateway processing, production hosting, and a finished web admin interface.

## Multi-business registration foundation

- Public business registration creates an owner login and a tenant in `pending` state.
- Platform administrators can list tenants (`GET /businesses`) and approve or suspend them (`PATCH /businesses/{id}/status`).
- Signed-in users can see only their own tenant memberships (`GET /businesses/me`).
- Tenant membership records are separate from platform administrator privileges. Approval is manual; registration does not grant operator privileges or start internet service.

This is the first tenant-management milestone only. Tenant-scoped customer, router, plan, voucher, billing, and reporting data still need to be implemented before onboarding real operators. Existing databases need a managed schema migration before deploying these new tables; `create_all` does not migrate existing tables.

## Repository layout

```text
backend/
  app/                  FastAPI application
  tests/                API tests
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

## Unified router and network nodes

The target design supports one portal for MikroTik RouterOS, verified OpenWrt devices, and downstream nodes through vendor-specific adapters, authenticated enrollment, heartbeat and topology services. See [docs/unified-router-node-management.md](docs/unified-router-node-management.md). This is architecture documentation only: live router connectivity, node linking, telemetry and configuration are not implemented yet. OpenWrt compatibility is device- and hardware-revision-specific, not universal.

## Router and firmware safety

A router must not be offered a firmware image until its exact model, hardware revision, flash layout, and OpenWrt target are verified. Similar model names do not prove compatibility. The catalog currently stores candidate profiles as unsupported by default; adding a record does not mean a firmware image exists or is safe to flash.

## Hotspot API

Authenticated administrators can manage plans at `GET/POST /hotspot/plans`, issue up to 100 voucher codes per request at `POST /hotspot/vouchers`, and list issued codes at `GET /hotspot/vouchers`. Voucher codes are generated server-side and linked to an active plan. Voucher redemption, router enforcement, customer identity, and live session tracking are not implemented yet.

## Payments and Bangla QR

No real payments are enabled yet. The planned Bangladesh payment layer covers bKash, Nagad, Rocket, upay, other MFS, provider/acquirer-supported Bangla QR, cards, internet banking, and payment links. The Bangla QR checkout/invoice lifecycle and secure provider verification requirements are documented in [docs/bangla-qr-payments.md](docs/bangla-qr-payments.md). Payment success must be verified server-to-server using official provider integration and signed webhooks; a browser redirect, screenshot, SMS, or client-entered transaction ID is not proof of payment. Live payment and automatic plan/voucher activation remain unimplemented until provider merchant credentials, sandbox tests, callback validation, and idempotent payment records are added.

## License

Not selected yet.

See [docs/portal-reference-and-roadmap.md](docs/portal-reference-and-roadmap.md) for the public ISP portal reference study, planned customer/reseller/NOC experiences, current implementation gaps, and safe delivery order. The reference is based on public information only; no private Swapno Network demo portal was verified or copied.\n\n## Business portal and deployment

The `frontend/` directory contains the Bangla registration/login portal and platform-admin dashboard. It currently covers tenant registration, tenant approval/suspension, hotspot plan creation, and voucher-code issuance using the API.

See [DEPLOYMENT.md](DEPLOYMENT.md) for the Docker Compose production stack (PostgreSQL, Redis, FastAPI, Caddy automatic HTTPS), required environment variables, and launch checklist. Run the stack only after setting a real domain and independent secrets.

**Not yet production-complete:** online payments, MikroTik/RouterOS provisioning and voucher redemption, automated database migrations, off-site backup automation, and operational monitoring still require implementation/configuration and real integration tests. The deployment guide describes these limitations.
