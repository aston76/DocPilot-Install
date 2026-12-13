"""Exercise the exact embedded scanner without a network, real invoices or any user data."""
import asyncio
import hashlib
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

from build_beta37 import workspace_source
from build_beta38 import gate_source, read, scanner_source, support_source


def module(name, source):
    result = sys.modules[name] = ModuleType(name)
    exec(compile(source, name + ".py", "exec"), result.__dict__)  # noqa: S102 - compile the pinned local sources
    return result


w = module("docpilot_workspace", workspace_source())
filing = module("docpilot_local_filing", read("beta35/local_filing.py"))
store = module("docpilot_hash_store", read("beta13/docpilot_hash_store.py"))
spec = importlib.util.spec_from_file_location("docpilot_archive_recovery", Path(__file__).with_name("archive_recovery.py"))
recovery = sys.modules[spec.name] = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recovery)
sha = module("docpilot_startup_sha", scanner_source())


class Recovery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.addCleanup(self.close_log)
        self.home = Path(temp.name)
        self.enterContext(patch.dict(os.environ, {"LOCALAPPDATA": str(self.home)}))
        self.root = self.home / "SynologyDrive" / "ViniWine Sàrl" / w.LEAF
        self.folder = self.root / "Factures" / "Domaine La Colombe" / "2026"
        self.folder.mkdir(parents=True)
        (self.root / "Contrats").mkdir()
        self.cloud = set()
        self.sample = b"%PDF-1.4\n% Facture fictive sans valeur commerciale\n%%EOF"
        self.digest = hashlib.sha256(self.sample).hexdigest()
        self.sizes = {self.digest: len(self.sample)}
        recovery._history.clear()
        recovery._last_log.clear()
        recovery._pause_until = 0
        self.enterContext(patch.object(w, "_drive_archive", return_value=self.root))
        self.enterContext(patch.object(w, "_state", {"ready": True, "root": str(self.root)}))
        self.enterContext(patch.object(recovery, "WINDOWS", True))
        self.enterContext(patch.object(sha, "refresh_catalogue"))
        self.enterContext(patch.object(store, "publish"))
        self.offline = self.enterContext(patch.object(filing, "interrupted", return_value=False))
        original = Path.stat

        def metadata(path, *args, **kwargs):
            s = original(path, *args, **kwargs)
            if path not in self.cloud:
                return s
            return SimpleNamespace(st_file_attributes=0x400020, st_reparse_tag=0,
                                   **{k: getattr(s, k) for k in (
                                       "st_mode", "st_size", "st_ino", "st_dev", "st_mtime_ns", "st_ctime_ns")})
        self.enterContext(patch.object(Path, "stat", metadata))
        self.log = self.home / "DocPilot" / "archive.log"

    @staticmethod
    def close_log():
        for h in list(recovery._log.handlers):
            recovery._log.removeHandler(h)
            h.close()

    def add(self, number=1, data=None):
        p = self.folder / f"facture-fictive-{number}.pdf"
        p.write_bytes(data or self.sample)
        self.cloud.add(p)
        return p

    def test_17_automatic_and_private(self):
        for n in range(17):
            self.add(n, b"PDF " + str(n).encode())
        result = sha.scan(self.root)
        self.assertEqual((result["scan_online_recovered"], result["indexed_files"], result["scan_errors"]), (17, 17, 0))
        self.assertTrue(result["verification_complete"])
        self.assertIn("17 fichiers récupérés", result["scan_message"])
        log = self.log.read_text(encoding="utf-8")
        self.assertIn("17 fichiers récupérés", log)
        self.assertNotIn("Colombe", log)
        self.assertNotIn("facture-fictive", log)
        self.assertFalse(sha.targeted_archive_check(self.root, self.sizes))
        self.cloud.clear()
        with patch.object(sha, "read_hash", side_effect=AssertionError("Re-read of stable file")):
            self.assertEqual(sha.scan(self.root)["indexed_files"], 17)

    def test_interrupted_then_restored(self):
        for n in range(17):
            self.add(n, b"Not my invoice")
        self.offline.return_value = True
        result = sha.scan(self.root)
        self.assertEqual((result["phase"], result["scan_online_pending"], result["scan_errors"]), ("partial", 17, 17))
        self.assertIn("automatique", result["scan_message"])
        self.assertEqual(sha.targeted_archive_check(self.root, self.sizes), [])
        self.offline.return_value = False
        self.assertEqual(sha.scan(self.root)["scan_errors"], 0)

    def test_possible_copy_remains_blocking(self):
        f = self.add()
        self.offline.return_value = True
        with self.assertRaisesRegex(sha.DuplicateCheckIncomplete, "copie possible"):
            sha.targeted_archive_check(self.root, self.sizes)
        self.offline.return_value = False
        self.assertEqual(sha.targeted_archive_check(self.root, self.sizes), [f.relative_to(self.root).as_posix()])
        f.write_bytes(b"x" * len(self.sample))
        self.assertEqual(sha.targeted_archive_check(self.root, self.sizes), [])
        with self.assertRaises(sha.DuplicateCheckIncomplete):
            sha.verify_candidates(self.root, self.sizes, {f.relative_to(self.root).as_posix(): {self.digest}})

    def test_limit_and_target_priority(self):
        self.add(0)
        for n in range(1, 33):
            self.add(n, b"x")
        result = sha.scan(self.root)
        self.assertEqual((result["scan_online_manual"], result["indexed_files"]), (33, 0))
        self.assertEqual(len(result["scan_error_examples"]), 30)
        self.assertEqual(len(sha.targeted_archive_check(self.root, self.sizes)), 1)

    def test_volume_and_free_space(self):
        self.add()
        with patch.object(recovery, "MAX_FILE", 1):
            self.assertIn(recovery.LARGE, sha.scan(self.root)["scan_message"])
        with patch.object(recovery.shutil, "disk_usage", return_value=SimpleNamespace(free=1)):
            self.assertIn(recovery.SPACE, sha.scan(self.root)["scan_message"])
            with self.assertRaises(sha.DuplicateCheckIncomplete):
                sha.targeted_archive_check(self.root, self.sizes)

    def test_no_stale_route_or_non_drive_reads(self):
        self.add()
        w._state["root"] = str(self.home)
        self.assertEqual(sha.scan(self.root)["scan_online_pending"], 1)
        with patch.object(recovery, "WINDOWS", False):
            self.assertEqual(sha.scan(self.root)["scan_online_pending"], 0)
            self.assertEqual(sha.scan(self.root)["scan_errors"], 1)
        self.assertFalse(recovery._history)

    def test_inflight_recall_cannot_fan_out(self):
        self.add()
        with recovery._busy:
            self.assertIn(recovery.BUSY, sha.scan(self.root)["scan_message"])
            with self.assertRaises(sha.DuplicateCheckIncomplete):
                sha.targeted_archive_check(self.root, self.sizes)
        self.assertFalse(recovery._history)

    def test_provider_and_permissions(self):
        f = self.add()
        raw = f.stat()
        with (patch.object(Path, "open", side_effect=PermissionError("private")),
              self.assertRaisesRegex(recovery.Pending, "Accès refusé")):
            recovery.recover(self.root, f, raw)
        with (patch.object(Path, "open", side_effect=OSError("private")),
              self.assertRaisesRegex(recovery.Pending, "automatique")):
            recovery.recover(self.root, f, raw)
        self.assertIn(recovery.RETRY, sha.scan(self.root)["scan_message"])
        self.assertNotIn("private", self.log.read_text(encoding="utf-8"))

    def test_changed_file_and_escape(self):
        f = self.add()
        before = f.stat()
        f.write_bytes(b"x")
        with self.assertRaisesRegex(recovery.Pending, "changé"):
            recovery.recover(self.root, f, before)
        outside = self.home / "private.pdf"
        outside.write_bytes(self.sample)
        with self.assertRaisesRegex(recovery.Pending, "refusé"):
            recovery.recover(self.root, outside, outside.stat())

    def test_repeated_notifications_respect_budget(self):
        self.add()
        with patch.object(recovery, "MAX_BATCH", 1):
            self.assertTrue(sha.scan(self.root)["verification_complete"])
            self.assertFalse(sha.scan(self.root)["verification_complete"])
        self.assertEqual(len(recovery._history), 1)

    def test_mixed_error_count(self):
        self.add()
        self.offline.return_value = True
        with patch.object(sha, "files_in", return_value=(list(self.cloud), ["Accès refusé"])):
            status = sha.scan(self.root)
        self.assertEqual((status["scan_errors"], status["scan_online_pending"]), (2, 1))
        self.assertIn("Erreurs de lecture", status["scan_message"])

    def test_filing_log_is_actionable_and_private(self):
        recovery.filing_failure(409, "http_error", {"code": "file_exists", "message": "private invoice name"})
        recovery.filing_failure(422, "http_error", "private raw payload")
        recovery.filing_failure(423, "http_error", None)
        recovery.filing_failure(409, "permission_denied", {"code": []})
        log = self.log.read_text(encoding="utf-8")
        self.assertIn("Choisissez un autre nom", log)
        self.assertIn("informations manquantes", log)
        self.assertNotIn("private", log)

    def test_support_contract(self):
        patched = support_source()
        compile(patched, "docpilot_support.py", "exec")
        self.assertIn('payload.get("scan_online_manual")', patched)
        self.assertIn('flags |= _ARCHIVE_HINTS["online_only"]', patched)


