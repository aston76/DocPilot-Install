"""Offline checks with disposable folders, no real NAS or invoice access."""
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

from build_beta37 import workspace_source

w = types.ModuleType("docpilot_workspace")
exec(compile(workspace_source(), "docpilot_workspace.py", "exec"), w.__dict__)
company = "ViniWine Sàrl"
network = r"\\192.168.1.12\Commun\ViniWine Sàrl\Fournisseurs-Créanciers"
drive = r"C:\Users\Utilisateur\SynologyDrive\ViniWine Sàrl\Fournisseurs-Créanciers"


class Routing(unittest.TestCase):
    def setUp(self):
        self.record = dict(company=company, root=drive, entries=[{"path": "Factures/Domaine La Colombe"}])
        self.available = {drive, network}
        self.offline = False
        self.writes = []
        w._state.clear()
        w._state.update(ready=False)
        w._active_operations = 0
        w._verified_mapping = None
        w._mapping_roots = (network,)
        def apply(session, documents, root, name, record):
            self.record = dict(record, root=root)
            self.writes.append(root)
            w._state.update(root=root, company=name, ready=True)
        for name, value in {
            "read_catalogue": lambda: self.record,
            "apply_root": apply,
            "_drive_archive": lambda: drive,
            "identity": lambda path, name: path in self.available and name == company,
            "_mapped_choices": lambda: [{"root": network}],
        }.items():
            self.enterContext(patch.object(w, name, value))
        filing = types.SimpleNamespace(interrupted=lambda path: self.offline)
        self.enterContext(patch.dict(sys.modules, {"docpilot_local_filing": filing}))

    def check(self):
        return w.check(None, None, force=True)

    def test_switch_and_restore(self):
        self.record["root"] = network
        self.assertEqual(self.check()["root"], network)
        self.available.remove(network)
        self.assertEqual(self.check()["root"], drive)
        self.assertEqual(self.record["synology_smb"], network)
        self.assertEqual(self.check()["root"], drive)
        self.available.add(network)
        self.assertEqual(self.check()["root"], network)
        self.assertEqual(self.writes, [network, drive, network])
        self.assertEqual(self.record["entries"][0]["path"], "Factures/Domaine La Colombe")

    def test_unknown_mapping_is_never_assumed_to_be_the_same_archive(self):
        self.assertEqual(self.check()["root"], drive)
        w._verified_mapping = network
        self.assertEqual(self.check()["root"], network)

    def test_no_valid_destination(self):
        self.record["root"] = network
        self.available.remove(network)
        self.offline = True
        self.assertFalse(self.check()["ready"])
        self.offline = False
        self.available.clear()
        self.assertFalse(self.check()["ready"])
        self.assertEqual(self.writes, [])

    def test_no_route_switch_during_write(self):
        self.record["root"] = network
        self.check()
        w._active_operations = 1
        self.available.remove(network)
        self.assertEqual(self.check()["root"], network)
        w._end_operation()
        self.assertEqual(self.check()["root"], drive)

    def test_other_company_uses_original_discovery(self):
        self.record["company"] = "Autre SA"
        with patch.object(w, "_standard_check", Mock(return_value={"original": True})):
            self.assertTrue(self.check()["original"])

    def test_network_path_rules(self):
        self.assertTrue(w._network_archive(network))
        self.assertTrue(w._network_archive(network.replace("192.168.1.12", "ViniServeur")))
        for path in [drive, "https://quickconnect.to/viniserveur", network.replace("192.168.1.12", "8.8.8.8"),
                     network.replace(company, "Autre SA"), network + r"\Factures\Domaine La Colombe\2026"]:
            self.assertFalse(w._network_archive(path))

    def test_archive_match_requires_unique_identical_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            folders = [Path(tmp) / name for name in ["drive", "smb", "other"]]
            indexes = []
            for root in folders:
                folder = root / "DocPilot-Partage" / "v1"
                folder.mkdir(parents=True)
                index = folder / "4ad9d921-0ffd-4185-89ec-36ffe5ab74f5.json"
                index.write_text(json.dumps({"files": {"Factures/Domaine La Colombe/2026/test.pdf": [1,2,3,"a"*64]}}))
                indexes.append(index)
            local = w._shared_indexes(folders[0])
            self.assertIsNone(w._paired_mapping(folders[1:], local))
            indexes[2].write_text('{"files":{}}')
            self.assertEqual(w._paired_mapping(folders[1:], local), folders[1])
            indexes[1].write_text('{"files":{"different":[]}}')
            self.assertIsNone(w._paired_mapping(folders[1:], local))


if __name__ == "__main__":
    unittest.main()
