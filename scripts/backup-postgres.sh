#!/usr/bin/env bash
# Run from the repository root on the VPS. Requires Docker Compose and openssl.
set -Eeuo pipefail
umask 077

BACKUP_DIR="${BACKUP_DIR:-/var/backups/sb-telecome}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
COMPOSE_SERVICE="${COMPOSE_SERVICE:-db}"
DB_NAME="${POSTGRES_DB:-sbtelecome}"
DB_USER="${POSTGRES_USER:-sbtelecome}"

if [[ -z "${POSTGRES_PASSWORD:-}" || -z "${BACKUP_ENCRYPTION_KEY:-}" ]]; then
  echo "Set POSTGRES_PASSWORD and BACKUP_ENCRYPTION_KEY in the protected environment." >&2
  exit 1
fi
if ! [[ "$RETENTION_DAYS" =~ ^[1-9][0-9]*$ ]]; then
  echo "RETENTION_DAYS must be a positive integer." >&2
  exit 1
fi

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
target="$BACKUP_DIR/${DB_NAME}_${stamp}.sql.gz.enc"
tmp="$target.partial"
trap 'rm -f "$tmp"' EXIT

docker compose exec -T "$COMPOSE_SERVICE" sh -c \
  'export PGPASSWORD="$1"; exec pg_dump --no-owner --no-privileges --format=plain --username="$2" "$3"' \
  sh "$POSTGRES_PASSWORD" "$DB_USER" "$DB_NAME" \
  | gzip -c \
  | openssl enc -aes-256-cbc -salt -pbkdf2 -iter 250000 \
      -pass env:BACKUP_ENCRYPTION_KEY -out "$tmp"

test -s "$tmp"
mv "$tmp" "$target"
chmod 600 "$target"
find "$BACKUP_DIR" -type f -name "${DB_NAME}_*.sql.gz.enc" -mtime +"$RETENTION_DAYS" -delete
echo "Encrypted database backup created: $target"
