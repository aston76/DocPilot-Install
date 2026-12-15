"""Exercise the generated modules against an isolated, disposable archive."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import Mock, patch

from routes44 import local_source, workspace_source


def generated(name: str, source: str) -> Any:
    module = ModuleType(name)
    exec(compile(source, name + ".py", "exec"), module.__dict__)  # noqa: S102
    return module


class TestFallback(unittest.TestCase):
    def setUp(self):
        self.w = w = generated("docpilot_workspace", workspace_source())
        self.local = local = generated("docpilot_local_filing", local_source())
        self.enterContext(patch.dict(sys.modules, {w.__name__: w, local.__name__: local}))
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.tmp / "SynologyDrive" / w.DRIVE_COMPANY / w.LEAF
        self.smb = rf"\\192.168.10.2\Commun\{w.DRIVE_COMPANY}\{w.LEAF}"
        self.invoice = self.root / "Factures" / "QA-44.pdf"
        (self.root / "Factures").mkdir(parents=True)
        (self.root / "Contrats").mkdir()
        self.invoice.write_bytes(b"%PDF-1.4\n%synthetic QA-44\n%%EOF")
        self.catalogue = {"root": str(self.root), "company": w.DRIVE_COMPANY}
        w._drive_archive = lambda: self.root
        w.read_catalogue = lambda: self.catalogue
        w._mapped_choices = list
        local.outage = lambda _: True

        def apply(session, documents, root, name, record):
            self.catalogue = dict(record, root=root)
            w._state.update(root=root, company=name, ready=True)

        w.apply_root = apply

    def check(self):
        return self.w.check(None, None, force=True)

    def test_interrupted_drive_accepted_without_masking_outage(self):
        self.assertTrue(self.local.interrupted(self.root))
        self.assertFalse(self.local.local_fallback(self.root))
        self.assertEqual(self.check()["root"], str(self.root))
        self.assertTrue(self.local.local_fallback(self.root))
        self.assertTrue(self.local.interrupted(self.root))
        self.assertFalse(self.local.local_fallback(self.smb))
        self.local.outage = lambda _: False
        self.assertTrue(self.local.local_fallback(self.root))
        self.assertEqual({p.name for p in self.root.iterdir()}, {"Factures", "Contrats"})
        self.assertIn(b"synthetic QA-44", self.invoice.read_bytes())

    def test_manual_filing_allowed_auto_paused_and_permissions_rechecked(self):
        self.check()
        docs = SimpleNamespace(_archive=SimpleNamespace(catalogue=lambda: self.catalogue),
                               _filing_root=lambda session: None, get_session=lambda: None,
                               _get_setting=lambda session, key: "true")
        router = Mock(routes=[])
        app = Mock(router=router)
        fastapi = SimpleNamespace(APIRouter=lambda **kwargs: router, Depends=lambda fn: fn,
                                  Request=object, HTTPException=RuntimeError)
        self.enterContext(patch.dict(sys.modules, {
            "app.api": SimpleNamespace(documents=docs), "fastapi": fastapi,
            "docpilot_inline_filing": SimpleNamespace(local=lambda request: None),
            "starlette.responses": SimpleNamespace(JSONResponse=Mock()),
        }))
        self.w.install(app)
        self.local.install(app)
        self.assertEqual(docs._get_setting(None, "auto_classify_enabled"), "false")
        self.assertEqual(docs._filing_root(None), self.root)
        with patch.object(self.w, "_writable_drive", side_effect=PermissionError()), self.assertRaisesRegex(RuntimeError, "423"):
            docs._filing_root(None)
        self.local.outage = lambda _: False
        self.assertEqual(docs._get_setting(None, "auto_classify_enabled"), "true")

    def test_write_denied_or_timed_out(self):
        self.assertTrue(self.check()["ready"])
        for failure in (PermissionError(), TimeoutError()):
            with patch.object(self.w, "_writable_drive", side_effect=failure):
                self.assertFalse(self.check()["ready"])
                self.assertFalse(self.local.local_fallback(self.root))
        self.assertTrue(self.check()["ready"])

    def test_invalid_identity_never_probed(self):
        (self.root / "Contrats").rmdir()
        self.w._writable_drive = Mock()
        self.assertFalse(self.check()["ready"])
        self.w._writable_drive.assert_not_called()
        self.assertFalse(self.w._drive_ready(self.root, "Autre SA"))

    def test_reconnect_keeps_transaction_on_one_root(self):
        self.catalogue["root"] = self.smb
        original = self.w.identity
        online = False

        def identity(path, company):
            return online if path == self.smb else original(path, company)

        self.w.identity = identity
        self.assertEqual(self.check()["root"], str(self.root))
        self.assertEqual(self.catalogue["synology_smb"], self.smb)
        self.w._active_operations = 1
        online = True
        self.assertEqual(self.check()["root"], str(self.root))
        self.w._end_operation()
        with patch.object(self.w, "_writable_drive") as probe:
            self.assertEqual(self.check()["root"], self.smb)
            self.assertFalse(self.local.local_fallback(self.root))
            probe.assert_not_called()


if __name__ == "__main__":
    unittest.main()
