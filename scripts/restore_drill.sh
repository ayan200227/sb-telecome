#!/usr/bin/env bash
# Restore an encrypted backup into a scratch database and run basic checks. Run this on a schedule.
# The scratch database is dropped afterwards, whatever the outcome.
#
# Usage: scripts/restore_drill.sh [backup-file]    (default: newest file in BACKUP_DIR)
# Required:  RESTORE_ADMIN_URL  (a PostgreSQL URL allowed to CREATE and DROP DATABASE)
#            RESTORE_SOURCE_DB  (the database name the backup was taken from, for the table checks)
# Decryption, one of: BACKUP_PASSPHRASE_FILE (symmetric), or a private key already in the GPG keyring.
set -euo pipefail

: "${RESTORE_ADMIN_URL:?Set RESTORE_ADMIN_URL}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/sb-telecome}"
file="${1:-$(ls -t "$BACKUP_DIR"/sb-telecome-*.dump.gpg 2>/dev/null | head -1)}"
[ -n "$file" ] && [ -f "$file" ] || { echo "No backup file found." >&2; exit 1; }

admin_url="${RESTORE_ADMIN_URL/postgresql+psycopg:\/\//postgresql://}"
scratch="sb_restore_drill_$(date -u +%s)"
scratch_url="$(python3 -c 'import sys,urllib.parse as u; p=u.urlsplit(sys.argv[1]); print(p._replace(path="/"+sys.argv[2]).geturl())' "$admin_url" "$scratch")"

cleanup() { psql "$admin_url" -v ON_ERROR_STOP=1 -qc "DROP DATABASE IF EXISTS $scratch" >/dev/null 2>&1 || true; }
trap cleanup EXIT

psql "$admin_url" -v ON_ERROR_STOP=1 -qc "CREATE DATABASE $scratch"

decrypt=(gpg --batch --quiet --decrypt "$file")
if [ -n "${BACKUP_PASSPHRASE_FILE:-}" ]; then
  decrypt=(gpg --batch --quiet --pinentry-mode loopback --passphrase-file "$BACKUP_PASSPHRASE_FILE" --decrypt "$file")
fi
"${decrypt[@]}" | pg_restore --no-owner --no-acl --exit-on-error --dbname "$scratch_url"

# Checks: the restored data must contain the core tables and at least one administrator.
tables="$(psql "$scratch_url" -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_name IN ('users','refresh_sessions','audit_logs')")"
[ "$tables" = "3" ] || { echo "FAIL: core tables missing after restore" >&2; exit 1; }
admins="$(psql "$scratch_url" -tAc "SELECT count(*) FROM users WHERE is_admin")"
[ "$admins" -ge 1 ] || { echo "FAIL: no administrator account in the restored data" >&2; exit 1; }
echo "PASS: $(basename "$file") restored; core tables present; $admins administrator account(s)"
