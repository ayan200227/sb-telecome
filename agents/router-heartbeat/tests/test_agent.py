"""Unit tests for pure router heartbeat agent helpers."""
import importlib.util
import os
from pathlib import Path
import unittest

os.environ.setdefault("SB_API_BASE", "https://api.example.invalid")
os.environ.setdefault("SB_NODE_ID", "1")
os.environ.setdefault("SB_NODE_TOKEN", "test-token")
os.environ.setdefault("SB_ROUTER_VENDOR", "mikrotik")

AGENT_PATH = Path(__file__).parents[1] / "agent.py"
SPEC = importlib.util.spec_from_file_location("sb_router_agent", AGENT_PATH)
agent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(agent)


class RouterOSUptimeTests(unittest.TestCase):
    def test_compound_duration(self):
        self.assertEqual(agent.parse_routeros_uptime("1w2d3h4m5s"),
                         7 * 86400 + 2 * 86400 + 3 * 3600 + 4 * 60 + 5)

    def test_single_unit(self):
        self.assertEqual(agent.parse_routeros_uptime("30s"), 30)
        self.assertEqual(agent.parse_routeros_uptime("2d"), 172800)

    def test_rejects_unknown_or_partial_duration(self):
        for value in ("", "3x", "1hgarbage", "-2h"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    agent.parse_routeros_uptime(value)


if __name__ == "__main__":
    unittest.main()
