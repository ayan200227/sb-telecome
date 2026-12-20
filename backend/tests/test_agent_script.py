"""The reference shell agent must produce exactly the signature the server expects."""

import shutil
import subprocess
from pathlib import Path

import pytest

from app.router_commands import request_signature

SCRIPT = Path(__file__).resolve().parents[2] / "router-agent" / "sb-agent.sh"


@pytest.mark.skipif(not (shutil.which("openssl") and shutil.which("sh")), reason="openssl/sh not available")
@pytest.mark.parametrize("body", ["", '{"firmware_version":"23.05.5"}'])
def test_shell_agent_signature_matches_server(body):
    secret = "11" * 32
    out = subprocess.run(
        ["sh", str(SCRIPT), "sign", "POST", "/agent/heartbeat", "1700000000", "abcdef0123456789", body],
        env={"SECRET_HEX": secret, "PATH": "/usr/bin:/bin", "SB_AGENT_CONF": "/dev/null"},
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    assert out == request_signature(bytes.fromhex(secret), "POST", "/agent/heartbeat", 1700000000, "abcdef0123456789", body.encode())
