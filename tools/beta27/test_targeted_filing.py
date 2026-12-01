"""Exercise the size filter independently of the background archive index."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'beta13'))
import docpilot_startup_sha as checks


class TargetedFilingTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.invoice = b'PDF test document'
        self.digest = hashlib.sha256(self.invoice).hexdigest()
        self.sizes = {self.digest: len(self.invoice)}

    def test_unrelated_file_is_never_opened(self):
        (self.root / 'different.pdf').write_bytes(b'unrelated')
        with patch.object(checks, 'read_hash', side_effect=AssertionError('unexpected read')):
            self.assertEqual(checks.verify_candidates(self.root, self.sizes, {}), [])

    def test_matching_and_nonmatching_same_size_files(self):
        (self.root / 'matching.pdf').write_bytes(self.invoice)
        (self.root / 'different.pdf').write_bytes(b'x' * len(self.invoice))
        self.assertEqual(checks.verify_candidates(self.root, self.sizes, {}), ['matching.pdf'])

    def test_unreadable_candidate_remains_blocking(self):
        (self.root / 'unreadable.pdf').write_bytes(self.invoice)
        with patch.object(checks, 'read_hash', side_effect=OSError('file access failure')):
            with self.assertRaisesRegex(checks.DuplicateCheckIncomplete, 'unreadable.pdf'):
                checks.verify_candidates(self.root, self.sizes, {})

    def test_synology_recall_flag_needs_no_visible_reparse_tag(self):
        from types import SimpleNamespace
        entry = SimpleNamespace(st_file_attributes=0x400020, st_reparse_tag=0)
        self.assertTrue(checks.online_only(entry))

    def test_peer_hint_missing_locally_remains_blocking(self):
        with self.assertRaisesRegex(checks.DuplicateCheckIncomplete, 'remote.pdf'):
            checks.verify_candidates(self.root, self.sizes, {'remote.pdf': {self.digest}})

    def test_partial_directory_listing_remains_blocking(self):
        with patch.object(checks, 'files_in', return_value=([], ['access denied'])):
            with self.assertRaises(checks.DuplicateCheckIncomplete):
                checks.verify_candidates(self.root, self.sizes, {})


if __name__ == '__main__':
    unittest.main()
