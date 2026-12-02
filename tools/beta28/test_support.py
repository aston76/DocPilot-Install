import json
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
import docpilot_support as support
from support_schema import valid_event, validate_report


class SupportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.version = "v0.1.0-beta.28"
        self.journal = support.Journal(lambda: self.directory, lambda: self.version)
        self.fields = {"event": "import.pdf_link", "stage": "import", "source": "drop"}
        self.addCleanup(patch.stopall)
        patch.dict("os.environ", DOCPILOT_SUPPORT_URL="").start()

    def reports(self):
        with self.journal.db() as db:
            return [json.loads(row[0]) for row in db.execute("SELECT payload FROM events ORDER BY id")]

    def test_private_fields_and_numeric_boundaries(self):
        for field, value in (("path", "private.pdf"), ("line", True), ("column", 10000001),
                             ("site", "merchant.pdf"), ("code", "private.pdf"), ("count", -1),
                             ("status", ["failed"]), ("http_status", "422"), ("reference", "DP-" + "F"*12)):
            self.assertFalse(valid_event(dict(self.fields, **{field: value})))
        ref = self.journal.record(dict(self.fields, site="389fa842f6a9", line=10000000, column=1))
        report = self.reports()[0]
        self.assertTrue(validate_report(report))
        self.assertEqual(report["reference"], ref["reference"])
        for invalid in (dict(version="private.pdf"), dict(event_id=None), dict(occurred_at="2026-02-30T00:00:00Z"),
                        dict(schema=True), dict(file="private.pdf")):
            self.assertFalse(validate_report(dict(report, **invalid)))

    def test_recurrence_survives_updates_and_resolution_is_idempotent(self):
        first = self.journal.record(self.fields)
        self.version = "v0.1.0-beta.29"
        after_restart = support.Journal(lambda: self.directory, lambda: self.version)
        repeat = after_restart.record(dict(self.fields, count=2, line=12))
        self.assertEqual(first, repeat)
        resolve = {"event": "support.retest", "status": "resolved", "code": "user_confirmed"}
        after_restart.record(resolve, first["reference"])
        after_restart.record(resolve, first["reference"])
        self.assertTrue(after_restart.status(first["reference"])["resolved"])
        self.assertNotEqual(after_restart.record(self.fields), first)
        reports = self.reports()
        self.assertEqual(len(reports), len({r["event_id"] for r in reports}))
        self.assertEqual([r["version"] for r in reports[:2]], ["v0.1.0-beta.28", "v0.1.0-beta.29"])
        self.assertEqual(len(reports), 4)

    def test_queue_bound_and_delivery_retries(self):
        with patch.object(support, "LIMIT", 2):
            ref = self.journal.record(self.fields)["reference"]
            self.journal.record(self.fields)
            with self.assertRaises(BufferError):
                self.journal.record(self.fields)
            with patch.object(support, "send", side_effect=[False, True, True]) as sender:
                with self.assertRaises(OSError):
                    self.journal.deliver_one("https://collector.invalid/")
                self.assertFalse(self.journal.status(ref)["delivered"])
                self.assertTrue(self.journal.deliver_one("https://collector.invalid/"))
                self.assertEqual(sender.call_args_list[0], sender.call_args_list[1])
                self.assertTrue(self.journal.deliver_one("https://collector.invalid/"))
                self.assertFalse(self.journal.deliver_one("https://collector.invalid/"))
                self.assertTrue(self.journal.status(ref)["delivered"])
            self.journal.record(self.fields)
            self.assertEqual(len(self.reports()), 2)

    def test_network_worker_and_strict_receipts(self):
        ref = self.journal.record(self.fields)["reference"]
        report = self.reports()[0]

        class Reply:
            status = 201
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def read(self, limit):
                return json.dumps(self.receipt).encode()

        reply = Reply()
        with patch.object(support, "build_opener") as factory:
            factory.return_value.open.return_value = reply
            for receipt in ({"reference": ref}, {"event_id": report["event_id"]}, {},
                            dict(reference=ref, event_id="wrong")):
                reply.receipt = receipt
                self.assertFalse(support.send("https://test.invalid/reports", report))
            reply.receipt = {k: report[k] for k in ("reference", "event_id")}
            self.assertTrue(support.send("https://test.invalid/reports", report))
        delivered = threading.Event()
        def received(url, payload):
            delivered.set()
            return True
        with patch.object(support, "destination", return_value="https://test.invalid/"), patch.object(support, "send", received):
            worker = threading.Thread(target=self.journal.run)
            worker.start()
            try:
                self.assertTrue(delivered.wait(2))
            finally:
                self.journal.stop.set()
                self.journal.wake.set()
                worker.join(2)
            self.assertFalse(worker.is_alive())
        self.assertTrue(self.journal.status(ref)["delivered"])

    def test_local_routes_and_redaction(self):
        app = FastAPI()
        @app.post("/api/v1/documents/upload")
        def upload():
            raise HTTPException(504, "[WinError 10060] C:/Private/Customer.pdf")
        @app.post("/api/v1/documents/123/validate")
        def file_document():
            raise sqlite3.OperationalError("database is locked: Customer.pdf")
        @app.get("/api/v1/scanner")
        def scan():
            return {"status": "error", "message": "Customer.pdf code pilote : 0x8021000A", "session": "secret"}

        support.install(app)
        support.install(app)
        app.state.docpilot_support.folder = lambda: self.directory
        app.state.docpilot_support.version = lambda: self.version
        with TestClient(app, raise_server_exceptions=False) as client:
            events = "/api/v1/support/events"
            status = "/api/v1/support/status"
            self.assertIsNone(client.get(status).json()["reference"])
            self.assertEqual(client.post(events, json=self.fields, headers={"Origin": "https://outside.test"}).status_code, 403)
            self.assertEqual(client.post(events, json=self.fields, headers={"Host": "outside.test"}).status_code, 403)
            self.assertEqual(client.post(events, json=dict(self.fields, path="private")).status_code, 422)
            self.assertEqual(client.post(events, content=b"input").status_code, 415)
            self.assertEqual(client.post(events, json={"event": "x"*2000}).status_code, 413)
            got = client.post(events, json=self.fields).json()
            self.assertFalse(got["delivered"])
            ref = got["reference"]
            self.assertEqual(client.get(status, params={"reference": ref}).json()["reference"], ref)
            self.assertEqual(client.get(status, params={"reference": "DP-000000000000"}).status_code, 404)
            upload_error = client.post("/api/v1/documents/upload?private=secret")
            self.assertEqual(upload_error.status_code, 504)
            self.assertRegex(upload_error.headers["X-DocPilot-Support-Reference"], r"^DP-[A-F0-9]{12}$")
            self.assertEqual(client.post("/api/v1/documents/123/validate").status_code, 500)
            first_scan = client.get("/api/v1/scanner")
            self.assertEqual(first_scan.json()["session"], "secret")
            self.assertEqual(client.get("/api/v1/scanner").headers["X-DocPilot-Support-Reference"],
                             first_scan.headers["X-DocPilot-Support-Reference"])
            resolve = "/api/v1/support/resolve"
            self.assertEqual(client.post(resolve, json={"reference": ref}).status_code, 200)
            self.assertTrue(client.get(status).json()["resolved"])
        reports = self.reports()
        self.assertEqual([r.get("code") for r in reports],
                         [None, "timeout_10060", "sqlite_busy", "wia_communication", "user_confirmed"])
        self.assertTrue(all(validate_report(r) for r in reports))
        self.assertNotRegex(json.dumps(reports), r"Customer|secret|Private|sqlite3|documents/|C:/")

    def test_invalid_destination_and_concurrent_recurrence(self):
        for url in ("http://test.invalid/", "https://secret@test.invalid/events", "https://test.invalid/?token=x"):
            with patch.dict("os.environ", DOCPILOT_SUPPORT_URL=url):
                self.assertFalse(support.destination())
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=5) as executor:
            refs = list(executor.map(lambda _: self.journal.record(self.fields)["reference"], range(10)))
        self.assertEqual(len(set(refs)), 1)
        self.assertEqual(len(self.reports()), 10)


if __name__ == "__main__":
    unittest.main()
