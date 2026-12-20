# SB TELECOME architecture

## Initial service boundary

The first service is a FastAPI application. It exposes authentication, administrator-managed router inventory and hotspot plans, voucher issuance and single-use redemption, an administrator-only model-specific firmware artifact registry, and a database-backed health check. Customer accounts, live router sessions, payments, firmware building/flashing, and customer firmware downloads are not active yet.

## Planned components

1. **Identity and access** — secure operator accounts, password hashing, session/token lifecycle, and role-based authorization.
2. **Router inventory** — router model, exact hardware revision, OpenWrt target, flash layout, and verified image profile.
3. **Firmware registry and builder** — the admin-only registry stores uploaded images against exact hardware profiles with checksums and manual approvals; isolated build workers, pinned OpenWrt source/version, build logs, and automated artifact retention remain future work.
4. **Hotspot control plane** — plans, vouchers, device enrollment and licenses; customer accounts, active sessions, quotas, and bandwidth enforcement remain future work.
5. **Payment adapters** — official provider APIs, signed webhook validation, idempotency, and reconciliation.
6. **Administration UI** — tenant/operator workflows and audit history.

## Firmware safety rules

- Never assume two routers with similar names use the same hardware target.
- Require exact model and hardware revision before selecting an image.
- Build and publish a separate image for each verified hardware profile; never provide one generic image for multiple router models.
- Keep the licensing protocol model-independent, while validating each device against its registered and verified hardware profile.
- Build and test in an isolated worker; do not run firmware build commands inside the API process.
- Publish image checksum, source revision, target profile, and build log with every artifact.
- Keep uploaded images unverified until the exact profile has been verified and a test flash/recovery check is documented.
- Store binary artifacts on persistent mounted storage, separate from the relational database.
- Clearly label unsupported devices; do not offer a flash image for them.

## Delivery phases

- Phase 1: API foundation and automated tests.
- Phase 2: database migrations, identity, and audit logging.
- Phase 3: router inventory and supported-device catalog.
- Phase 4: isolated OpenWrt build pipeline and artifact verification.
- Phase 5: hotspot plans, vouchers, and router integration.
- Phase 6: payment integrations after merchant onboarding and credentials.
- Phase 7: production hardening, monitoring, backups, and deployment.

## Database lifecycle

Alembic owns schema creation and upgrades. Apply `alembic upgrade head` before starting the API or creating the first administrator. Startup checks the database revision outside test mode and refuses to run with missing or outdated migrations. Never use `alembic stamp head` on an empty or partially migrated database.

## Payment integrity

A payment must never be marked successful merely because a browser says so. The backend must verify provider signatures/status server-to-server, use idempotency to prevent duplicate credits, and retain an audit record. Until those integrations exist, no real payment should be accepted.
