# Unified Router and Network Node Management

## Goal

SB TELECOME must manage a mixed network from one portal:
- MikroTik RouterOS routers.
- OpenWrt routers and access points.
- OpenWrt-based custom firmware devices built by SB TELECOME.
- Downstream nodes such as APs, switches, wireless bridges and customer-premises devices where a supported management protocol exists.

All nodes belong to a tenant and appear in one topology/inventory view. A node is not considered connected merely because it has been entered in the inventory: it must complete authenticated enrollment and a live health check.

## Important compatibility boundary

"All OpenWrt devices" means all devices that are actually supported by the selected OpenWrt release and have a verified hardware profile—not every router ever manufactured. OpenWrt's Table of Hardware lists device-specific model, hardware version, target, release and installation information. SB TELECOME must verify exact model + hardware revision + target + flash/RAM layout before offering firmware or enabling write operations.

MikroTik devices are managed through RouterOS-specific adapters. RouterOS v7 provides a REST interface over HTTPS when the secure web service is configured; the native RouterOS API is another supported option. Do not enable plain HTTP or expose router management ports directly to the public internet.

## Architecture

Use a vendor-neutral control plane with independent adapters:

- `RouterAdapter`: common interface for connect, authenticate, get_identity, health, interfaces, clients/sessions, traffic counters, apply_config, backup_config and disconnect.
- `MikroTikRouterOSAdapter`: RouterOS REST/API; begin with read-only inventory, resource, interface, PPP active session, hotspot active session and wireless/client data where supported by device/version. Add controlled write actions only after read-only acceptance tests.
- `OpenWrtAdapter`: outbound management agent preferred; use SSH or rpcd/ubus JSON-RPC over a private tunnel where installed and explicitly ACL-restricted. Never expose ubus/rpcd or LuCI RPC to the public internet.
- `SNMPAdapter`: optional read-only monitoring for switches/APs that expose SNMP; SNMPv3 preferred. It does not imply configuration capability.
- `NodeHeartbeat`: signed, time-limited heartbeat with node ID, agent version, uptime, health and last-seen timestamp. Agent credentials are unique per node and revocable.
- `TopologyService`: parent/child relationships, uplinks, links, site/branch and last-seen status. Discovering a node must not silently authorize it.

## Node lifecycle

1. Admin creates a one-time enrollment token scoped to tenant, site and intended role.
2. Router/agent enrolls outbound to the central HTTPS endpoint; the token is consumed once.
3. Server issues a unique node identity and revocable credential. Store credentials encrypted at rest.
4. Node sends signed heartbeats and read-only telemetry. Server marks Online / Degraded / Offline based on heartbeat freshness.
5. Operator sees node identity, vendor, model, hardware revision, firmware/RouterOS version, management protocol, uptime, WAN/LAN state, interfaces, clients/sessions, traffic and alerts.
6. Configuration changes are role-checked, validated, previewed, audited and applied with a timeout and rollback plan.
7. Revoke or rotate node credentials when a device is replaced, lost or compromised.

## Portal functions

- Network map and topology tree for all sites and nodes.
- Filters for MikroTik, OpenWrt, custom OpenWrt firmware, AP, switch, bridge and unknown devices.
- Live node state, last-seen, CPU/RAM/storage, uptime, WAN reachability, interface link state and traffic graphs.
- PPPoE/Hotspot active sessions and client counts where the router protocol/version exposes them.
- Safe read-only diagnostics: ping, traceroute, interface counters and log summaries.
- Configuration backup, version history and audited restore.
- Controlled provisioning: VLAN, bridge, SSID, DHCP, firewall, PPPoE/Hotspot and bandwidth policies only when adapter capability and device model are verified.
- Firmware catalog/build/deploy with exact target checksums and staged rollout.
- Bulk operations by site/group with canary rollout, concurrency limits and rollback.

## Security requirements

- Prefer outbound node-to-server mTLS connections or a private VPN overlay. No public router management ports.
- MikroTik: HTTPS with certificate validation or secure native API transport; dedicated least-privilege RouterOS user and source-address restrictions. Never use the router's full administrator account for routine polling.
- OpenWrt: SSH keys or restricted rpcd ACL; disable password/root remote access where practical. Expose only required ubus methods. Do not make LuCI/JSON-RPC public.
- Encrypt node secrets at rest; redact secrets from logs; rotate/revoke credentials.
- Tenant ID must be enforced server-side for every router, node, telemetry, topology and action query.
- Read-only monitoring is the default. Write actions require MFA for privileged users, permission checks, confirmation, audit event, timeout and rollback.
- Never run arbitrary shell commands received from a browser or user input.
- Rate-limit telemetry and commands; use signed agent updates and verify package/image signatures.

## Compatibility and acceptance matrix

Maintain a tested matrix with vendor, exact model, hardware revision, RouterOS/OpenWrt version, adapter capability, supported read operations, supported write operations and test status.

- MikroTik: RouterOS v6/v7 capabilities differ; REST is available on RouterOS v7.1beta4 and later, with secure HTTPS configuration required. Test each RouterOS release family and hardware class.
- OpenWrt: validate against the official Table of Hardware and selected release. Check device-specific target/profile, flash/RAM, wireless driver and upgrade path.
- Unsupported/unknown devices may be monitored only through a safe generic protocol if available; never push firmware or config based on a guessed model.
- The user's previously mentioned Imou HX21 must be identified by exact hardware revision and software/firmware before classifying it as OpenWrt-compatible. Do not assume it can run OpenWrt.

