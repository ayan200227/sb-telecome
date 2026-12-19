"""Vendor-neutral router adapter contracts and capability registry.

Adapters are intentionally read-only at this stage. Network transport and credential
handling must be supplied by a private agent/VPN integration, never browser input.
"""
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class RouterIdentity:
    vendor: str
    model: str
    hardware_revision: str | None
    firmware_version: str
    management_protocol: str


@dataclass(frozen=True)
class RouterHealth:
    online: bool
    uptime_seconds: int | None = None
    cpu_percent: float | None = None
    memory_percent: float | None = None
    wan_status: str = "unknown"


class RouterAdapter(Protocol):
    """Common contract implemented by each vendor-specific adapter."""

    async def get_identity(self) -> RouterIdentity: ...
    async def get_health(self) -> RouterHealth: ...
    async def get_interfaces(self) -> list[dict[str, Any]]: ...
    async def get_sessions(self) -> list[dict[str, Any]]: ...


class AdapterNotConfigured(RuntimeError):
    pass


class MikroTikRouterOSAdapter:
    """RouterOS REST/API adapter placeholder; requires a private transport client."""

    vendor = "mikrotik"
    supported_protocols = ("routeros_rest", "routeros_api")
    default_capabilities = ("identity", "health", "interfaces", "pppoe_sessions", "hotspot_sessions")

    def __init__(self, transport: Any):
        if transport is None:
            raise AdapterNotConfigured("Configure a private RouterOS transport first")
        self.transport = transport

    async def get_identity(self) -> RouterIdentity:
        return await self.transport.get_identity()

    async def get_health(self) -> RouterHealth:
        return await self.transport.get_health()

    async def get_interfaces(self) -> list[dict[str, Any]]:
        return await self.transport.get_interfaces()

    async def get_sessions(self) -> list[dict[str, Any]]:
        return await self.transport.get_sessions()


class OpenWrtAdapter:
    """OpenWrt adapter using an enrolled outbound agent or restricted ubus/SSH transport."""

    vendor = "openwrt"
    supported_protocols = ("agent", "openwrt_ubus", "openwrt_ssh")
    default_capabilities = ("identity", "health", "interfaces", "wireless_clients", "dhcp_leases")

    def __init__(self, transport: Any):
        if transport is None:
            raise AdapterNotConfigured("Configure an enrolled OpenWrt agent/private transport first")
        self.transport = transport

    async def get_identity(self) -> RouterIdentity:
        return await self.transport.get_identity()

    async def get_health(self) -> RouterHealth:
        return await self.transport.get_health()

    async def get_interfaces(self) -> list[dict[str, Any]]:
        return await self.transport.get_interfaces()

    async def get_sessions(self) -> list[dict[str, Any]]:
        return await self.transport.get_sessions()


ADAPTER_CATALOG = {
    "mikrotik": {
        "name": "MikroTik RouterOS",
        "protocols": list(MikroTikRouterOSAdapter.supported_protocols),
        "read_capabilities": list(MikroTikRouterOSAdapter.default_capabilities),
        "write_enabled": False,
        "connection_state": "adapter_contract_only",
    },
    "openwrt": {
        "name": "OpenWrt",
        "protocols": list(OpenWrtAdapter.supported_protocols),
        "read_capabilities": list(OpenWrtAdapter.default_capabilities),
        "write_enabled": False,
        "connection_state": "adapter_contract_only",
    },
}


def get_adapter_catalog() -> dict[str, dict[str, Any]]:
    """Return a copy so callers cannot mutate the process-wide registry."""
    return {vendor: {**details, "protocols": list(details["protocols"]),
                     "read_capabilities": list(details["read_capabilities"])}
            for vendor, details in ADAPTER_CATALOG.items()}
