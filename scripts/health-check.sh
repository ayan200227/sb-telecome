#!/usr/bin/env bash
# Lightweight external-style health check when scheduled on the VPS.
set -Eeuo pipefail

DOMAIN="${DOMAIN:?Set DOMAIN to your public hostname}"
HEALTH_URL="${HEALTH_URL:-https://$DOMAIN/health}"
ALERT_WEBHOOK_URL="${ALERT_WEBHOOK_URL:-}"

if curl --fail --silent --show-error --max-time 15 "$HEALTH_URL" >/dev/null; then
  exit 0
fi

echo "SB TELECOME health endpoint failed: $HEALTH_URL" >&2
if [[ -n "$ALERT_WEBHOOK_URL" ]]; then
  # Generic webhook payload; configure only a trusted HTTPS endpoint.
  payload="$(printf '{"text":"ALERT: SB TELECOME health check failed at %s"}' "$(date -u +%Y-%m-%dT%H:%M:%SZ)")"
  curl --fail --silent --show-error --max-time 10 \
    -H 'Content-Type: application/json' --data "$payload" "$ALERT_WEBHOOK_URL" >/dev/null || \
    echo "Alert webhook delivery also failed." >&2
fi
exit 1
