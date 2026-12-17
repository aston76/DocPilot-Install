"""Run directly under Python 3.12. No server, Outlook, subprocess or live config."""
import asyncio
import importlib.util
import json
import marshal
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import zlib


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
URL = "/api/v1/outlook/sources"
HOST = "127.0.0.1:8765"
STORE, SECOND, ACCOUNT, INBOX, CHILD = [prefix * 16 for prefix in ("A1", "B2", "CF", "D4", "E5")]
LABEL = 'Équipe <R&D> "Nord" – Zürich / 分類 📁'


def row(store, folder, parent, label):
    return dict(StoreId=store, FolderId=folder, ParentId=parent, Label=label, Selectable=bool(parent))


def pair(store, folder):
    return dict(StoreId=store, FolderId=folder)


def offline(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "subprocess.Popen", "os.system"}:
        raise AssertionError("Unexpected external action: " + event)


def load_candidate(root):
    """Read the local executable as a PYZ container. Never launch it."""
    sys.path.insert(0, str(ROOT / "../tools"))
    from build_beta37 import windows
    sys.path.pop(0)
    contents = []
    windows.patch_modules = lambda blob: contents.append(blob) or blob
    windows.patch_exe((HERE / "DocPilot.exe").read_bytes())
    blob, = contents
    table = dict(marshal.loads(blob[struct.unpack_from("!i", blob, 8)[0]:]))
    libs = Path.home() / "AppData/Local/Programs/DocPilot/_internal"
    sys.path.append(str(libs))

    class Finder:
        def find_spec(self, name, *args):
            if name in table and name.split(".")[0] not in sys.stdlib_module_names:
                return importlib.util.spec_from_loader(name, self, is_package=bool(table[name][0]))

        def create_module(self, spec):
            return None

        def exec_module(self, module):
            kind, offset, size = table[module.__name__]
            path = libs / Path(*module.__name__.split("."))
            if hasattr(module, "__path__"):
                module.__path__ = [str(path)]
            if size and kind != 3:
                module.__file__ = str(path.with_suffix(".py"))
                exec(marshal.loads(zlib.decompress(blob[offset:offset + size])), vars(module))

    sys.meta_path.insert(0, Finder())
    sys.frozen = True
    sys._MEIPASS = str(libs)
    os.environ.update(DOCPILOT_DATA_DIR=str(root), LOCALAPPDATA=str(root),
                      DOCPILOT_STORAGE_DRY_RUN="true", DOCPILOT_AUTO_CLASSIFY_ENABLED="false")
    with patch.object(sys, "executable", str(root / "DocPilot.exe")):
        import app.main as main
    return main