## Delivery sequence

1. Router/node database schema, tenant-scoped inventory and enrollment lifecycle.
2. Read-only MikroTik adapter and mock-based tests.
3. OpenWrt outbound agent + restricted RPC adapter and mock-based tests.
4. Unified heartbeat, topology, telemetry and network map.
5. Read-only integration tests on one lab MikroTik and one verified OpenWrt device.
6. Backups and safe configuration preview/rollback.
7. Controlled writes and subscriber/session provisioning.
8. Multi-device staged firmware build and rollout only for verified supported models.

## Current implementation status

The current repository is still an early FastAPI foundation. It has a router hardware catalog model, but no live MikroTik adapter, no OpenWrt agent, no node enrollment/heartbeat, no topology service and no real router connectivity. This document defines the implementation target; it does not claim these features are already deployed.


## Implemented in the current branch (initial node-control slice)

The branch now includes:
- `NetworkNode` inventory model linked to an approved tenant.
- Admin-only one-time enrollment creation; enrollment tokens are stored hashed and expire after 15 minutes.
- Public enrollment exchange that consumes the one-time token and returns a node bearer credential once; only its hash is stored.
- Authenticated heartbeat endpoint with bounded telemetry fields and online/degraded status.
- Admin inventory listing and credential revocation.
- Alembic revision `0003_network_nodes` and Caddy proxy route for `/network*`.
- API tests for enrollment, token reuse rejection, heartbeat authentication, inventory listing and revocation.

This is the initial secure inventory/heartbeat slice, not a full router adapter. It does not yet establish RouterOS REST/API or OpenWrt ubus/SSH sessions, collect actual router interfaces/PPPoE/Hotspot sessions, provide an automatic offline detector, or execute configuration changes. The heartbeat must be sent by a separately deployed node agent; a starter heartbeat agent is now shipped in the repository, but it must still be deployed and enrolled before any device can connect.


## Adapter implementation status (2026-12-20)

A vendor-neutral Python adapter contract and capability catalog have been added:
- `backend/app/router_adapters.py` defines a common read-only contract for identity, health, interfaces and sessions.
- `MikroTikRouterOSAdapter` and `OpenWrtAdapter` delegate to an injected private transport; neither accepts credentials or hostnames from browser requests.
- Admin endpoint `GET /network/nodes/adapters/catalog` describes supported protocol families and explicitly reports `write_enabled: false` and `adapter_contract_only`.
- No live RouterOS REST/API client, OpenWrt ubus/SSH client, background polling worker or node agent is included yet. The adapter catalog is not proof of a live device connection.
- Next engineering gate: implement an outbound mTLS agent/private VPN transport, then add vendor-specific read-only clients with mocked tests and lab-device acceptance tests. Keep configuration writes disabled until the read path, audit trail and rollback are validated.


## Outbound heartbeat agent (initial implementation)

A starter agent is now in `agents/router-heartbeat/agent.py`:
- OpenWrt mode reads local system uptime/memory and WAN state through fixed `ubus` calls.
- MikroTik mode reads RouterOS v7 REST system resource and interface state, using a dedicated read-only account.
- Both send a bearer-authenticated heartbeat to `/network/nodes/{id}/heartbeat`.
- Central API URL and MikroTik REST URL must use HTTPS. TLS certificate verification is enabled by default.
- Credentials are read only from environment variables and must never be committed to source control.
- Agent runs as a polling process; minimum interval is 30 seconds.

### Agent environment

Common: `SB_API_BASE=https://your-api-host`, `SB_NODE_ID`, `SB_NODE_TOKEN`, `SB_ROUTER_VENDOR=openwrt|mikrotik`, optional `SB_POLL_INTERVAL=60`.

MikroTik additionally: `MIKROTIK_REST_URL=https://router-address/rest`, `MIKROTIK_USERNAME`, `MIKROTIK_PASSWORD`, optional `MIKROTIK_WAN_INTERFACE=ether1`. Use RouterOS v7, HTTPS with a trusted certificate, a dedicated read-only policy user and a private VPN/restricted management network. Do not port-forward REST to the public internet.

OpenWrt additionally requires Python 3 and `ubus` available locally. Run the agent on the router only if its hardware has sufficient resources; otherwise run it on a trusted local gateway with a restricted local management path.

### Honest limitations

The agent reports basic heartbeat telemetry only. It does not configure routers, provision PPPoE/Hotspot, discover all downstream nodes, or guarantee compatibility with every OpenWrt target. A live test still requires an enrolled node, reachable HTTPS API, and actual lab router/gateway. Do not mark a device online until its authenticated heartbeat is received.


## Same-LAN deployment guide

For a mixed MikroTik + OpenWrt LAN, see [agents/router-heartbeat/README.md](../agents/router-heartbeat/README.md). Run the MikroTik agent on a trusted Linux gateway with LAN access to RouterOS HTTPS REST. Run the current OpenWrt agent locally on OpenWrt because it invokes local ubus; remote ubus access from a generic Linux gateway is not implemented. Both agents send outbound HTTPS heartbeats. Do not expose management ports publicly.

The agent uptime parser was corrected and the agent version is now 0.1.1. These repository changes do not prove a live connection: each device still needs its own administrator-created enrollment, node credential, local agent installation and successful heartbeat.
