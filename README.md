# SB TELECOME

SB TELECOME is a staged router and hotspot management platform built around OpenWrt-compatible hardware.

## Current implementation status

This repository is an early backend foundation, not a production service. Implemented:

- FastAPI application with health endpoint and interactive API docs.
- Email/password login with Argon2 password hashing and short-lived JWT access tokens.
- One-time command-line creation of the first administrator; no public admin signup.
- Admin-only router hardware catalog. Each record includes exact hardware revision, OpenWrt target, and image profile.
- Duplicate prevention for the same vendor/model/hardware revision.
- Basic API tests and a GitHub Actions CI workflow.

Not implemented yet: actual OpenWrt image compilation, device flashing, router connectivity/management, customer accounts, hotspot plans/vouchers/sessions, payment gateway processing, production hosting, and a finished web admin interface.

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

## Router and firmware safety

A router must not be offered a firmware image until its exact model, hardware revision, flash layout, and OpenWrt target are verified. Similar model names do not prove compatibility. The catalog currently stores candidate profiles as unsupported by default; adding a record does not mean a firmware image exists or is safe to flash.

## Payments

No real payments are enabled. Payment success must be verified server-to-server using official provider integration and signed webhooks; a browser redirect or client-side status is not proof of payment.

## License

Not selected yet.