class Picker(unittest.TestCase):
    def setUp(self):
        from fastapi import FastAPI
        from fastapi.middleware.asyncexitstack import AsyncExitStackMiddleware
        from starlette.middleware.exceptions import ExceptionMiddleware
        if self._testMethodName == "test_packaged_route":
            app = main.app
            self.folder = root / "Outlook"
        else:
            app = FastAPI()
            self.folder = root / self._testMethodName
            main._install_outlook_picker(app, self.folder)
        self.clock=app.state.outlook_clock
        self.folder.mkdir()
        self.config = self.folder / "configuration.json"
        self.write(Enabled=False, StoreId="", FolderId="", SinceUtc="")
        self.records = [row(STORE, ACCOUNT, "", "Compte fictif"),
                        row(STORE, INBOX, ACCOUNT, "Boîte de réception"),
                        row(STORE, CHILD, INBOX, LABEL),
                        row(SECOND, ACCOUNT, "", "Second compte"),
                        row(SECOND, CHILD, ACCOUNT, LABEL)]
        self.shell = self.enterContext(patch.object(subprocess, "run", side_effect=self.fake_tree))
        # Route directly through FastAPI validation. Do not start the lifespan,
        # contact the real updater or run document-processing middleware.
        self.router = ExceptionMiddleware(AsyncExitStackMiddleware(app.router),
                                          handlers=app.exception_handlers)

    def test_schedule(self):
        import datetime as dt
        self.write(Enabled=False,SinceUtc="",Folders=[pair(STORE,CHILD)])
        status=self.call(dict(action="schedule"))
        self.assertFalse(status['enabled'])
        plan=dict(days=[1,2,3,4,5],times=['08:00','11:00','14:00','17:00'])
        req=dict(action="setSchedule",version=status['version'],confirm=False,plan=plan,enabled=False)
        for bad in [dict(days=[],times=['10:00']),dict(days=[True],times=['07:00']),dict(days=[2],times=['24:00']),dict(days=[1],times=['14:00']*2),dict(days=[2],times=['18:00','14:00'])]:
            self.call(dict(req,plan=bad),422)
        saved=self.call(req)
        self.assertFalse(saved['enabled'])
        self.assertEqual(saved['plan'],plan)
        self.call(req,409)
        start=dict(req,enabled=True,version=saved['version'])
        self.call(start,422)
        with patch.object(self.clock,"run_batch",return_value=True) as run:
            def tick(s):
                self.clock.tick(dt.datetime.fromisoformat(s))
            tick('2026-12-18T08:00')
            run.assert_not_called()
            active=self.call(dict(start,confirm=True))
            self.assertTrue(active['enabled'])
            tick('2026-12-18T07:59')
            tick('2026-12-18T08:00:14')
            tick('2026-12-18T08:00:35')
            self.assertEqual(run.call_count,1)
            self.assertFalse(main._OutlookClock(self.folder).window(plan,dt.datetime(2026,12,18,8),self.clock.last('local'))[0])
            tick('2026-12-18T11:00')
            tick('2026-12-18T14:00')
            tick('2026-12-18T17:00')
            tick('2026-12-18T19:00')
            tick('2026-12-19T08:00')
            tick('2026-12-20T11:00')
            tick('2026-12-21T08:01')
            self.assertEqual(run.call_count,4)
            run.return_value=False
            tick('2026-12-21T11:00')
            self.assertTrue(self.call(dict(action='schedule'))['warning'])
            self.call(dict(req,version=active['version']))
            tick('2026-12-21T14:00')
            self.assertEqual(run.call_count,5)
        self.shell.assert_not_called()
        self.assertEqual(json.loads(self.config.read_bytes())['Folders'],[pair(STORE,CHILD)])
        events=self.call(dict(action="history"))['events']
        self.assertEqual(sum(e['kind']=='finish' for e in events),4)

    def test_history(self):
        for i in range(53):
            self.clock.event(json.dumps(dict(kind="file",doc=i,file="secret/Été.pdf",issues=["amount","secret"],body="secret")))
        first=self.call(dict(action="history"))
        self.assertTrue(first["more"])
        self.assertNotIn("secret",str(first))
        self.assertEqual(first["events"][0]["info"]["file"],"Été.pdf")
        self.assertEqual(len(self.call(dict(action="history",before=first["events"][-1]["id"]))["events"]),3)
        self.call(dict(action="history",before=-1),503)

    def fake_tree(self, command, **options):
        self.assertEqual(command[-2:], ["-File", str(self.folder / "Arbre.ps1")])
        self.assertEqual(options["cwd"], str(self.folder))
        self.assertTrue(options["creationflags"] & subprocess.CREATE_NO_WINDOW)
        self.assertTrue(options["check"])
        self.assertGreater(options["timeout"], 0)
        return subprocess.CompletedProcess(command, 0, json.dumps(self.records, ensure_ascii=False).encode("utf-8-sig"))

    def write(self, **data):
        self.config.write_text(json.dumps(data), encoding="utf-8-sig")

    async def request(self, payload, *, client="127.0.0.1", host=HOST, method="POST", override=None):
        headers = {"host": host, "origin": "http://" + host, "content-type": "application/json",
                   "x-docpilot-outlook": "picker", "sec-fetch-site": "same-origin"}
        headers.update(override or {})
        scope = dict(type="http", asgi={"version": "3.0", "spec_version": "2.4"}, http_version="1.1",
                     method=method, scheme="http", path=URL, raw_path=URL.encode(), query_string=b"",
                     client=(client, 50123) if client else None, server=("127.0.0.1", 8765), root_path="",
                     headers=[(k.encode(), v.encode()) for k, v in headers.items() if v is not None])
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        events = []

        async def receive():
            return dict(type="http.request", body=body, more_body=False)

        async def send(message):
            events.append(message)

        await asyncio.wait_for(self.router(scope, receive, send), timeout=5)
        header = events[0]
        return header["status"], dict(header["headers"]), b"".join(e.get("body", b"") for e in events[1:])

    def call(self, payload=None, expected=200, **options):
        payload = {"action": "list"} if payload is None else payload
        status, headers, body = loop.run_until_complete(self.request(payload, **options))
        self.assertEqual(status, expected, body[:250])
        if status == 200:
            self.assertEqual(headers[b"cache-control"], b"no-store")
        if status != 405:
            return json.loads(body)

    def save(self, version, selected, expected=200):
        result = self.call(dict(action="save", version=version, selected=selected), expected)
        if expected == 200:
            self.assertIs(result["enabled"], False)
            self.assertEqual(result["saved"], len(selected))
            self.assertNotEqual(result["version"], version)
        return result

    def test_packaged_route(self):
        self.assertEqual(main.app.routes[0].path, URL)
        initial = self.config.read_bytes()
        info = self.call()
        self.assertIs(info["enabled"], False)
        self.assertEqual(info["selected"], [])
        nodes = info["nodes"]
        self.assertEqual(len(nodes), 5)
        self.assertEqual(nodes[2]["label"], LABEL)
        self.assertEqual(nodes[2]["parent"], nodes[1]["id"])
        self.assertEqual(nodes[4]["parent"], nodes[3]["id"])
        self.assertNotEqual(nodes[2]["id"], nodes[4]["id"])
        self.assertFalse(nodes[0]["selectable"])
        for raw in (STORE, SECOND, ACCOUNT, INBOX, CHILD):
            self.assertNotIn(raw, json.dumps(info))
        self.assertEqual(self.config.read_bytes(), initial)
        self.call(method="GET", expected=405)
        self.shell.assert_called_once()

    def test_save_reload_clear_and_replay(self):
        info = self.call()
        selected = [info["nodes"][i]["id"] for i in (4, 2)]
        saved = self.save(info["version"], selected)
        self.assertEqual(json.loads(self.config.read_bytes()),
                         dict(Enabled=False, SinceUtc="", Folders=[pair(SECOND, CHILD), pair(STORE, CHILD)]))
        self.assertNotIn(LABEL, self.config.read_text("utf8"))
        self.save(info["version"], [], 409)
        self.assertEqual(self.call()["selected"], selected)
        self.save(saved["version"], [])
        self.assertEqual(json.loads(self.config.read_bytes()), dict(Enabled=False, SinceUtc="", Folders=[]))
        self.shell.assert_called_once()

    def test_unavailable_previous_and_legacy_configuration(self):
        self.write(Enabled=False, SinceUtc="", StoreId=STORE, FolderId="11" * 16)
        info = self.call()
        self.assertEqual(len(info["selected"]), 1)
        self.assertNotIn(info["selected"][0], [n["id"] for n in info["nodes"]])
        self.save(info["version"], info["selected"])
        self.assertEqual(json.loads(self.config.read_bytes())["Folders"], [pair(STORE, "11" * 16)])

    def test_explicit_list_supersedes_legacy_selection(self):
        # Outlook.ps1 also treats a present empty list as an explicit reset.
        self.write(Enabled=False, StoreId=STORE, FolderId=CHILD, Folders=[])
        info = self.call()
        self.assertEqual(info["selected"], [])
        self.write(Enabled=False, StoreId=STORE, FolderId=CHILD, Folders=[pair(SECOND, CHILD)])
        self.assertEqual(self.call()["selected"], [info["nodes"][4]["id"]])
        for invalid in (None, {}, "", False):
            self.write(Enabled=False, StoreId=STORE, FolderId=CHILD, Folders=invalid)
            self.call(expected=503)

    def test_forbidden_selections_and_invalid_requests(self):
        old = self.config.read_bytes()
        info = self.call()
        leaf = info["nodes"][2]["id"]
        for invalid in ([info["nodes"][0]["id"]], ["unknown"], [CHILD], [leaf, leaf], [None],
                        [{}], None, [leaf] * 1001, leaf):
            with self.subTest(selected=str(invalid)[:70]):
                self.save(info["version"], invalid, 422)
        for payload in ({"action": "activate"}, {"action": "list", "Enabled": True}, [],
                        {"action": "save", "version": info["version"]}, b"{"):
            self.call(payload, 422)
        self.save("invalid", [leaf], 409)
        self.assertEqual(self.config.read_bytes(), old)

    def test_local_requests_only(self):
        for reject in (dict(client=None), dict(client="192.0.2.10"), dict(host="example.invalid:8765"),
                       dict(host="localhost:8080"), dict(override={"origin": None}),
                       dict(override={"origin": "http://localhost:8765"}),
                       dict(override={"sec-fetch-site": "cross-site"}),
                       dict(override={"x-docpilot-outlook": None}),
                       dict(override={"x-docpilot-outlook": "wrong"})):
            with self.subTest(reject=reject):
                self.call(expected=403, **reject)
        # FastAPI rejects a non-JSON or missing content type before the handler.
        for value in (None, "text/plain"):
            self.call(expected=422, override={"content-type": value})
        self.shell.assert_not_called()
        self.call(host="localhost:8765", client="::1",
                  override={"content-type": "application/json; charset=utf-8", "sec-fetch-site": None})

    def test_refresh_and_permission_change(self):
        first = self.call()
        key = first["nodes"][2]["id"]
        self.records.pop(2)
        refreshed = self.call({"action": "refresh"})
        self.assertNotIn(key, [n["id"] for n in refreshed["nodes"]])
        self.save(first["version"], [key], 409)
        self.save(refreshed["version"], [key], 422)
        self.write(Enabled=False, Folders=[pair(STORE, CHILD)])
        self.records.append(dict(row(STORE, CHILD, INBOX, LABEL), Selectable=False))
        denied = self.call({"action": "refresh"})
        self.save(denied["version"], [key], 422)

    def test_capacity_expiry_and_failed_refresh(self):
        first = self.call()
        for _ in range(6):
            current = self.call()
        self.shell.assert_called_once()
        self.save(first["version"], [], 409)
        clock = time.monotonic
        with patch.object(time, "monotonic", lambda: clock() + 1201):
            self.save(current["version"], [], 409)
            refreshed = self.call()
            self.assertEqual(self.shell.call_count, 2)
            self.shell.side_effect = subprocess.TimeoutExpired("simulation", 50)
            self.call({"action": "refresh"}, 504)
            self.save(refreshed["version"], [], 409)

    def test_configuration_changed_and_active_import(self):
        first = self.call()
        self.write(Enabled=False, Folders=[pair(STORE, INBOX)])
        self.save(first["version"], [], 409)
        self.write(Enabled=True, Folders=[pair(STORE, CHILD)], SinceUtc="2026-12-01T00:00:00Z")
        before = self.config.read_bytes()
        info = self.call()
        self.assertIs(info["enabled"], True)
        self.save(info["version"], [], 409)
        self.assertEqual(self.config.read_bytes(), before)

    def test_persistence_failure_and_concurrent_external_edit(self):
        info = self.call()
        before = self.config.read_bytes()
        with patch.object(os, "replace", side_effect=PermissionError("fake-error")):
            error = self.save(info["version"], [], 503)
        self.assertNotIn("fake-error", str(error))
        self.assertEqual(self.config.read_bytes(), before)
        self.assertFalse(list(self.folder.glob("*.tmp")))
        with patch.object(os, "fsync", side_effect=lambda fd: self.write(Enabled=False, Folders=[])):
            self.save(info["version"], [info["nodes"][2]["id"]], 409)
        self.assertEqual(json.loads(self.config.read_bytes())["Folders"], [])
        self.assertFalse(list(self.folder.glob("*.tmp")))

    def test_bad_config_and_discovery_errors(self):
        self.config.unlink()
        self.call(expected=503)
        for invalid in (b"{", b"[]", b'{"Enabled": 1}', b'{"Enabled":false,"Folders":[{}]}'):
            self.config.write_bytes(invalid)
            self.call(expected=503)
            self.assertEqual(self.config.read_bytes(), invalid)
        self.shell.assert_not_called()
        self.write(Enabled=False, Folders=[])
        for error, status in [(subprocess.TimeoutExpired("fake-error", 1), 504),
                              (subprocess.CalledProcessError(1, "fake-error"), 503),
                              (OSError("fake-error"), 503)]:
            self.shell.side_effect = error
            self.assertNotIn("fake-error", str(self.call(expected=status)))
        self.shell.side_effect = None
        self.shell.return_value.stdout = b"not JSON"
        self.call(expected=503)

    def test_malformed_tree(self):
        account, inbox, leaf = self.records[:3]
        for tree in ([account, account], [leaf], {}, [dict(account, Selectable=True)],
                     [account, dict(inbox, Selectable=1)], [account, dict(inbox, Label="  ")],
                     [account, dict(inbox, Label="a" * 1025)], [dict(account, FolderId="x")],
                     [dict(inbox, ParentId=CHILD), leaf], [account, dict(inbox, StoreId=SECOND)]):
            self.records = tree
            self.call({"action": "refresh"}, 503)
        self.records = []
        self.assertEqual(self.call()["nodes"], [])

    def test_parallel_discovery(self):
        entered, release = threading.Event(), threading.Event()

        def slow(*args, **kwargs):
            entered.set()
            self.assertTrue(release.wait(3))
            return self.fake_tree(*args, **kwargs)

        async def run():
            first = asyncio.create_task(self.request({"action": "refresh"}))
            try:
                self.assertTrue(await asyncio.to_thread(entered.wait, 2))
                self.assertEqual((await self.request({"action": "list"}))[0], 409)
            finally:
                release.set()
            self.assertEqual((await first)[0], 200)

        self.shell.side_effect = slow
        loop.run_until_complete(run())
        self.shell.assert_called_once()


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    # Windows creates an internal socket pair when constructing an asyncio
    # loop. Install the offline barrier immediately afterwards, before import.
    loop = asyncio.new_event_loop()
    sys.addaudithook(offline)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            main = load_candidate(root)
            unittest.main()
    finally:
        loop.close()
