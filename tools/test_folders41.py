"""Synthetic archives only. No network, user profile, model account or database."""
import contextvars
import copy
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import folders41 as f

sys.path.insert(0, str(Path(__file__).parent / "beta11"))
import docpilot_workspace as workspace


class Folders(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.company = "Atelier des Brumes SA"
        self.root = self.base / "SynologyDrive" / self.company / workspace.LEAF
        self.vendor = "Factures/Étoile polaire"
        (self.root / self.vendor / "2026").mkdir(parents=True)
        (self.root / f.PRICES).mkdir()
        self.record = {"root": str(self.root), "company": self.company, "entries": [
            {"path": self.vendor, "supplier": "Étoile polaire", "layout": "irregular",
                 "filename_label": "EP", "aliases": ["Maison du Cap SA"]},
            {"path": "Factures/Ancien", "aliases": ["Disparu"]}]}
        self.active = contextvars.ContextVar("company", default=self.company)
        self.archive = SimpleNamespace(catalogue=lambda: self.record)
        modules = patch.dict(sys.modules, docpilot_archive=self.archive,
                            docpilot_companies=SimpleNamespace(_company=self.active))
        modules.start()
        self.addCleanup(modules.stop)
        f.install()
        f.install()

    def routes(self, hint):
        message = self.archive.prompt(hint)
        self.assertLessEqual(len(message), 1600)
        self.assertNotIn(str(self.base), message)
        return json.loads(message.splitlines()[-1])

    def test_added_after_selection_and_aliases(self):
        original = copy.deepcopy(self.record)
        self.assertEqual(self.routes("Facture Maison du Cap"), [self.vendor])
        added = f.PRICES + "/Maison du Cap SA"
        (self.root / added).mkdir()
        self.assertEqual(self.routes("MAISON DU CAP - Liste de prix"), [added, self.vendor])
        items = {item["path"]: item for item in self.archive.catalogue()["entries"]}
        self.assertEqual(set(items), {added, self.vendor})
        self.assertEqual(items[self.vendor]["filename_label"], "EP")
        self.assertEqual(items[self.vendor]["layout"], "irregular")
        self.assertIn("Maison du Cap SA", items[self.vendor]["aliases"])
        self.assertIn("Maison du Cap SA", items[added]["aliases"])
        items[self.vendor]["aliases"].clear()
        self.assertEqual(self.record, original)
        (self.root / added).rmdir()
        self.assertEqual(self.routes("Disparu - Facture"), [])

    def test_nested_choices_no_files_or_service_directories(self):
        target = "Contrats/Exemple/Annexes/2027"
        (self.root / target).mkdir(parents=True)
        for hidden in ("@eaDir", "DocPilot-Partage", "#recycle", ".index"):
            (self.root / hidden / "Cache").mkdir(parents=True)
        (self.root / target / "client.pdf").write_bytes(b"synthetic")
        paths = f.choices(self.root, "Exemple 2027")
        self.assertEqual(paths[0], target)
        self.assertIn(self.vendor + "/2026", paths)
        self.assertIn("Contrats/Exemple/Annexes", paths)
        self.assertFalse(any("Cache" in p or "pdf" in p or "\\" in p for p in paths))
        for bad in ("..", "nul.zip", "COM1", "a:b", "a.", "a ", "a\nb", "réel\\autre"):
            self.assertFalse(f._valid(bad))

    def test_wrong_company_or_invalid_root(self):
        self.active.set("Autre Société")
        self.assertFalse(self.routes("Facture Etoile polaire"))
        self.assertFalse(f.choices(self.root))
        self.active.set(self.company)
        self.record["company"] = "Autre Société"
        self.assertFalse(self.archive.catalogue()["entries"])
        self.assertFalse(f.choices(self.root.parent))
        self.assertFalse(f.choices(self.root / "Factures" / ".."))

    def test_budget_and_context(self):
        for n in range(200):
            (self.root / "Factures" / f"Exemple {n}").mkdir()
        self.assertEqual(self.routes("SA AG 2026 facture"), [])
        self.assertEqual(self.routes("Facture Etoile Polaire"), [self.vendor])
        self.assertTrue(0 < len(self.routes(" ".join(f"Exemple {n}" for n in range(200)))) <= 8)
        self.assertFalse(self.routes("Déclaration douanière"))
        (self.root / "Douanes").mkdir()
        self.assertEqual(self.routes("Déclaration douanière"), ["Douanes"])
        with patch.object(f, "_MAX_DIRS", 4):
            self.assertLessEqual(len(f.choices(self.root)), 4)
        with patch.object(f, "_MAX_ENTRIES", 3):
            self.assertLessEqual(len(f.choices(self.root)), 3)
        with patch.object(f, "_MAX_SECONDS", 0):
            self.assertEqual(f.choices(self.root), [])

    def test_junction_and_cloud(self):
        def directory(tag):
            return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400, st_reparse_tag=tag)
        self.assertFalse(f._folder(directory(0xA0000003)))
        self.assertFalse(f._folder(directory(0xA000000C)))
        self.assertFalse(f._folder(directory(0)))
        self.assertTrue(f._folder(directory(0x9000201A)))

    def test_no_links(self):
        external = self.base / "Private"
        (external / "NotAnOption").mkdir(parents=True)
        try:
            (self.root / "Factures" / "Lien").symlink_to(external, target_is_directory=True)
        except OSError as error:
            self.skipTest(str(error))
        self.assertFalse(any("Lien" in p or "NotAnOption" in p for p in f.choices(self.root)))
        self.assertFalse(self.routes("Facture Lien"))

    def test_unavailable_is_not_a_stale_destination(self):
        with patch.object(os, "scandir", side_effect=PermissionError):
            self.assertFalse(f.choices(self.root))
            self.assertFalse(self.routes("Facture étoile polaire"))
            self.assertEqual(self.archive.catalogue()["entries"], self.record["entries"])
        self.assertEqual(self.routes("Facture étoile polaire"), [self.vendor])

    def test_short_cache_is_bypassed_for_new_analysis_and_choices(self):
        with patch.object(f, "_walk", wraps=f._walk) as walk:
            self.archive.catalogue()
            self.archive.catalogue()
            self.assertEqual(walk.call_count, 1)
            self.routes("Facture étoile polaire")
            self.assertEqual(walk.call_count, 2)
            (self.root / "Factures/Nouveau").mkdir()
            self.assertIn("Factures/Nouveau", f.choices(self.root))
            self.assertIn("Factures/Nouveau", {e["path"] for e in self.archive.catalogue()["entries"]})
            self.assertEqual(walk.call_count, 4)


if __name__ == "__main__":
    unittest.main()
