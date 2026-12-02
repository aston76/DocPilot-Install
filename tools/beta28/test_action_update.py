import asyncio
import json
import sys
import tempfile
import threading
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.append(str(HERE.parent / "beta20"))
import docpilot_action_update as action_update
from docpilot_update import version_key

CURRENT = "v0.1.0-beta.28"
NEXT = "v0.1.0-beta.29"


class Updater:
    VERSION = CURRENT
    version_key = staticmethod(version_key)

    def __init__(self):
        self.state = {"status":"idle"}
        self.calls = []

    def update_status(self):
        return dict(self.state)

    def begin(self, install):
        self.calls.append(install)
        if install:
            self.state["status"] = "installing"
        return self.update_status()


class ActionUpdate(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.updater = Updater()
        self.remote = Mock(return_value=(CURRENT, False))
        self.gate = action_update.Gate(self.updater, path=lambda:self.root/"required.json", lookup=self.remote,
                                       busy=lambda:False)

    async def test_fresh_check_per_action_installs_once_and_persists(self):
        self.assertEqual((await self.gate.check())["status"], "current")
        self.assertEqual((await self.gate.check())["status"], "current")
        self.remote.return_value = NEXT, False
        result = await self.gate.check()
        self.assertEqual(result, dict(required=True,current=CURRENT,latest=NEXT,status="installing"))
        self.assertTrue((await self.gate.check())["required"])
        self.assertEqual(self.remote.call_count, 4)
        self.assertEqual(self.updater.calls, [True])
        self.remote.side_effect = OSError("offline")
        restart = action_update.Gate(Updater(), path=self.gate.path, lookup=self.remote, busy=lambda:False)
        self.assertTrue((await restart.check())["required"])
        self.assertEqual(restart.latest, NEXT)
        upgraded = Updater()
        upgraded.VERSION = NEXT
        fresh = action_update.Gate(upgraded, path=self.gate.path, lookup=self.remote, busy=lambda:False)
        self.assertEqual((await fresh.check())["status"], "offline")
        self.assertFalse(self.gate.path().exists())

    async def test_lookup_latency_budget_and_only_in_flight_coalescing(self):
        started, release = threading.Event(), threading.Event()
        def delayed_lookup():
            started.set()
            release.wait(2)
            return NEXT, False
        self.remote.side_effect = delayed_lookup
        with patch.object(action_update, "CHECK_LIMIT", 0.07):
            first = asyncio.create_task(self.gate.check())
            await asyncio.to_thread(started.wait, 1)
            second = asyncio.create_task(self.gate.check())
            self.gate.active = 1
            results = await asyncio.gather(first, second)
            self.assertEqual([r["status"] for r in results], ["offline", "offline"])
            self.assertEqual(self.remote.call_count, 1)
            release.set()
            await self.gate.probe
            self.gate.update_if_safe()
            self.assertTrue(self.gate.required())
            self.assertEqual(self.gate.install_status, "waiting")
            self.assertFalse(self.updater.calls)
            self.gate.active = 0
            self.gate.update_if_safe()
            self.assertEqual(self.updater.calls, [True])

    async def test_offline_without_known_update_and_delayed_official_check(self):
        self.remote.side_effect = OSError("network")
        self.assertFalse((await self.gate.check())["required"])
        self.assertFalse(self.updater.calls)
        self.gate.route_existing_begin(True)
        self.assertEqual(self.updater.calls, [False])
        self.updater.state.update(status="available", latest=NEXT)
        self.gate.busy = lambda:True
        self.gate.update_if_safe()
        self.assertEqual(self.gate.view()["status"], "waiting")
        self.gate.busy = lambda:False
        self.gate.update_if_safe()
        self.assertEqual(self.updater.calls, [False, True])
        self.updater.state["status"] = "error"
        self.gate.update_if_safe()
        self.assertEqual(self.gate.view()["status"], "retry")
        self.assertEqual(self.updater.calls, [False, True])
        self.gate.last_attempt -= action_update.RETRY
        self.gate.update_if_safe()
        self.assertEqual(self.updater.calls, [False, True, True])

    async def test_higher_known_version_never_downgraded_by_stale_channel(self):
        self.gate.active = 1
        self.remote.return_value = "v0.1.0-beta.31", False
        await self.gate.check()
        self.remote.return_value = CURRENT, True
        self.assertEqual((await self.gate.check())["latest"], "v0.1.0-beta.31")
        self.gate.active = 0
        self.gate.update_if_safe()
        self.assertEqual(self.updater.calls, [True])

    def test_scan_checkpoint_and_safe_preview_restore(self):
        sid = "a" * 32
        scan_dir = self.root/"scanner"
        (scan_dir/sid).mkdir(parents=True)
        doc = scan_dir/sid/"facture.pdf"
        doc.write_bytes(b"fixture")
        scanner = SimpleNamespace(_lock=threading.Lock(), _state={"session":sid,"pages":2,"running":True},
                                  data_dir=lambda:scan_dir)
        with patch.dict(sys.modules, docpilot_scanner=scanner, docpilot_diagnostics=SimpleNamespace()):
            self.assertTrue(action_update.hardware_busy())
            self.assertFalse(action_update.scan_checkpoint())
            scanner._state["running"] = False
            self.assertTrue(action_update.scan_checkpoint())
            scanner._state = {"pages":0,"session":None,"running":False}
            self.assertTrue(action_update.scan_checkpoint(restore=True))
            self.assertEqual(scanner._state["session"], sid)
            self.assertEqual(scanner._state["pages"], 2)
            self.assertEqual(doc.read_bytes(), b"fixture")
            self.assertFalse((scan_dir/"update-preview.json").exists())
            (scan_dir/"update-preview.json").write_text(json.dumps({"session":"../private","pages":2}))
            scanner._state = {}
            self.assertFalse(action_update.scan_checkpoint(restore=True))
            self.assertEqual(scanner._state, {})

    def test_http_routes_preserve_existing_operation_and_legacy_discovery(self):
        begun = threading.Event()
        finished = threading.Event()
        @asynccontextmanager
        async def startup(app):
            self.updater.begin(True)
            yield
        app = FastAPI(lifespan=startup)
        @app.post("/api/v1/scanner")
        async def scanner():
            begun.set()
            await asyncio.to_thread(finished.wait, 3)
            return {"done":True}
        @app.get("/api/v1/health")
        async def health():
            return {"health":True}
        @app.post("/api/v1/system/quit")
        async def quit_app():
            return {"quit":True}
        @app.post("/api/v1/support/events")
        async def support():
            return {"ok":True}
        @app.post("/api/v1/settings")
        async def settings():
            return {"saved":True}
        with patch.dict(sys.modules, docpilot_update=self.updater):
            action_update.install(app)
            action_update.install(app)
            gate = app.state.docpilot_action_update
            gate.path = self.gate.path
            gate.lookup = self.remote
            gate.busy = lambda:False
            with TestClient(app) as client:
                self.assertEqual(client.get("/api/v1/health").status_code, 200)
                self.assertEqual(client.post(action_update.ACTION_PATH, json={}, headers={"origin":"https://foreign.test"}).status_code,403)
                self.assertEqual(client.post("/api/v1/settings", headers={"sec-fetch-site":"cross-site"}).status_code,403)
                self.assertEqual(client.post(action_update.ACTION_PATH, content="x").status_code,415)
                self.assertEqual(client.post(action_update.ACTION_PATH, json={"other":"x"}).status_code,422)
                self.assertEqual(client.post("/api/v1/settings").status_code,200)
                response = []
                thread = threading.Thread(target=lambda:response.append(client.post("/api/v1/scanner")))
                thread.start()
                try:
                    self.assertTrue(begun.wait(2))
                    self.remote.return_value = NEXT, False
                    self.assertEqual(client.post(action_update.ACTION_PATH, json={}).json()["status"], "waiting")
                    self.assertEqual(client.post("/api/v1/settings").status_code,423)
                    self.assertEqual(client.post("/api/v1/support/events").status_code,200)
                    self.assertEqual(client.post("/api/v1/system/quit").status_code,200)
                    self.assertEqual(self.updater.calls,[False])
                finally:
                    finished.set()
                    thread.join(3)
                self.assertEqual(response[0].status_code,200)
                self.assertEqual(self.updater.calls,[False,True])


if __name__ == "__main__":
    unittest.main()
