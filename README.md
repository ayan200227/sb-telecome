# SB TELECOME

SB TELECOME is an open-source foundation for a router and hotspot management platform, with a model-aware OpenWrt firmware build workflow.

## Project status

This repository contains the initial backend foundation only. It is **not yet** a production-ready hotspot system, firmware builder, payment gateway, or router management service.

## Planned modules

- **API backend:** authenticated management API and health checks.
- **Router registry:** record router models, hardware targets, and supported firmware profiles.
- **Firmware pipeline:** reproducible OpenWrt builds for explicitly supported device targets.
- **Hotspot management:** customers, access plans, vouchers, sessions, and bandwidth policies.
- **Payments:** provider integrations only after official merchant credentials and webhook verification are configured.
- **Admin console:** operator and platform administration with role-based access.

## Repository layout

```text
backend/       FastAPI service
docs/          architecture and operational notes
```

## Local development

Requirements: Python 3.11+

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/health` for the service health check and `http://127.0.0.1:8000/docs` for the API schema.

## Safety and deployment

Do not flash firmware onto a router unless its exact hardware revision and supported OpenWrt target have been verified. Never store passwords, API keys, payment secrets, or router credentials in Git. Use environment variables or a secrets manager.

## License

License not yet selected.


## Backend: initial authentication foundation

The `backend/` directory now contains a FastAPI starter with SQLAlchemy account storage, Argon2 password hashing, signed short-lived JWT access tokens, and authenticated account lookup.

### Run locally

```bash
cd backend
python -m venv .venv
# Activate the virtual environment, then:
pip install -r requirements.txt
uvicorn app.main:app --reload
```

The API health endpoint is `GET /health`. The authentication endpoints are `POST /auth/token` (form fields: `username` = email, `password`) and `GET /auth/me` (Bearer token).

### Create the first administrator

Set `INITIAL_ADMIN_EMAIL` and `INITIAL_ADMIN_PASSWORD` in your shell environment. Use a unique password of at least 12 characters. Then run `python -m app.create_admin` from the `backend/` directory. This is a one-time CLI operation; there is deliberately no public administrator-registration endpoint. Never commit `.env` or real secrets. Before production, set a strong random `JWT_SECRET_KEY`, configure PostgreSQL, HTTPS, backups, rate limiting, and database migrations (Alembic).

**Status:** this is an initial backend foundation only. It has not yet been deployed or independently tested in a live environment. Router provisioning, OpenWrt image builds, hotspot vouchers, and payment gateway integrations are not implemented yet.
