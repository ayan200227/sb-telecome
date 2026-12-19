#!/usr/bin/env bash
# Post-deploy smoke test. Run with HEALTH_URL=https://host/health.
set -Eeuo pipefail

HEALTH_URL="${HEALTH_URL:?Set HEALTH_URL, e.g. https://your-domain/health}"
API_ROOT="${API_ROOT:-${HEALTH_URL%/health}}"
tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT

status="$(curl --silent --show-error --max-time 20 --output "$tmp" --write-out '%{http_code}' "$HEALTH_URL")"
if [[ "$status" != "200" ]]; then
  echo "Health check returned HTTP $status" >&2
  cat "$tmp" >&2
  exit 1
fi
grep -q '"status"[[:space:]]*:[[:space:]]*"ok"' "$tmp" || {
  echo "Health response body did not report status=ok" >&2
  cat "$tmp" >&2
  exit 1
}

headers="$(curl --silent --show-error --max-time 20 --head "$API_ROOT/health")"
grep -qi '^strict-transport-security:' <<< "$headers" || {
  echo "Missing HSTS response header" >&2
  exit 1
}
grep -qi '^x-content-type-options:[[:space:]]*nosniff' <<< "$headers" || {
  echo "Missing X-Content-Type-Options: nosniff" >&2
  exit 1
}
echo "Production health endpoint and required security headers passed."
