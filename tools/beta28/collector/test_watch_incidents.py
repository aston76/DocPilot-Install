"""Exercise the minute dispatcher on a synthetic inbox. No model, network, or launchd calls."""
import io
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

import watch_incidents as watch


class DispatchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "inbox.sqlite3"
        self.addCleanup(patch.stopall)
        patch.object(watch, "OPS", self.root).start()
        patch.object(watch, "DB", self.db).start()
        # A successful sync with no side effects. The pending data below is entirely synthetic.
        self.transport = patch.object(watch.subprocess, "run").start()
        with closing(sqlite3.connect(self.db)) as database, database:
            database.executescript("""
            CREATE TABLE incidents(reference TEXT PRIMARY KEY,state TEXT NOT NULL);
            CREATE TABLE events(position INTEGER PRIMARY KEY,reference TEXT NOT NULL);
            """)
        self.ref = "DP-000000000111"
        self.other = "DP-000000000222"
        self.at = 1796205600

    def record(self, ref, position, state="new"):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("INSERT INTO events VALUES (?,?)", (position, ref))
            db.execute("INSERT INTO incidents VALUES (?,?) ON CONFLICT(reference) DO UPDATE SET state=excluded.state",
                       (ref, state))

    def dispatch(self, now, invoke):
        started = Mock(side_effect=lambda:watch.work(now, invoke))
        watch.poll(now, started)
        # The only allowed subprocess here is the mocked inbox synchronizer.
        for call in self.transport.call_args_list:
            self.assertEqual(str(watch.INBOX), call.args[0][1])
        return started.call_count

    def acknowledged(self, pending, output):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executemany("UPDATE incidents SET state='awaiting_retest' WHERE reference=?",
                           [(ref,) for ref, through in pending])
        return True

    def test_window_at_each_requested_minute_and_daylight_saving(self):
        normal_now = datetime
        zurich = ZoneInfo("Europe/Zurich")
        for month in (7, 12):
            for hour, minute, expected in ((7,59,False),(8,0,True),(22,59,True),(23,0,True),(23,1,False)):
                instant = normal_now(2026, month, 2, hour, minute, tzinfo=zurich).astimezone(timezone.utc)
                # The process's timezone need not be Europe/Zurich (summer and winter offsets differ).
                with self.subTest(month=month, hour=hour, minute=minute):
                    with patch.object(watch, "datetime") as clock, patch.object(watch, "poll") as poll, \
                            patch.object(watch, "work") as run, patch.object(os, "umask"), \
                            patch.object(sys, "argv", ["watch", "poll"]):
                        clock.now.side_effect = lambda tz: instant.astimezone(tz)
                        watch.main()
                        self.assertEqual(poll.called, expected)
                        run.assert_not_called()
                        self.assertEqual(clock.now.call_args.args[0].key, "Europe/Zurich")
                    with patch.object(watch, "datetime") as clock, patch.object(watch, "work") as run, \
                            patch.object(os, "umask"), patch.object(sys, "argv", ["watch", "work"]):
                        clock.now.side_effect = lambda tz: instant.astimezone(tz)
                        watch.main()
                        self.assertEqual(run.called, expected)

    def test_empty_inbox_and_resolved_report_do_not_activate(self):
        invoke = Mock()
        self.assertEqual(self.dispatch(self.at, invoke), 0)
        self.record(self.ref, 1, "resolved")
        self.assertEqual(self.dispatch(self.at+60, invoke), 0)
        invoke.assert_not_called()

    def test_new_group_one_worker_idempotent_then_new_evidence_runs_again(self):
        self.record(self.ref, 1)
        self.record(self.other, 2)
        self.record(self.ref, 3)
        invoke = Mock(side_effect=self.acknowledged)
        self.assertEqual(self.dispatch(self.at, invoke), 1)
        self.assertEqual(invoke.call_count, 1)
        self.assertEqual(set(invoke.call_args.args[0]), {(self.other,2),(self.ref,3)})
        self.assertEqual(self.dispatch(self.at+60, invoke), 0)
        self.record(self.ref, 4)
        self.assertEqual(self.dispatch(self.at+120, invoke), 1)
        self.assertEqual(invoke.call_args.args[0], [(self.ref,4)])
        self.assertEqual(invoke.call_count, 2)

    def test_failure_retry_delay_and_cap_then_new_cursor_is_eligible(self):
        self.record(self.ref, 1)
        invoke = Mock(return_value=False)
        with patch.object(sys,"stderr",new_callable=io.StringIO):
            for offset, expected in ((0,1),(60,0),(1799,0),(1800,1),(3599,0),(3600,1),(5400,0),(10000,0)):
                with self.subTest(offset=offset):
                    self.assertEqual(self.dispatch(self.at+offset, invoke), expected)
        self.assertEqual(invoke.call_count, 3)
        with closing(sqlite3.connect(self.db)) as db, db:
            self.assertEqual(db.execute("SELECT tries,done FROM activations").fetchone(), (3,0))
        self.record(self.ref, 2)
        self.assertEqual(self.dispatch(self.at+10060, self.acknowledged), 1)

    def test_offline_feed_still_dispatches_local_evidence_and_surfaces_outage(self):
        self.record(self.ref, 1)
        self.transport.side_effect = TimeoutError("synthetic outage")
        invoke = Mock(side_effect=self.acknowledged)
        wake = Mock(side_effect=lambda:watch.work(self.at, invoke))
        with self.assertRaisesRegex(RuntimeError, "feed unavailable"):
            watch.poll(self.at, wake)
        wake.assert_called_once()
        invoke.assert_called_once()
        with self.assertRaisesRegex(RuntimeError, "feed unavailable"):
            watch.poll(self.at+60, wake)
        wake.assert_called_once()

    def test_exit_zero_without_recorded_decision_retries_only_the_unhandled_reference(self):
        self.record(self.ref, 1)
        self.record(self.other, 2)
        def partial(pending, output):
            self.acknowledged([(self.ref, 1)], output)
            return True
        with patch.object(sys,"stderr",new_callable=io.StringIO):
            self.assertFalse(watch.work(self.at, partial))
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(dict(db.execute("SELECT ref,done FROM activations")), {self.ref:1, self.other:0})
        invoke = Mock(side_effect=self.acknowledged)
        self.assertEqual(self.dispatch(self.at+60, invoke), 0)
        self.assertEqual(self.dispatch(self.at+1800, invoke), 1)
        self.assertEqual(invoke.call_args.args[0], [(self.other,2)])

    def test_overlapping_workers_cannot_invoke_twice(self):
        started, finish = threading.Event(), threading.Event()
        self.record(self.ref, 1)
        def first(pending, output):
            started.set()
            finish.wait(3)
            return self.acknowledged(pending, output)
        thread = threading.Thread(target=watch.work, args=(self.at, first))
        thread.start()
        try:
            self.assertTrue(started.wait(2))
            self.record(self.other, 2)
            duplicate = Mock()
            watch.work(self.at+60, duplicate)
            duplicate.assert_not_called()
        finally:
            finish.set()
            thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertEqual(self.dispatch(self.at+120, self.acknowledged),1)


if __name__ == "__main__":
    unittest.main()
