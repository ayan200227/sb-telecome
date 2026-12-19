#!/usr/bin/env python3
"""SB TELECOME outbound router heartbeat agent.

Supports OpenWrt local ubus and MikroTik RouterOS v7 REST read-only polling.
Secrets are environment variables only. HTTPS certificate verification stays enabled.
"""
import base64
import json
import os
import re
import ssl
import subprocess
import time
import urllib.error
import urllib.request
from typing import Any

API_BASE = os.environ["SB_API_BASE"].rstrip("/")
if not API_BASE.startswith("https://"):
    raise SystemExit("SB_API_BASE must use HTTPS")
NODE_ID = int(os.environ["SB_NODE_ID"])
NODE_TOKEN = os.environ["SB_NODE_TOKEN"]
VENDOR = os.environ["SB_ROUTER_VENDOR"].lower()
INTERVAL = max(30, int(os.getenv("SB_POLL_INTERVAL", "60")))
SSL_CONTEXT = ssl.create_default_context()


def request_json(url: str, *, headers: dict[str, str] | None = None,
                 body: dict[str, Any] | None = None, timeout: int = 12) -> Any:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers=headers or {},
                                 method="GET" if body is None else "POST")
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CONTEXT) as response:
        raw = response.read()
        return json.loads(raw) if raw else None


def ubus_call(object_name: str, method: str) -> dict[str, Any]:
    result = subprocess.run(
        ["ubus", "call", object_name, method, "{}"],
        check=True, capture_output=True, text=True, timeout=8,
    )
    return json.loads(result.stdout)


def openwrt_metrics() -> dict[str, Any]:
    info = ubus_call("system", "info")
    uptime = int(info.get("uptime", 0))
    memory = info.get("memory", {})
    total = int(memory.get("total", 0))
    free = int(memory.get("free", 0)) + int(memory.get("buffered", 0))
    memory_percent = None if total <= 0 else round((total - free) * 100 / total, 1)
    interfaces = ubus_call("network.interface", "dump").get("interface", [])
    wan = next((i for i in interfaces if i.get("interface") == "wan"), None)
    wan_status = "unknown" if wan is None else ("online" if wan.get("up") else "offline")
    return {"uptime_seconds": uptime, "memory_percent": memory_percent,
            "wan_status": wan_status, "agent_version": "0.1.1"}


def parse_routeros_uptime(value: str) -> int:
    """Convert RouterOS duration strings (e.g. 1w2d3h4m5s) to seconds."""
    units = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}
    parts = re.findall(r"(\\d+)([wdhms])", value)
    if not parts or "".join(n + u for n, u in parts) != value:
        raise ValueError("Unsupported RouterOS uptime format")
    return sum(int(number) * units[unit] for number, unit in parts)


def mikrotik_metrics() -> dict[str, Any]:
    base = os.environ["MIKROTIK_REST_URL"].rstrip("/")
    if not base.startswith("https://"):
        raise RuntimeError("MikroTik REST URL must use HTTPS")
    username = os.environ["MIKROTIK_USERNAME"]
    password = os.environ["MIKROTIK_PASSWORD"]
    raw = base64.b64encode(f"{username}:{password}".encode()).decode()
    headers = {"Authorization": f"Basic {raw}", "Accept": "application/json"}
    resource = request_json(f"{base}/system/resource", headers=headers)
    interfaces = request_json(f"{base}/interface", headers=headers)
    uptime_text = str(resource.get("uptime", "0s"))
    units = {"w": 604800, "d": 86400, "h": 3600, "m": 60, "s": 1}
    uptime = sum(int(n) * units[u] for n, u in re.findall(r"(\d+)([wdhms])", uptime_text))
    wan_name = os.getenv("MIKROTIK_WAN_INTERFACE", "ether1")
    wan = next((i for i in interfaces if i.get("name") == wan_name), None)
    return {
        "uptime_seconds": uptime,
        "cpu_percent": float(resource["cpu-load"]) if "cpu-load" in resource else None,
        "memory_percent": round((1 - int(resource.get("free-memory", 0)) /
                                 max(1, int(resource.get("total-memory", 1)))) * 100, 1),
        "wan_status": "unknown" if wan is None else ("online" if wan.get("running") else "offline"),
        "agent_version": "0.1.1",
    }


def send_heartbeat(metrics: dict[str, Any]) -> None:
    url = f"{API_BASE}/network/nodes/{NODE_ID}/heartbeat"
    headers = {"Authorization": f"Bearer {NODE_TOKEN}", "Content-Type": "application/json"}
    request_json(url, headers=headers, body=metrics)


def main() -> None:
    if VENDOR not in {"openwrt", "mikrotik"}:
        raise SystemExit("SB_ROUTER_VENDOR must be openwrt or mikrotik")
    while True:
        try:
            metrics = openwrt_metrics() if VENDOR == "openwrt" else mikrotik_metrics()
            send_heartbeat(metrics)
            print(json.dumps({"node_id": NODE_ID, "result": "heartbeat_sent",
                              "wan_status": metrics["wan_status"]}), flush=True)
        except (OSError, ValueError, KeyError, urllib.error.URLError,
                subprocess.SubprocessError, json.JSONDecodeError) as exc:
            print(json.dumps({"node_id": NODE_ID, "result": "error",
                              "error_type": type(exc).__name__}), flush=True)
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
