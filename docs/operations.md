# Operations

This covers deployment, the database, backups, keys, and account recovery. Security incidents are in
`docs/security/incident-response.md`.

## Deploying

1. Back up the database (`scripts/backup.sh`) and confirm the most recent backup restores (`scripts/restore_drill.sh`).
2. Set the production environment variables from `backend/.env.example`. The app refuses to start in production
   without PostgreSQL, Redis, distinct `JWT_SECRET_KEY`, `ROUTER_MASTER_KEY` and `MFA_ENCRYPTION_KEY`, SMTP, and an https `PUBLIC_BASE_URL`.
3. Run migrations as the migration role: `cd backend && DATABASE_URL=... alembic upgrade head`.
   In production the application never creates tables itself.
4. Start the API and the firmware worker (`python -m app.firmware_worker`), then check `GET /health/ready`.
   It returns 503 when the database or Redis is unreachable.

Database roles: create them with `docs/security/database-roles.sql`. The app connects as `sb_app`, and only
`sb_migrator` changes the schema.

## Keys

- `JWT_SECRET_KEY`, `ROUTER_MASTER_KEY`, `MFA_ENCRYPTION_KEY` and `PAYMENT_WEBHOOK_SECRET` must be distinct random values.
  Generate the Fernet key with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
- Store keys in the secrets manager of your host, never in the repository. Gitleaks runs in CI (`code-security.yml`).
- Rotating `MFA_ENCRYPTION_KEY` is not automatic yet. After a change, the stored TOTP seeds cannot be decrypted, so affected
  users appear as having an invalid code. Reset their MFA with the recovery command below and have them enrol again.
- The firmware worker needs `FIRMWARE_USIGN_PUBKEY_PATH` pointing at the OpenWrt usign public key for the release line you build.
  Obtain it from the OpenWrt project's published keys and verify its fingerprint through a channel other than this repository.

## Backups and restores

- `scripts/backup.sh` writes an AES-256 GPG-encrypted custom-format dump. Use `BACKUP_GPG_RECIPIENT` (public key) so the
  private key is not on the server. Schedule it daily, for example with cron, and copy the files off the host.
- `scripts/restore_drill.sh` restores the newest backup into a scratch database, checks the core tables and that an
  administrator exists, then drops the scratch database. Run it at least monthly and record the result.
- Backups are only as good as the last successful drill.

## Account recovery (operator)

Run on the server, with the production environment loaded:

```
python -m app.account_recovery --email user@example.com --unlock          # clear a lockout
python -m app.account_recovery --email user@example.com --reset-mfa       # user lost their phone and recovery codes
python -m app.account_recovery --email user@example.com --revoke-sessions # end all sessions
python -m app.account_recovery --email user@example.com --disable         # deactivate (incident)
python -m app.account_recovery --email user@example.com --enable
```

Every run writes an `account.recovery` entry to the audit log. Password resets are self-service through the portal link.

## Known limits

- The TOTP seeds are encrypted with the key above, but there is no automatic key rotation.
- Recovery codes are one-time and stored hashed. There is no email-based MFA reset; the operator command is the only fallback.
- Password reset requires working SMTP. Outside production the reset link is written to the application log instead.
- Migrations `0001` and `0002` were written but not executed against a live database in the development environment.
  Run them on a staging copy first.
