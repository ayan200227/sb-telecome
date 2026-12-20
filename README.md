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
- Public voucher redemption with duplicate-use and expiry protection.
- Admin API updates for router catalog records and hotspot plans.
- Same-origin administrator web interface for managing router models, plans, and vouchers.
- One-time router enrollment codes and admin-controlled per-router license issue/revocation with optional expiry.
- Administrator firmware-image uploads tied to an exact router profile, SHA-256 checksums, and manual verification status.
- Basic API tests for authentication, router catalog, hotspot plans, and voucher issuance; GitHub Actions CI workflow.

Not implemented yet: actual OpenWrt image compilation, device flashing, customer firmware downloads, a router-side enrollment/license agent, live hotspot session enforcement, customer accounts, payment gateway processing, and production hosting.

## Repository layout

```text
backend/
  app/                  FastAPI application
    static/             Same-origin administrator interface
  migrations/            Alembic schema migrations
  tests/                API tests
  alembic.ini            Migration configuration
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
alembic upgrade head
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/admin` for the administrator interface, `http://127.0.0.1:8000/docs` for API documentation, and `http://127.0.0.1:8000/health` for the database-backed health check.

The admin UI keeps access and refresh tokens in memory only. Closing or reloading the tab ends the local session; sign in again rather than persisting bearer tokens in browser storage.

Run tests:

```bash
pip install -r requirements-dev.txt
APP_ENV=test PYTHONPATH=. pytest -q
```

## First administrator

From the `backend/` directory, after applying migrations with `alembic upgrade head`, set `INITIAL_ADMIN_EMAIL` and `INITIAL_ADMIN_PASSWORD` in the environment. Use a unique password of at least 12 characters, then run:

```bash
python -m app.create_admin
```

This is a one-time CLI operation. Never commit `.env`, passwords, JWT secrets, payment credentials, or router credentials. Before deploying a new version, apply reviewed migrations using `alembic upgrade head`. Production requires a strong random `JWT_SECRET_KEY`, PostgreSQL, HTTPS, backups, rate limiting, monitoring, and an existing writable persistent directory configured with an absolute `FIRMWARE_STORAGE_DIR` path. Mount durable storage at the same path for every API instance; uploaded image files are not stored in the database.

For an existing database created by an earlier release, take and verify a backup first. Since the initial migration represents the existing schema, inspect the database to confirm all current tables and columns match `backend/app/models.py`, then run `alembic stamp head` once to mark that schema as baselined. Do not stamp an empty or partially migrated database.

## Security baseline and production gate

Security controls currently in the code:
- Passwords are hashed with Argon2 via pwdlib; there is no public administrator-registration endpoint.
- Production requires an explicit random JWT signing secret of at least 32 characters; local development has a clearly named development-only default.
- Access tokens expire within 5–60 minutes (15 minutes by default) and require issuer, audience, expiry, issued-at, and not-before claims.
- The signing algorithm is fixed to HS256 in code; the token cannot select its own algorithm.
- Redis-backed shared rate limits: 5 login attempts/minute per client IP and 120 API requests/minute per client IP. Production startup requires Redis and PostgreSQL; configuration fails closed if SQLite or a missing Redis URL is selected.
- API responses include baseline browser security headers. In production, HTTPS redirect, HSTS, trusted-host allowlisting, and disabled interactive API docs are enabled.
- Alembic owns schema creation and upgrades; the API no longer creates tables during startup. Production startup verifies that the database is at the current migration head.
- GitHub Actions applies and checks migrations, runs automated API tests, and performs a scheduled Python dependency vulnerability audit.

This is a security baseline, not a claim of complete production security. Before handling real customers or money, still implement and independently test: MFA for privileged accounts, account lockout and recovery, CSRF protection if cookie-based sessions are introduced, least-privilege database credentials, encrypted backups and restore drills, centralized monitoring/alerting, formal secret scanning and incident response, router mutual authentication and signed commands, and payment webhook signature/idempotency checks. Refresh-token rotation and revocation are implemented in the API but still require production-grade concurrency testing and operational monitoring. Production deployment must set `APP_ENV=production`, a unique random `JWT_SECRET_KEY`, and exact `ALLOWED_HOSTS`; terminate HTTPS correctly at the trusted proxy and configure proxy headers safely.

## Router and firmware safety

A router must not be offered a firmware image until its exact model, hardware revision, flash layout, and OpenWrt target are verified. Similar model names do not prove compatibility. Build a separate image for each verified hardware profile; there is no safe universal image for different routers. The catalog stores candidate profiles as unsupported by default; adding a record does not mean a firmware image exists or is safe to flash. A shared licensing API can serve multiple verified models, but the firmware build and recovery procedure remain model-specific.

The admin dashboard's **Firmware images** tab accepts `.bin`, `.img`, `.itb`, and `.trx` files up to 128 MiB. Upload a separately built image for its exact catalog profile. Uploads are unverified by default; approval requires an already verified router profile and written test notes. The dashboard displays each image's SHA-256 checksum. Changing a router's hardware identity is blocked after an image is attached; create a new catalog entry instead. This registry stores and serves images to administrators only—it does not build, flash, or provide customer downloads.

## Hotspot and router license APIs

Authenticated administrators can manage plans at `GET/POST/PATCH /hotspot/plans`, issue up to 100 voucher codes per request at `POST /hotspot/vouchers`, and list issued codes at `GET /hotspot/vouchers`. `POST /hotspot/vouchers/redeem` atomically redeems an unexpired voucher for an active plan. Router enforcement, customer identity, and live session tracking are not implemented yet.

Administrators can generate a 24-hour, one-time enrollment code for a verified router model at `POST /router-devices/enrollments`. A router agent exchanges the code and its generated device UUID at `POST /router-devices/enroll`, then receives a unique bearer token. Admins can issue an optional-expiry license at `POST /router-devices/{id}/license`, revoke it with `DELETE` on that route, and list device/license status at `GET /router-devices`. An enrolled router checks authorization at `POST /router-devices/license/check`; only the device token is returned at enrollment and only its hash is stored.

The router-side agent and hotspot switch are not included yet. A `hotspot_enabled` response is authorization state only; it does not configure or enforce OpenWrt services until a compatible agent is built and installed.

## Payments

No real payments are enabled. Payment success must be verified server-to-server using official provider integration and signed webhooks; a browser redirect or client-side status is not proof of payment.

## License

Not selected yet.
