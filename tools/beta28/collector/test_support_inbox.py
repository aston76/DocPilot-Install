import io
import json
import sqlite3
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock, patch

import support_inbox as inbox

REF = "DP-000000000123"


class InboxTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.path = str(Path(self.root.name) / "operator.db")
        self.cli("pending")
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)

    def cli(self, *args):
        with patch.object(sys, "argv", ["inbox", "--state", self.path, "--token-file", "unused", *args]), patch("sys.stdout", new_callable=io.StringIO):
            inbox.main()

    def deliver(self, seq, event):
        report = dict(schema=1, reference=REF, event_id=str(uuid.uuid4()), version="v0.1.0-beta.28",
                      occurred_at="2026-12-01T18:00:00Z", event=event,
                      status="resolved" if event == "support.retest" else "blocked")
        page = dict(events=[dict(cursor=seq, report=report)], next_cursor=seq, has_more=False)
        opener = Mock()
        opener.open.return_value = io.BytesIO(json.dumps(page).encode())
        with patch.object(inbox, "build_opener", return_value=opener):
            inbox.refresh(self.db, "synthetic-reader-token")

    def state(self):
        return self.db.execute("SELECT state FROM incidents WHERE reference=?", (REF,)).fetchone()[0]

    def test_retest_first_then_old_error_and_manual_update(self):
        self.deliver(1, "support.retest")
        self.deliver(2, "scan.error")
        self.assertEqual(self.state(), "resolved")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 2)
        with self.assertRaises(SystemExit):
            self.cli("mark", REF, "new", "--through", "2")
        self.assertEqual(self.state(), "resolved")

    def test_waiting_and_details_reenter_queue_while_investigation_is_preserved(self):
        self.deliver(1, "scan.error")
        for seq, state, expected in [(2,"awaiting_retest","new"), (3,"needs_details","new"), (4,"investigating","investigating")]:
            self.cli("mark", REF, state, "--through", str(seq-1))
            self.deliver(seq, "scan.error")
            self.assertEqual(self.state(), expected)
        self.deliver(5, "support.retest")
        self.assertEqual(self.state(), "resolved")


if __name__ == "__main__":
    unittest.main()
