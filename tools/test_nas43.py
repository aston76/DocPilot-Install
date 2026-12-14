"""Exercise a simulated Windows workstation without touching any live share."""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import nas43
from fastapi import FastAPI
from fastapi.testclient import TestClient

DRIVE = r"C:\Users\QAuser\SynologyDrive\ViniWine Sàrl\Fournisseurs-Créanciers"
NAS = r"\\ViniServeur\ViniWine Sàrl\Fournisseurs-Créanciers"


class Report(unittest.TestCase):
    def setUp(self):
        self.available = {DRIVE, NAS}
        self.workspace = SimpleNamespace(
            _state={"ready": True, "root": NAS, "mode": "Réseau direct"},
            read_catalogue=lambda: {"company": "ViniWine Sàrl", "root": NAS},
            key=str.casefold, DRIVE_COMPANY="ViniWine Sàrl", _drive_archive=lambda: DRIVE,
            _network_archive=lambda root: root == NAS, _same_path=lambda a, b: bool(a and a == b),
            identity=lambda path, company: path in self.available)
        self.gate = Mock()
        self.gate.view.return_value = {"required": False, "status": "current"}
        self.drive = SimpleNamespace(interrupted=lambda _: False)
        self.info = {"routes": ["192.168.1.4 via 192.168.1.1"], "dns": ["192.168.1.2"],
                     "mappings": [{"remote": NAS, "local": "Z:", "status": "OK"},
                                  {"remote": r"\\Unrelated\Private", "local": "X:"}], "drive": True}

    def check(self):
        with patch.object(nas43, "windows_info", return_value=self.info):
            return nas43.diagnose(self.workspace, self.drive, self.gate, "v0.1.0-beta.43")

    def test_direct(self):
        out = self.check()
        self.assertTrue(out["ready"])
        self.assertEqual(out["title"], "NAS accessible")
        for field in ("beta.43", "192.168.1.4", "192.168.1.2", "Z:", NAS):
            self.assertIn(field, out["report"])
        for secret in ("Unrelated", "Private", "QAuser"):
            self.assertNotIn(secret, out["report"])

    def test_missing(self):
        self.available.clear()
        self.info = {}
        out = self.check()
        self.assertFalse(out["ready"])
        self.assertIn("non vérifié", out["report"])

    def test_update(self):
        self.gate.view.return_value = {"required": True}
        out = self.check()
        self.assertFalse(out["ready"])
        self.assertIn("Mise à jour", out["title"])

    def test_drive(self):
        self.available.remove(NAS)
        self.assertIn("Relancez", self.check()["message"])
        self.workspace._state["root"] = DRIVE
        self.assertIn("Synology Drive", self.check()["title"])
        self.drive.interrupted = lambda _: True
        self.assertFalse(self.check()["ready"])

    def test_recheck_in_progress_is_not_reported_as_ready(self):
        self.workspace._checking = Mock()
        self.workspace._checking.acquire.return_value = False
        result = self.check()
        self.assertFalse(result["ready"])
        self.assertIn("en cours", result["title"])
        self.workspace._checking.release.assert_not_called()

    def test_synchronization_after_network_change(self):
        signal = Mock()
        self.workspace._checking = signal

        def discover(timeout):
            self.workspace._state["root"] = DRIVE
            return True

        signal.acquire.side_effect = discover
        self.assertIn("Synology Drive", self.check()["title"])
        signal.release.assert_called_once()

    def test_local_only(self):
        app = FastAPI()
        app.state.docpilot_action_update = self.gate
        with patch.dict(sys.modules, docpilot_workspace=self.workspace, docpilot_local_filing=self.drive,
                        docpilot_update=SimpleNamespace(VERSION="beta.43"),
                        docpilot_support=SimpleNamespace(_local=lambda req: "origin" not in req.headers)):
            nas43.install(app)
        client = TestClient(app)
        url = "/api/v1/workspace/diagnostic"
        with patch.object(nas43, "windows_info", return_value=self.info) as info:
            self.assertEqual(client.get(url, headers={"Origin": "https://example.org"}).status_code, 403)
            with nas43._busy:
                self.assertEqual(client.get(url).status_code, 409)
            info.assert_not_called()
            response = client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["Cache-Control"], "no-store")

    @unittest.skipUnless(os.name == "nt", "Windows PowerShell")
    def test_native_powershell(self):
        self.assertIsInstance(nas43.windows_info().get("drive"), bool)


if __name__ == "__main__":
    unittest.main()
