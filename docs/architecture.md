# SB TELECOME architecture

## Initial service boundary

One FastAPI service (`backend/app`) covers identity, router catalog and fleet, hotspot sessions, payments and the admin UI. Firmware builds run in a separate worker process (`app.firmware_worker`); routers run `router-agent/sb-agent.sh`.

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

## Router control channel

Routers poll `/agent/*`. Each request carries `X-Router-Id`, `X-Timestamp` (60 s skew), a single-use `X-Nonce`, and `X-Signature = HMAC-SHA256(key, METHOD\nPATH\nTS\nNONCE\nSHA256(body))`. The per-router key is `HMAC(ROUTER_MASTER_KEY, "sb-router-key:<id>:<key_version>")`, shown once at enrollment and invalidated by rotation. Server commands carry their own HMAC over `id, router_id, type, payload, expiry`, so a compromised network path cannot make a router run forged commands.

## Session lifecycle

Redeem (atomic single-use claim) -> session + signed `authorize_session` -> router enforces time/speed/quota and reports usage -> server ends the session on expiry, data limit or admin revoke and queues `deauthorize_session`.

## Status of delivery phases

Phases 1-6 are implemented in code, with the gateway-specific payment adapter and real-hardware validation still open; phase 7 (production hardening) is the remaining work.
