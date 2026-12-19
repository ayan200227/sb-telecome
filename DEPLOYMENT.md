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
5. Configure encrypted off-server PostgreSQL backups and test restoration before accepting real customer data.

## Important limitations
- This compose stack is a deployment foundation, not proof of a live deployment. It requires a real VPS, DNS, and secret values.
- The current API initializes tables with SQLAlchemy `create_all`; it does not yet include Alembic migrations. Before upgrading an existing production database, introduce and test migrations.
- Payment collection, bKash/Nagad merchant callbacks, MikroTik/RouterOS provisioning and voucher redemption are not implemented. The current voucher endpoint only issues codes; it does not activate router access.
- Configure a monitored backup schedule, alerting, firewall/SSH hardening, and a restore drill with the VPS provider.
- Never expose PostgreSQL or Redis ports publicly. Keep `.env` out of source control.
