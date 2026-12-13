"""Temporary dummy documents only. No network, credentials or live DocPilot data."""
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import relocate_files41 as files


class RelocationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.old = "Factures/Entrée/test.pdf"
        self.new = "Factures/Fournisseur fictif/2026/Pièce reclassée.pdf"
        self.source = self.root / self.old
        self.destination = self.root / self.new
        self.source.parent.mkdir(parents=True)
        self.destination.parent.mkdir(parents=True)
        self.content = b"%PDF-1.4\n% Facture sans valeur - Test 41\n%%EOF"
        self.source.write_bytes(self.content)
        self.digest = hashlib.sha256(self.content).hexdigest()
        self.size = len(self.content)
        self.snapshot = files.inspect_source(self.root, self.old, self.digest)
        self.commit = Mock(return_value=True)
        self.rollback = Mock(return_value=True)

    def move(self, **overrides):
        values = {"root": self.root, "source": self.old, "destination": self.new,
                  "expected_sha256": self.digest, "expected_size": self.size, "snapshot": self.snapshot,
                  "commit": self.commit, "rollback": self.rollback}
        return files.relocate(**(values | overrides))

    def refused(self, code, **overrides):
        with self.assertRaises(files.RelocationError) as raised:
            self.move(**overrides)
        self.assertEqual(raised.exception.code, code, str(raised.exception))
        self.assertEqual(raised.exception.uncertain, code == "relocation_uncertain")

    def test_check_size_without_downloading_source(self):
        with patch.object(files._Archive, "open", side_effect=AssertionError("unexpected read")):
            self.assertEqual(files.source_size(self.root, self.old), len(self.content))

    def test_verified_single_move(self):
        seen = []
        verify = files._Archive.verify

        def observe(archive, path, expected):
            verify(archive, path, expected)
            seen.append(path)

        def commit():
            self.assertEqual(seen, [self.destination])
            self.assertFalse(self.source.exists())
            self.assertTrue(self.destination.exists())

        self.commit.side_effect = commit
        with patch.object(files._Archive, "verify", observe):
            moved = self.move(source=self.old.replace("/", "\\"), expected_sha256=self.digest.upper())
        self.assertEqual(moved, self.destination)
        self.assertEqual(moved.read_bytes(), self.content)
        self.assertEqual(moved.stat().st_ino, self.snapshot.file_id[1])
        self.commit.assert_called_once_with()
        self.rollback.assert_not_called()
        self.assertEqual([p for p in self.root.rglob("*") if p.is_file()], [self.destination])

    def test_declines_bad_or_changed_source(self):
        for changes in ({"expected_size": None}, {"expected_size": True}, {"expected_size": self.size+1},
                        {"expected_sha256": "x"}, {"expected_sha256": "0"*64}):
            self.refused("source_changed", **changes)
        self.source.write_bytes(b"*"*self.size)
        self.refused("source_changed")
        self.assertEqual(self.source.read_bytes(), b"*"*self.size)
        self.assertFalse(self.destination.exists())
        self.commit.assert_not_called()

    def test_byte_identical_substitution_invalidates_confirmation(self):
        self.source.rename(self.source.with_name("a.pdf"))
        self.source.write_bytes(self.content)
        self.refused("source_changed")
        self.assertFalse(self.destination.exists())

    def test_unsafe_names_and_routes(self):
        for name in ("../escape.pdf", "A/../escape.pdf", r"A\.\escape.pdf", "/absolute.pdf",
                     r"\\nas\outside.pdf", r"C:\outside.pdf", "C:file.pdf", "file.pdf:stream",
                     "NUL.pdf", "COM¹.pdf", "AUX .pdf", "A//x.pdf", "A./x.pdf", "A /x.pdf",
                     "DocPilot-Partage/v1/index.pdf", "x.pdf.", "x.pdf ", "A/\0.pdf"):
            with self.subTest(name=name):
                self.refused("unsafe_path", destination=name)
        self.refused("invalid_extension", destination="x.exe")
        self.refused("folder_missing", destination="absent/target.pdf")
        self.refused("file_exists", destination=self.old)
        self.assertFalse((self.root / "absent").exists())
        self.assertEqual(self.source.read_bytes(), self.content)
        self.commit.assert_not_called()

    def test_reject_links(self):
        try:
            os.link(self.source, self.root/"second.pdf")
        except OSError as exc:
            self.skipTest(str(exc))
        self.refused("unsafe_path")
        self.assertTrue(self.source.exists())
        self.assertFalse(self.destination.exists())

    def test_linked_parent_and_source_and_root(self):
        link = self.root / "shortcut"
        try:
            link.symlink_to(self.destination.parent, target_is_directory=True)
        except OSError as exc:
            self.skipTest(str(exc))
        self.refused("unsafe_path", destination="shortcut/moved.pdf")
        (self.root / "alias.pdf").symlink_to(self.source)
        self.refused("unsafe_path", source="alias.pdf", snapshot=None)
        self.refused("unsafe_path", root=link)
        self.assertTrue(self.source.exists())
        self.assertFalse(self.destination.exists())

    def test_non_symlink_reparse_point_is_also_rejected(self):
        probe = Mock()
        probe.lstat.return_value = Mock(st_mode=0o40755, st_file_attributes=0x400, st_reparse_tag=0xA0000003)
        with self.assertRaises(files.RelocationError) as caught:
            files._safe_stat(probe, directory=True)
        self.assertEqual(caught.exception.code, "unsafe_path")

    def test_other_root_cannot_use_frozen_confirmation(self):
        other = self.root / "Other"
        (other / self.old).parent.mkdir(parents=True)
        (other / self.old).write_bytes(self.content)
        self.refused("archive_changed", root=other)
        self.assertEqual((other / self.old).read_bytes(), self.content)
        self.assertEqual(self.source.read_bytes(), self.content)
        self.commit.assert_not_called()

    def test_same_length_edit_in_root_check_is_not_moved(self):
        changes = []
        def changed():
            if not changes:
                changes.append(True)
                self.source.write_bytes(b"Y"*self.size)
            return True
        self.refused("source_changed", check_root=changed)
        self.assertFalse(self.destination.exists())
        self.assertEqual(self.source.read_bytes(), b"Y"*self.size)

    def test_switch_archive_prevents_move(self):
        self.refused("archive_changed", check_root=lambda: False)
        self.assertTrue(self.source.exists())
        self.assertFalse(self.destination.exists())

    def test_switch_after_move_restores_source(self):
        self.refused("archive_changed", check_root=lambda: not self.destination.exists())
        self.assertEqual(self.source.read_bytes(), self.content)
        self.assertFalse(self.destination.exists())
        self.commit.assert_not_called()
        self.rollback.assert_called_once_with()

    def test_collision_after_preflight_never_replaces_file(self):
        move = files._rename

        def collide(archive, fd, old, new):
            new.write_bytes(b"already here")
            move(archive, fd, old, new)

        with patch.object(files, "_rename", collide):
            self.refused("file_exists")
        self.assertEqual(self.source.read_bytes(), self.content)
        self.assertEqual(self.destination.read_bytes(), b"already here")
        self.commit.assert_not_called()

    def test_rollback_after_failed_database_commit(self):
        self.commit.side_effect = RuntimeError("synthetic database failure")
        self.refused("commit_failed")
        self.rollback.assert_called_once_with()
        self.assertEqual(self.source.read_bytes(), self.content)
        self.assertFalse(self.destination.exists())

    def test_lost_rename_reply_restores_source(self):
        move = files._rename

        def lost(archive, fd, old, new):
            move(archive, fd, old, new)
            if old == self.source:
                raise OSError("no reply")

        with patch.object(files, "_rename", lost):
            self.refused("move_failed")
        self.assertEqual(self.source.read_bytes(), self.content)
        self.assertFalse(self.destination.exists())
        self.commit.assert_not_called()

    def test_rollback_does_not_overwrite_new_occupant(self):
        def conflict():
            self.source.write_bytes(b"Another invoice")
            raise ValueError("database failure")
        self.commit.side_effect = conflict
        self.refused("relocation_uncertain")
        self.assertEqual(self.source.read_bytes(), b"Another invoice")
        self.assertEqual(self.destination.read_bytes(), self.content)

    def test_unavailable_reverse_move_preserves_only_copy(self):
        move = files._rename

        def disconnected(archive, fd, old, new):
            if old == self.destination:
                raise OSError("outage")
            move(archive, fd, old, new)

        self.commit.return_value = False
        with patch.object(files, "_rename", disconnected):
            self.refused("relocation_uncertain")
        self.assertFalse(self.source.exists())
        self.assertEqual(self.destination.read_bytes(), self.content)

    def test_commit_and_rollback_failures(self):
        self.commit.side_effect = RuntimeError("commit")
        self.rollback.side_effect = RuntimeError("rollback")
        self.refused("relocation_uncertain")
        self.assertEqual(self.source.read_bytes(), self.content)
        self.assertFalse(self.destination.exists())

    @unittest.skipIf(os.name == "nt", "Source handle prevents concurrent writes on Windows")
    def test_destination_content_changed_after_move(self):
        move = files._rename

        def edited(archive, fd, old, new):
            move(archive, fd, old, new)
            new.write_bytes(b"Edited after move")
        with patch.object(files, "_rename", edited):
            self.refused("relocation_uncertain")
        self.assertEqual(self.destination.read_bytes(), b"Edited after move")
        self.commit.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows share-mode locks")
    def test_destination_is_write_protected_until_commit(self):
        def write_attempt():
            with self.assertRaises(OSError):
                self.destination.write_bytes(b"competing write")
        self.commit.side_effect = write_attempt
        self.move()
        self.assertEqual(self.destination.read_bytes(), self.content)


if __name__ == "__main__":
    unittest.main()
