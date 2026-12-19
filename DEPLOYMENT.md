# SB TELECOME production deployment

## Included
- FastAPI backend container running as a non-root user.
- PostgreSQL 16 and persistent Redis storage on a private Docker network.
- Caddy reverse proxy with automatic HTTPS for a real DNS name.
- Static Bangla business portal and platform-admin dashboard.
- Security response headers, production host validation, HTTPS redirect, and Redis-backed API/login rate limits.

## Required before launch
1. Provision a Linux VPS with Docker Compose v2 and open inbound TCP 80/443 (UDP 443 is optional for HTTP/3).
2. Buy or choose a domain and point its A/AAAA records to the VPS. Set DOMAIN to that exact hostname.
3. Copy `.env.example` to `.env`; replace every example value with independent cryptographically random secrets. Do not commit or send secrets in chat.
4. Run `docker compose up -d --build`, then verify `https://YOUR_DOMAIN/health` returns status ok and exercise registration, approval, login, and logout.
5. Create the first platform admin through a one-time CLI run inside the API container after migrations have completed: set `INITIAL_ADMIN_EMAIL` and `INITIAL_ADMIN_PASSWORD` in the protected environment, then run `docker compose exec api python -m app.create_admin`. Use a unique password and remove those bootstrap variables immediately afterward. The helper refuses to create another admin if one already exists.
6. Configure encrypted off-server PostgreSQL backups and test restoration before accepting real customer data.


## Important limitations
- This compose stack is a deployment foundation, not proof of a live deployment. It requires a real VPS, DNS, and secret values.
- The backend now includes Alembic configuration and an initial schema migration, and the production container runs `alembic upgrade head` before starting the API. The initial migration currently derives tables from ORM metadata; review and test it against a clean PostgreSQL database and a backup-restored database before any production upgrade.
- The router catalog is administrative metadata only; real router agent enrollment, authenticated provisioning, live session control, and voucher redemption are not implemented.
- Payment collection and verified/idempotent bKash/Nagad merchant callbacks are not implemented.
- Hotspot plans and vouchers are currently platform-admin managed and are not fully tenant-scoped. Do not treat this as a finished multi-tenant commercial portal.
- Configure a monitored backup schedule, alerting, firewall/SSH hardening, and a restore drill with the VPS provider.
- Never expose PostgreSQL or Redis ports publicly. Keep `.env` out of source control.

## GitHub Actions VPS auto-deploy (optional)

The repository includes `.github/workflows/deploy-vps.yml`. It deploys only when `main` receives a push (or a manual workflow is started against `main`), and only after the required GitHub Actions secrets are configured. It uses SSH with strict host-key verification; it does not disable SSH host checking.

Configure these secrets in **Repository Settings → Secrets and variables → Actions** (or the protected `production` environment):
- `VPS_HOST`: VPS IP address or SSH hostname.
- `VPS_USER`: dedicated deployment SSH user.
- `VPS_SSH_KEY`: private SSH key for that user (never commit or paste into chat).
- `VPS_SSH_KNOWN_HOSTS`: trusted known_hosts line(s), verified independently from the VPS provider.
- `VPS_APP_PATH` (optional): server checkout path; defaults to `/opt/sb-telecome`.

Before enabling deploys, provision Docker Compose on the VPS, clone this repository into the app path, check out `main`, create and secure the server-side `.env`, and confirm a manual deployment works. The workflow fetches and hard-resets that checkout to `origin/main`, then runs Compose config validation and rebuilds/restarts the stack. Use a dedicated SSH account with minimum required privileges and review production environment protection rules. A successful workflow is not a substitute for HTTPS, health checks, backup verification, or live acceptance tests.

## Backup, restore, and basic monitoring

### Encrypted daily PostgreSQL backups
1. On the VPS, set a long, unique `BACKUP_ENCRYPTION_KEY` in the protected shell environment or root-only backup environment file. Keep a copy of this key in a secure password manager/off-server vault; without it, encrypted backups cannot be restored.
2. Ensure `POSTGRES_PASSWORD`, `POSTGRES_DB` (default `sbtelecome`), and `POSTGRES_USER` (default `sbtelecome`) are available to the script. Run `chmod 700 scripts/backup-postgres.sh`.
3. Run from the repository root: `BACKUP_ENCRYPTION_KEY='...' POSTGRES_PASSWORD='...' ./scripts/backup-postgres.sh`. Do not put the encryption key in shell history; use a root-only environment file or secret manager for scheduled jobs.
4. Set a daily cron/systemd timer for this script. Backups are encrypted with OpenSSL AES-256-CBC/PBKDF2 and the script prunes local encrypted files older than 14 days by default. Configure an off-server encrypted copy separately; local VPS backups do not protect against VPS/disk loss.

### Restore drill (perform only into a fresh/test database)
Decrypt and decompress a selected backup, then import into a fresh database/container:
`openssl enc -d -aes-256-cbc -pbkdf2 -iter 250000 -pass env:BACKUP_ENCRYPTION_KEY -in backup.sql.gz.enc | gzip -dc | docker compose exec -T db psql -U sbtelecome -d sbtelecome`.
This command overwrites/merges database objects and is not a safe production rollback recipe. Test restoration against a disposable database first, verify records and app startup, and document the restore point before any production recovery.

### Basic HTTPS monitoring
Run `chmod 700 scripts/health-check.sh` and schedule it every 5 minutes with cron/systemd. Set `DOMAIN` and optionally a trusted HTTPS `ALERT_WEBHOOK_URL` in the protected job environment. It checks the public `/health` endpoint and returns nonzero on failure; webhook delivery is best-effort. Add provider-level CPU, disk, memory, certificate-expiry, container, and backup-success monitoring for production.

### Post-deploy smoke test
After DNS and HTTPS are live, run `chmod 700 scripts/smoke-production.sh` and `HEALTH_URL=https://YOUR_DOMAIN/health ./scripts/smoke-production.sh`. It verifies the health JSON and key HTTPS security headers. This is a minimal smoke check, not a full security audit or functional acceptance suite.
