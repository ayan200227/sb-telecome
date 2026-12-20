# SB TELECOME Security Architecture

## Security objective

Use defense in depth: prevent unauthorized access, limit blast radius, detect suspicious behavior, and recover safely. No internet-connected system can be guaranteed impossible to hack.

## Implemented in the current backend

- Argon2 password hashing.
- Short-lived signed access tokens with fixed algorithm, issuer, audience, and time claims.
- Opaque refresh tokens stored only as SHA-256 hashes; refresh rotation and logout revocation.
- Redis-backed per-IP request limits (5 login attempts/minute and 120 API requests/minute).
- Production configuration rejects SQLite and requires PostgreSQL and Redis.
- Alembic migrations are required before application startup; production startup fails closed if the database is not at the current revision.
- Router enrollment uses expiring one-time claim codes; routers receive unique bearer credentials that are stored as hashes and can be revoked.
- Firmware uploads are administrator-only, size-limited, stored under random server-generated names on a configured persistent directory, and checksummed; uploads are unverified until manually approved for a verified hardware profile. Current downloads are administrator-only.
- HTTPS redirect, HSTS, trusted-host allowlist, no interactive API docs in production.
- Security response headers.
- CI API tests, dependency audit, Bandit static scan, Gitleaks secret scan, and CodeQL analysis.

## Required before public production launch

1. Enforce MFA for every administrator and support staff account; require phishing-resistant WebAuthn/passkeys where practical.
2. Add account recovery with verified identity, secure one-time codes, and administrator recovery controls.
3. Use a private network for PostgreSQL and Redis; TLS in transit, encryption at rest, least-privilege roles, automated encrypted backups, and tested restores.
4. Put the API behind a managed WAF/DDoS-protected reverse proxy; configure trusted proxy IPs correctly. Never trust arbitrary client-supplied forwarding headers.
5. Apply rate limits by IP, account, device, and endpoint; add credential-stuffing detection, temporary lockout, and alerting.
6. Add append-only security audit events for logins, MFA changes, admin actions, router commands, payment events, and credential rotation. Never log passwords, tokens, or payment secrets.
7. Upgrade router authentication beyond bearer-token polling before production: require per-device cryptographic identity, mutual TLS or equivalent authenticated channels, signed commands, replay protection, and revocation.
8. Verify payment webhooks cryptographically, enforce idempotency, reconcile with provider APIs, and never trust browser redirects as proof of payment.
9. Add a documented incident response plan, secret rotation, restore drills, external penetration test, dependency/SBOM review, and privacy/data-retention controls.
10. Back up the firmware storage volume, monitor capacity, and add retention/quota controls before accepting uploads at scale.

## Operational protections for GitHub and deployment

- Protect the default branch with mandatory pull-request review and passing checks.
- Require MFA/passkeys for all GitHub organization and deployment accounts.
- Use short-lived deployment credentials / OIDC instead of long-lived cloud keys.
- Keep production secrets in a secret manager, never in Git, frontend bundles, logs, or issue trackers.
- Restrict CI permissions to the minimum required; pin third-party Actions to verified full commit SHAs before production use.
- Enable GitHub private vulnerability reporting and secret scanning/push protection where available.
- Separate development, staging, and production accounts, networks, databases, and credentials.

## Important deployment boundary

The current repository is not a deployed service. GitHub Actions passing does not prove the hosted application, routers, payment integrations, DNS, WAF, or cloud accounts are secure. A production security review must cover the complete deployed environment.
