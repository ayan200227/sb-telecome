#!/bin/sh
# SB TELECOME reference router agent for OpenWrt + openNDS (POSIX sh / busybox ash).
# Needs: curl, openssl (or openssl-util), jsonfilter, ndsctl. Config in /etc/sb-agent.conf:
#   SERVER=https://api.example.com   ROUTER_ID=1   SECRET_HEX=<64 hex chars shown once at enrollment>
# Run from cron/procd every minute:  /usr/bin/sb-agent.sh run
# Status: reference implementation. The signing code is tested against the server; the ndsctl calls
# must be checked on your openNDS version and hardware before production use.

CONF="${SB_AGENT_CONF:-/etc/sb-agent.conf}"
[ -r "$CONF" ] && . "$CONF"

hex_nonce() { head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n'; }

# sign METHOD PATH TIMESTAMP NONCE BODY -> hex HMAC-SHA256 over "METHOD\nPATH\nTS\nNONCE\nSHA256(body)"
sign() {
  body_hash=$(printf '%s' "$5" | openssl dgst -sha256 | awk '{print $NF}')
  printf '%s\n%s\n%s\n%s\n%s' "$1" "$2" "$3" "$4" "$body_hash" \
    | openssl dgst -sha256 -mac HMAC -macopt "hexkey:$SECRET_HEX" | awk '{print $NF}'
}

# call METHOD PATH [BODY] -> prints response body; fails on HTTP errors
call() {
  method="$1"; path="$2"; body="${3:-}"
  ts=$(date +%s); nonce=$(hex_nonce); sig=$(sign "$method" "$path" "$ts" "$nonce" "$body")
  curl -sS --fail --proto '=https' --max-time 20 -X "$method" \
    -H "X-Router-Id: $ROUTER_ID" -H "X-Timestamp: $ts" -H "X-Nonce: $nonce" -H "X-Signature: $sig" \
    -H "Content-Type: application/json" --data-binary "$body" "$SERVER$path"
}

# verify_command ID TYPE PAYLOAD EXPIRES SIGNATURE -> 0 only if the server signed it and it has not expired
verify_command() {
  expect=$(printf '%s\n%s\n%s\n%s\n%s' "$1" "$ROUTER_ID" "$2" "$3" "$4" \
    | openssl dgst -sha256 -mac HMAC -macopt "hexkey:$SECRET_HEX" | awk '{print $NF}')
  [ "$expect" = "$5" ] && [ "$4" -gt "$(date +%s)" ]
}

handle() {
  case "$2" in
    authorize_session)
      mac=$(jsonfilter -s "$3" -e '@.client_mac'); exp=$(jsonfilter -s "$3" -e '@.expires_at')
      down=$(jsonfilter -s "$3" -e '@.download_kbps'); up=$(jsonfilter -s "$3" -e '@.upload_kbps')
      quota=$(jsonfilter -s "$3" -e '@.data_limit_mb')
      minutes=$(( (exp - $(date +%s)) / 60 )); [ "$minutes" -ge 1 ] || return 1
      # openNDS: ndsctl auth <mac> <minutes> <up kbps> <down kbps> <up quota kB> <down quota kB>
      ndsctl auth "$mac" "$minutes" "${up:-0}" "${down:-0}" "$(( ${quota:-0} * 1024 ))" "$(( ${quota:-0} * 1024 ))" ;;
    deauthorize_session) ndsctl deauth "$(jsonfilter -s "$3" -e '@.client_mac')" ;;
    reboot) ( sleep 5; reboot ) & ;;
    *) return 1 ;;
  esac
}

run() {
  call POST /agent/heartbeat "{\"firmware_version\":\"$(. /etc/openwrt_release; echo "$DISTRIB_RELEASE")\"}" >/dev/null || exit 1
  resp=$(call GET /agent/commands "") || exit 1
  n=$(jsonfilter -s "$resp" -e '@[*].id' | wc -l); i=0
  while [ "$i" -lt "$n" ]; do
    id=$(jsonfilter -s "$resp" -e "@[$i].id"); type=$(jsonfilter -s "$resp" -e "@[$i].type")
    payload=$(jsonfilter -s "$resp" -e "@[$i].payload"); exp=$(jsonfilter -s "$resp" -e "@[$i].expires_at")
    sig=$(jsonfilter -s "$resp" -e "@[$i].signature")
    if verify_command "$id" "$type" "$payload" "$exp" "$sig" && handle "$id" "$type" "$payload"; then
      call POST "/agent/commands/$id/ack" '{"success":true}' >/dev/null
    else
      call POST "/agent/commands/$id/ack" '{"success":false,"detail":"verification or execution failed"}' >/dev/null
    fi
    i=$((i + 1))
  done
}

case "${1:-}" in
  run) run ;;
  sign) shift; sign "$@" ;;   # used by the test-suite to prove the shell and server signatures match
  *) echo "usage: $0 run" >&2; exit 2 ;;
esac
