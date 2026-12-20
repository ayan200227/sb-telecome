#!/usr/bin/env bash
# Encrypted PostgreSQL backup. Output is GPG-encrypted; plaintext dumps never touch disk.
#
# Required:  DATABASE_URL (postgresql:// or postgresql+psycopg://)
# Encryption, one of:
#   BACKUP_GPG_RECIPIENT   public-key recipient (preferred: the private key is kept off the server)
#   BACKUP_PASSPHRASE_FILE symmetric passphrase file (readable only by the backup user)
# Optional:  BACKUP_DIR (default /var/backups/sb-telecome), BACKUP_RETENTION_DAYS (default 30)
set -euo pipefail

: "${DATABASE_URL:?Set DATABASE_URL}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/sb-telecome}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-30}"

pg_url="${DATABASE_URL/postgresql+psycopg:\/\//postgresql://}"
case "$pg_url" in
  postgresql://*) ;;
  *) echo "backup.sh supports PostgreSQL only; for SQLite use the sqlite3 .backup command." >&2; exit 1 ;;
esac

umask 077
mkdir -p "$BACKUP_DIR"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
out="$BACKUP_DIR/sb-telecome-$stamp.dump.gpg"
partial="$out.partial"
trap 'rm -f "$partial"' EXIT

if [ -n "${BACKUP_GPG_RECIPIENT:-}" ]; then
  gpg_cmd=(gpg --batch --yes --trust-model always --cipher-algo AES256 --encrypt --recipient "$BACKUP_GPG_RECIPIENT" --output "$partial")
elif [ -n "${BACKUP_PASSPHRASE_FILE:-}" ]; then
  gpg_cmd=(gpg --batch --yes --pinentry-mode loopback --cipher-algo AES256 --symmetric --passphrase-file "$BACKUP_PASSPHRASE_FILE" --output "$partial")
else
  echo "Set BACKUP_GPG_RECIPIENT or BACKUP_PASSPHRASE_FILE; refusing to write an unencrypted backup." >&2
  exit 1
fi

# pipefail makes a failed pg_dump fail the whole job, so a truncated backup is never kept.
pg_dump --format=custom --no-owner --no-acl "$pg_url" | "${gpg_cmd[@]}"
mv "$partial" "$out"
trap - EXIT
echo "wrote $out"

find "$BACKUP_DIR" -name 'sb-telecome-*.dump.gpg' -mtime "+$RETENTION_DAYS" -print -delete
