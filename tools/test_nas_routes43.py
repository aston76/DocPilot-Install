"""Execute both generated modules with in-memory Windows paths and no external probes."""
import sys
import time
import unittest
from pathlib import PureWindowsPath
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import Mock, patch

from nas_routes43 import folders_source, workspace_source

COMPANY = "ViniWine Sàrl"
LEAF = "Fournisseurs-Créanciers"
SMB = rf"\\ViniServeur\{COMPANY}\{LEAF}"
LOCAL = SMB.replace("ViniServeur", "ViniServeur.local")
IP = rf"\\192.168.10.42\Commun\{COMPANY}\{LEAF}"
DRIVE = rf"C:\Users\QA\SynologyDrive\{COMPANY}\{LEAF}"
LEGACY = SMB.replace("ViniServeur", "AncienNAS")
INDEX = {"6dafacf5-b1c2-4045-a9dc-8cc943983bab.json": b"paired-index"}


def generated(name: str, source: str) -> Any:
    module = ModuleType(name)
    exec(compile(source, name + ".py", "exec"), module.__dict__)  # noqa: S102 - local build sources only
    return module


class TestRoutes(unittest.TestCase):
    def setUp(self):
        self.w = w = generated("docpilot_workspace", workspace_source())
        self.f = f = generated("docpilot_folders41", folders_source())
        self.company = COMPANY
        self.offline = False
        self.enterContext(patch.dict(sys.modules, {
            "docpilot_workspace": w,
            "docpilot_companies": SimpleNamespace(_company=SimpleNamespace(get=lambda: self.company)),
            "docpilot_local_filing": SimpleNamespace(interrupted=lambda _: self.offline),
        }))
        self.available = {SMB, DRIVE, LOCAL, IP}
        self.categories = {"Factures", "Contrats"}
        self.links = set()
        self.probes = set()
        self.catalogue = {"root": SMB, "company": COMPANY, "entries": [{"path": "Factures/Test"}]}
        self.writes = []
        self.indexes = {DRIVE: INDEX, LOCAL: INDEX}
        outer = self

        class WindowsPath(PureWindowsPath):
            def is_dir(self):
                outer.probes.add(str(self))
                return (str(self) in outer.available or str(self.parent) in outer.available
                        and self.name in outer.categories or str(self / LEAF) in outer.available)

            def is_symlink(self):
                return str(self) in outer.links

            def iterdir(self):
                if str(self) in outer.available:
                    return iter(self / category for category in outer.categories)
                return iter(())

            def resolve(self):
                return self

        def apply(session, docs, root, company, record):
            self.assertTrue(w.identity(root, company))
            self.catalogue = dict(record, root=root)
            self.writes.append(root)
            w._state.update(ready=True, root=root, company=company, state="ready")

        w.Path = f.Path = WindowsPath
        w.bounded = lambda call, *args: call()
        w.read_catalogue = lambda: self.catalogue
        w._drive_archive = lambda: WindowsPath(DRIVE)
        w._shared_indexes = lambda path: self.indexes.get(str(path), {})
        w.search_roots = Mock(return_value=[])
        w._mapping_stamp = time.monotonic()
        w.apply_root = apply

    def check(self):
        return self.w.check(None, None, force=True)

    def mapped(self, *shares):
        self.w.search_roots.return_value = [self.w.Path(path).parent for path in shares]
        self.assertTrue(self.w._mapping_lock.acquire(False))
        self.w._refresh_mappings()

    def test_direct_and_nested_company_names(self):
        self.assertEqual(PureWindowsPath(SMB).parent.name, "")
        for path in SMB, LOCAL, IP, LOCAL.upper(), SMB.replace("ViniServeur", "192.168.10.42"):
            self.assertTrue(self.w._network_archive(path), path)
            self.assertEqual(self.w.archive_company(path).casefold(), COMPANY.casefold())
        for path in DRIVE, LEGACY, LOCAL + r"\Factures", IP.replace("192.168.10.42", "8.8.8.8"), \
                LOCAL.replace(".local", ".local.example"), SMB.replace(COMPANY, "Autre SA"), \
                IP.replace("Commun", r"Commun\.."), "https://quickconnect.to/viniserveur":
            self.assertFalse(self.w._network_archive(path), path)

    def test_identity_requires_categories_and_no_link(self):
        self.assertTrue(self.w.identity(SMB, COMPANY))
        self.assertFalse(self.w.identity(SMB, "Autre SA"))
        self.links.add(SMB)
        self.assertFalse(self.w.identity(SMB, COMPANY))
        self.links.clear()
        self.categories.remove("Contrats")
        self.assertFalse(self.w.identity(SMB, COMPANY))
        self.assertFalse(self.check()["ready"])
        self.assertFalse(self.writes)

    def test_discovery_recovers_company_from_unc_anchor(self):
        for root in SMB, LOCAL, IP:
            choices = self.w.discover(COMPANY, [self.w.Path(root).parent])
            self.assertEqual(choices, [{"root": root, "company": COMPANY}])
            self.assertEqual(self.w.discover("Autre SA", [self.w.Path(root).parent]), [])

    def test_folder_choices_enforce_selected_and_catalogue_company(self):
        self.f._walk = Mock(return_value=(["Factures/Test"], True))
        self.assertEqual(self.f.choices(SMB), ["Factures/Test"])
        self.assertEqual(self.f._paths(LOCAL, COMPANY)[0], ["Factures/Test"])
        self.assertEqual(self.f._paths(LOCAL, "Autre SA")[0], [])
        self.company = "Autre SA"
        self.assertEqual(self.f.choices(SMB), [])
        self.assertEqual(self.f._walk.call_count, 2)

    def test_smb_drive_recovery_and_operation_guard(self):
        self.assertEqual(self.check()["root"], SMB)
        self.w._active_operations = 1
        self.available.remove(SMB)
        self.assertEqual(self.check()["root"], SMB)
        self.w._end_operation()
        self.assertEqual(self.check()["root"], DRIVE)
        self.assertEqual(self.catalogue["synology_smb"], SMB)
        self.assertEqual(self.check()["root"], DRIVE)
        self.available.add(SMB)
        self.assertEqual(self.check()["root"], SMB)
        self.assertEqual(self.writes, [SMB, DRIVE, SMB])
        self.assertEqual(self.catalogue["entries"], [{"path": "Factures/Test"}])
        self.w.search_roots.assert_not_called()

    def test_missing_legacy_share_falls_back_without_discovery(self):
        self.w._standard_check = Mock(side_effect=AssertionError("unsafe discovery"))
        for path in LEGACY, rf"Z:\Commun\{COMPANY}\{LEAF}":
            self.catalogue["root"] = path
            self.assertEqual(self.check()["root"], DRIVE)
            self.assertIsNone(self.catalogue["synology_smb"])
        self.w.search_roots.assert_not_called()

    def test_healthy_legacy_and_other_company_keep_their_routing(self):
        self.w._standard_check = Mock(return_value={"standard": True})
        self.catalogue["root"] = LEGACY
        self.available.add(LEGACY)
        self.assertTrue(self.check()["standard"])
        self.catalogue.update(root=SMB, company="Autre SA")
        self.assertTrue(self.check()["standard"])
        self.assertFalse(self.writes)

    def test_remap_requires_unique_identical_paired_index(self):
        self.available.remove(SMB)
        self.mapped(LOCAL, IP)
        self.assertEqual(self.w._verified_mapping, LOCAL)
        self.assertEqual(self.check()["root"], LOCAL)
        self.assertEqual(self.catalogue["synology_smb"], LOCAL)
        self.assertFalse(self.check()["choices"])
        self.assertEqual(self.writes, [LOCAL])

    def test_unpaired_or_ambiguous_candidates_need_confirmation(self):
        self.available.remove(SMB)
        for remote in ({}, {IP: INDEX, LOCAL: INDEX}, {LOCAL: {next(iter(INDEX)): b"wrong"}}):
            self.indexes = {DRIVE: INDEX, **remote}
            self.mapped(LOCAL, IP)
            self.assertIsNone(self.w._verified_mapping)
            state = self.check()
            self.assertEqual(state["root"], DRIVE)
            self.assertEqual({choice["root"] for choice in state["choices"]}, {LOCAL, IP})
            self.assertEqual(self.catalogue["synology_smb"], SMB)
        self.assertEqual(self.writes, [DRIVE])

    def test_remap_rechecks_identity_before_selecting(self):
        self.mapped(LOCAL)
        self.available.difference_update({SMB, LOCAL})
        self.assertEqual(self.check()["root"], DRIVE)
        self.offline = True
        self.assertFalse(self.check()["ready"])
        self.assertEqual(self.writes, [DRIVE])

    def test_mapping_only_probes_configured_allowed_hosts(self):
        self.mapped(LOCAL, LEGACY, SMB.replace("ViniServeur", "8.8.8.8"))
        self.assertEqual(self.w._mapping_roots, (LOCAL,))
        self.assertEqual(self.w.search_roots.call_count, 1)
        self.assertTrue(all(self.w.Path(path).drive == self.w.Path(LOCAL).drive for path in self.probes))


if __name__ == "__main__":
    unittest.main()
