# SB TELECOME architecture

## Initial service boundary

The first service is a FastAPI application. It currently exposes only a health endpoint. No customer, router, payment, or voucher operation is active yet.

## Planned components

1. **Identity and access** — secure operator accounts, password hashing, session/token lifecycle, and role-based authorization.
2. **Router inventory** — router model, exact hardware revision, OpenWrt target, flash layout, and verified image profile.
3. **Firmware builder** — isolated build workers, pinned OpenWrt source/version, checksums, build logs, and artifact retention.
4. **Hotspot control plane** — customers, plans, vouchers, active sessions, quotas, and bandwidth policies.
5. **Payment adapters** — official provider APIs, signed webhook validation, idempotency, and reconciliation.
6. **Administration UI** — tenant/operator workflows and audit history.

## Firmware safety rules

- Never assume two routers with similar names use the same hardware target.
- Require exact model and hardware revision before selecting an image.
- Build and test in an isolated worker; do not run firmware build commands inside the API process.
- Publish image checksum, source revision, target profile, and build log with every artifact.
- Clearly label unsupported devices; do not offer a flash image for them.

## Delivery phases

- Phase 1: API foundation and automated tests.
- Phase 2: database, identity, and audit logging.
- Phase 3: router inventory and supported-device catalog.
- Phase 4: isolated OpenWrt build pipeline and artifact verification.
- Phase 5: hotspot plans, vouchers, and router integration.
- Phase 6: payment integrations after merchant onboarding and credentials.
- Phase 7: production hardening, monitoring, backups, and deployment.

## Payment integrity

A payment must never be marked successful merely because a browser says so. The backend must verify provider signatures/status server-to-server, use idempotency to prevent duplicate credits, and retain an audit record. Until those integrations exist, no real payment should be accepted.


## Unified MikroTik and OpenWrt network management

See [docs/unified-router-node-management.md](unified-router-node-management.md) for the multi-vendor router adapters, authenticated node enrollment, topology/heartbeat model, monitoring, safe configuration workflow, compatibility matrix and staged rollout plan. This is the target architecture; live router connectivity and node management are not implemented yet.
