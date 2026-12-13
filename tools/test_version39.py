"""Check the exact gate embedded in beta 39 without making network requests."""
import asyncio
import re
import time
import unittest
from unittest.mock import Mock

from build_beta39 import action_gate


class VersionCheck(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        src = action_gate()
        compile(src, "docpilot_action_update.py", "exec")
        scope = {
            "asyncio": asyncio, "time": time, "CHECK_LIMIT": 1.65, "RETRY": 15,
            "VERSION": re.compile(r"[0-9]+"), "marker": None, "published": None,
            "hardware_busy": lambda: False, "scan_checkpoint": lambda: True,
        }
        exec(src[src.index("class Gate:"):src.index("def guarded(")], scope)  # noqa: S102 - local gate
        self.lookup = Mock(return_value=("38", False))
        self.updater = Mock(VERSION="38", version_key=int)
        self.updater.update_status.return_value = {}
        self.updater.latest_release.return_value = {"tag_name": "39"}
        self.updater.begin.return_value = {"status": "installing"}
        self.gate = scope["Gate"](self.updater, lookup=self.lookup)
        self.gate.loaded = True
        self.gate.persist = Mock()

    async def test_primary_healthy(self):
        self.assertEqual((await self.gate.check())["status"], "current")
        self.updater.latest_release.assert_not_called()
        self.updater.begin.assert_not_called()

    async def test_official_fallback_and_single_install(self):
        self.lookup.side_effect = OSError("503")
        for _ in range(2):
            result = await self.gate.check()
            self.assertTrue(result["required"])
            self.assertEqual(result["latest"], "39")
        self.lookup.assert_called_once_with()
        self.updater.latest_release.assert_called_once_with()
        self.updater.begin.assert_called_once_with(True)

    async def test_offline_throttled_without_hiding_known_release(self):
        self.lookup.return_value = ("38", True)
        self.updater.latest_release.side_effect = OSError()
        for _ in range(2):
            self.assertEqual((await self.gate.check())["status"], "offline")
        self.lookup.assert_called_once_with()
        self.gate.retry_probe_at -= 16
        self.assertFalse((await self.gate.check())["required"])
        self.assertEqual(self.lookup.call_count, 2)
        self.updater.latest_release.assert_called_once_with()
        self.updater.begin.assert_not_called()
        self.updater.update_status.return_value = {"latest": "39"}
        self.assertTrue((await self.gate.check())["required"])
        self.updater.begin.assert_called_once_with(True)

    async def test_busy_defers_install_not_discovery(self):
        self.lookup.return_value = ("38", True)
        self.gate.active = 1
        self.assertEqual((await self.gate.check())["status"], "waiting")
        self.updater.begin.assert_not_called()
        self.gate.active = 0
        self.assertEqual((await self.gate.check())["status"], "installing")
        self.updater.begin.assert_called_once_with(True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