class Update(unittest.IsolatedAsyncioTestCase):
    async def test_gesture_and_write_share_probe_without_ignoring_update(self):
        # The gate itself is independent of the HTTP layer.
        src = gate_source()
        compile(src, "docpilot_action_update.py", "exec")
        scope = {"asyncio": asyncio, "CHECK_LIMIT": 1.65, "RETRY": 15, "time": __import__("time"), "marker": None, "published": None,
                 "hardware_busy": lambda: False, "scan_checkpoint": lambda: True}
        exec(src[src.index("class Gate:"):src.index("def guarded(")], scope)  # noqa: S102 - local gate implementation
        lookup = Mock(return_value=("37", False))
        updater = Mock(VERSION="37", version_key=int)
        updater.update_status.return_value = {}
        updater.begin.return_value = {"status": "installing"}
        gate = scope["Gate"](updater, lookup=lookup)
        gate.loaded = True
        gate.persist = Mock()
        self.assertFalse((await gate.check())["required"])
        self.assertFalse((await gate.check())["required"])
        self.assertEqual(lookup.call_count, 1)
        gate.checked_at -= 6
        lookup.return_value = ("38", False)
        self.assertTrue((await gate.check())["required"])
        self.assertEqual(lookup.call_count, 2)
        updater.begin.assert_called_once_with(True)
        self.assertTrue((await gate.check())["required"])
        updater.begin.assert_called_once_with(True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
