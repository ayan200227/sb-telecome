# Incident response

Use this when an account, router, credential or the API may be compromised.

## 1. Classify (within 1 hour)

- **Critical**: attacker has admin access, a router signing key or a secret is exposed, or payment data or
  customer data is accessed without authorisation.
- **High**: a single account shows suspicious sign-ins, or a firmware or payment event is unexpected.
- **Low**: failed login spikes that stay inside the lockout and rate limits.

Record the start time, what was observed, and who is handling it in the audit log or your incident tracker.

## 2. Contain

- Affected user accounts: `python -m app.account_recovery --email <email> --disable --revoke-sessions`.
  Revoking sessions also invalidates their access tokens immediately, because the API checks the session on every request.
- Leaked router key: rotate it from the router devices screen (`POST /router-devices/{id}/rotate-key`) and deactivate the device if needed.
- Leaked `JWT_SECRET_KEY`: rotate it, which signs out every user. Rotating `ROUTER_MASTER_KEY` requires re-enrolling every router.
- Leaked `PAYMENT_WEBHOOK_SECRET`: set `PAYMENTS_ENABLED=false` first, then rotate the secret with the merchant.
- Suspected database compromise: restrict network access to the database and keep a copy of the logs before changing anything.

## 3. Investigate

- Audit log: `GET /audit-logs` (admin) or query the `audit_logs` table directly. The table is append-only for the application role.
- Sign-in activity: failed attempts are counted per account. A lock is recorded only as a behaviour, so check the
  reverse proxy and application logs for the source IP addresses.
- Router activity: review `router_commands`, `router_nonces` and `hotspot_sessions` for the affected devices.

## 4. Recover

- Reset affected users' passwords through the portal (`/portal/`), and reset their MFA with the recovery command.
- Restore from a backup only if data was altered. Use `scripts/restore_drill.sh` to check the backup first.
- Re-enable accounts only after the user has confirmed the change, using `--enable`.

## 5. Notify and learn

- Inform affected customers and any regulator your jurisdiction requires. Bangladesh-specific obligations should be
  checked with counsel. This document does not provide legal advice.
- Write a short post-incident review: cause, timeline, what detected it, what to change. Add a test or alert for the gap.
