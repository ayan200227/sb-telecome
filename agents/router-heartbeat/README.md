# Same-LAN Router Agent Setup

This guide connects one MikroTik RouterOS v7 router and one OpenWrt router to the SB TELECOME node heartbeat API without exposing router management ports to the public internet.

## Network layout

- A trusted Linux gateway/mini-PC on the same LAN runs the MikroTik polling agent.
- The OpenWrt agent runs locally on the OpenWrt router because this agent uses local `ubus`; it does not remotely call ubus over the LAN.
- Both agents make outbound HTTPS requests to the SB TELECOME API.
- Keep router management access limited to the LAN. Do not configure public port forwarding.

## Before installation

1. Ensure the SB TELECOME API is deployed and reachable from both devices over HTTPS with a publicly trusted certificate.
2. Sign in to SB TELECOME as an administrator and create one enrollment for each physical router using the Network Nodes enrollment endpoint/UI. Choose vendor `mikrotik` and `openwrt` respectively.
3. Exchange each one-time enrollment token on its intended agent host. Save the returned node ID and node bearer token in a root-readable environment file. The enrollment token is single-use and expires after 15 minutes.
4. Never paste credentials or bearer tokens into chat, tickets, source control, or shell command history.

The API's enrollment flow is tenant-scoped and administrator-only. Do not manually insert node records or reuse one node token on multiple routers.

## MikroTik: Linux gateway agent

Requirements: Python 3.10+, outbound HTTPS to the API, LAN reachability to the MikroTik HTTPS REST endpoint, RouterOS v7, and a dedicated least-privilege read-only RouterOS user.

1. Configure the router's HTTPS REST service with a certificate trusted by the Linux gateway. Do not disable TLS verification.
2. Restrict the RouterOS user to the minimum read permissions required for system resource and interface reads. Restrict its allowed source address to the gateway LAN IP.
3. On the Linux gateway, install Python 3 and copy `agent.py` to `/opt/sb-router-agent/agent.py`.
4. Create `/etc/sb-router-agent/mikrotik.env`, owned by root with mode 0600:

```ini
SB_API_BASE=https://YOUR-SB-TELECOME-API
SB_NODE_ID=YOUR_MIKROTIK_NODE_ID
SB_NODE_TOKEN=YOUR_MIKROTIK_NODE_TOKEN
SB_ROUTER_VENDOR=mikrotik
SB_POLL_INTERVAL=60
MIKROTIK_REST_URL=https://YOUR_ROUTER_LAN_IP/rest
MIKROTIK_USERNAME=YOUR_READ_ONLY_USERNAME
MIKROTIK_PASSWORD=YOUR_ROUTER_PASSWORD
MIKROTIK_WAN_INTERFACE=ether1
```

5. Test manually as a dedicated service user with the environment loaded. Confirm a heartbeat is accepted before enabling automatic startup.
6. Install a systemd unit using `EnvironmentFile=/etc/sb-router-agent/mikrotik.env`, `ExecStart=/usr/bin/python3 /opt/sb-router-agent/agent.py`, `Restart=always`, `User=sb-router-agent`, and `NoNewPrivileges=true`. Keep the env file readable only by root and the service group.

## OpenWrt: run locally on the router

Requirements: a verified OpenWrt build with Python 3, `ubus`, sufficient flash/RAM, outbound HTTPS and a trusted CA bundle. If Python does not fit, do not force-install it; use a suitably sized trusted local Linux gateway and implement a restricted remote OpenWrt transport in a later agent release.

1. Create a separate OpenWrt node enrollment and exchange its one-time token locally.
2. Install Python 3 and CA certificates using the package manager for the exact OpenWrt release.
3. Copy `agent.py` to `/usr/lib/sb-router-agent/agent.py`.
4. Create a root-only environment file with `SB_API_BASE`, `SB_NODE_ID`, `SB_NODE_TOKEN`, `SB_ROUTER_VENDOR=openwrt` and `SB_POLL_INTERVAL=60`. Do not include MikroTik credentials.
5. Run the agent locally and confirm that fixed `ubus call system info '{}'` and `ubus call network.interface dump '{}'` calls work for the service account.
6. Add a procd init service with automatic restart only after the manual heartbeat succeeds. Do not grant broad shell access to a web-facing process.

## Verification

- The node appears in Network Nodes inventory with the expected tenant and vendor.
- Last-seen advances after each authenticated heartbeat.
- OpenWrt reports uptime, memory percentage and WAN status when available.
- MikroTik reports uptime, CPU/memory percentage and the configured WAN interface state.
- A reused enrollment token is rejected; revoking the node credential stops accepted heartbeats.
- If a heartbeat fails, inspect service logs for the error type. The agent deliberately does not print secrets.

## Current limitations

This agent sends basic health telemetry only. It does not yet discover all interfaces, PPPoE/Hotspot sessions, downstream APs, traffic graphs or topology; it cannot configure routers or upgrade firmware. The portal must not show a router as online until its authenticated heartbeat is received. A live connection cannot be verified from the GitHub repository alone.
