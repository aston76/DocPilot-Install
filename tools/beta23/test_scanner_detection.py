import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

import docpilot_escl as escl
import docpilot_scanner as scanner


PIN = 'a' * 64
HOST = 'kyocera.example.local'
ENDPOINT = f'https://{HOST}:443/eSCL'
OLD = '192.168.40.5'
NEW = '192.168.40.10'
OTHER = '192.168.40.11'
OLD_ID = escl.connection_id(ENDPOINT, OLD)
NEW_ID = escl.connection_id(ENDPOINT, NEW)
CONTAINER = 'bf7c5432-3707-47ab-a446-d59babf23fda'


def inventory(*addresses):
    return escl.parse_inventory([
        {'endpoint': f'https://{address}:443/eSCL', 'name': 'Kyocera',
         'instance': 'SWD\\Escl\\KYOCERA', 'container': CONTAINER}
        for address in addresses
    ])


def fixture_scanner(endpoint, address, certificate, fingerprint):
    unit = Mock()
    unit.host = HOST
    unit.path = '/eSCL'
    unit.port = escl.urlsplit(endpoint).port or 443
    unit.address = address
    unit.fingerprint = fingerprint
    return unit


class ScannerDetection(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.record = {'endpoint': ENDPOINT, 'address': OLD, 'sha256': PIN, 'name': 'Kyocera'}
        escl.save_records(self.folder, [self.record])
        self.mock_changes = [
            patch.object(escl, 'Scanner', side_effect=fixture_scanner),
            patch.object(escl, 'dns_candidates', return_value=[]),
            patch.object(scanner, 'data_dir', return_value=self.folder),
        ]
        for change in self.mock_changes:
            change.start()
            self.addCleanup(change.stop)

    def test_legacy_approval_moves_to_one_verified_address_and_keeps_preference(self):
        scanner.remember(OLD_ID)
        with patch.object(escl, 'discovery', return_value=(inventory(OLD, NEW, OTHER), True)) as discover, \
             patch.object(escl, 'verifies_pin', side_effect=lambda _, addr, port: addr == NEW) as verify:
            items, ok = escl.devices(self.folder, OLD_ID, refresh=True)
        self.assertTrue(ok)
        discover.assert_called_once_with(True)
        self.assertEqual(verify.call_count, 3)
        saved, = escl.saved_records(self.folder)
        self.assertEqual((saved['id'], saved['address'], saved['sha256']), (OLD_ID, NEW, PIN))
        self.assertEqual(saved['container'], CONTAINER)
        self.assertEqual(scanner.preference()['default_device_id'], OLD_ID)
        selected = next(item for item in items if item['id'] == OLD_ID)
        self.assertTrue(selected['detected'])
        self.assertEqual(selected['address'], NEW + ':443')
        self.assertNotIn(NEW_ID, [item['id'] for item in items])

    def test_absent_advertisement_keeps_a_reachable_pinned_scanner_selectable(self):
        with patch.object(escl, 'discovery', return_value=({}, True)), \
             patch.object(escl, 'verifies_pin', return_value=True):
            items, ok = escl.devices(self.folder, OLD_ID)
        selected, = items
        self.assertTrue(selected['detected'])
        self.assertIsNone(selected['available'])
        self.assertEqual(escl.saved_records(self.folder), [self.record])

    def test_ambiguous_or_unverified_candidates_do_not_move_the_saved_device(self):
        for accepted in (set(), {NEW, OTHER}):
            with self.subTest(accepted=accepted), \
                 patch.object(escl, 'discovery', return_value=(inventory(NEW, OTHER), True)), \
                 patch.object(escl, 'verifies_pin', side_effect=lambda _, addr, port: addr in accepted):
                items, _ = escl.devices(self.folder, OLD_ID)
                saved = next(item for item in items if item['id'] == OLD_ID)
                self.assertFalse(saved['detected'])
                self.assertFalse(saved['available'])
                self.assertTrue(all(not item['approved'] for item in items if item['id'] != OLD_ID))
                self.assertEqual(escl.saved_records(self.folder), [self.record])

    def test_discovery_failure_keeps_saved_identity_and_reported_state_unknown(self):
        with patch.object(escl, 'discovery', return_value=(inventory(OLD), False)), \
             patch.object(escl, 'verifies_pin', return_value=False):
            items, ok = escl.devices(self.folder, OLD_ID)
        self.assertFalse(ok)
        self.assertIsNone(items[0]['detected'])
        self.assertEqual(items[0]['id'], OLD_ID)

    def test_forced_discovery_bypasses_cache_and_parses_invalid_rows_individually(self):
        rows = [{'endpoint': 'https://8.8.8.8/eSCL'}, {}, {'endpoint': f'https://{NEW}/eSCL', 'name': 'Kyocera'}]
        with patch.object(escl, '_discovered', {}), patch.object(escl, '_discovery_ok', True), \
             patch.object(escl, '_discover_until', float('inf')), patch.object(escl, 'powershell', return_value=rows) as powershell:
            self.assertEqual(escl.discovery(), ({}, True))
            powershell.assert_not_called()
            found, ok = escl.discovery(refresh=True)
        self.assertTrue(ok)
        self.assertEqual(list(found), [NEW_ID])
        powershell.assert_called_once_with(escl._DISCOVERY, timeout=8)

    def test_rebind_uses_already_approved_dns_name_if_windows_has_no_new_address(self):
        with patch.object(escl, 'discovery', return_value=(inventory(OLD), True)), \
             patch.object(escl, 'verifies_pin', side_effect=lambda _, addr, port: addr == NEW), \
             patch.object(escl, 'dns_candidates', return_value=[dict(self.record, address=NEW)]):
            items, _ = escl.devices(self.folder, OLD_ID)
        self.assertEqual(items[0]['address'], NEW + ':443')
        self.assertEqual(escl.saved_records(self.folder)[0]['sha256'], PIN)

    def test_failure_after_job_submission_never_replays_a_scan(self):
        stored = escl.connections(self.folder)
        unit = stored[OLD_ID]['scanner']
        unit.scan.side_effect = TimeoutError('[WinError 10060]')
        with patch.object(escl, 'connections', return_value=stored), \
             patch.object(escl, 'devices') as detect, self.assertRaisesRegex(ValueError, 'actualisez'):
            escl.acquire('scan', self.folder, OLD_ID, self.folder)
        unit.scan.assert_called_once_with(self.folder)
        detect.assert_not_called()

    def test_user_scan_can_reconnect_only_before_job_submission(self):
        stored = escl.connections(self.folder)
        original = stored[OLD_ID]['scanner']
        original.scan.side_effect = escl.PreflightUnavailable()
        replacement = Mock()
        output = self.folder/'received.tmp'
        output.write_bytes(b'fixture')
        replacement.scan.return_value = {'output': str(output)}
        after = {OLD_ID: dict(stored[OLD_ID], address=NEW, scanner=replacement)}
        with patch.object(escl, 'connections', side_effect=[stored, after]), \
             patch.object(escl, 'devices') as detect:
            self.assertEqual(escl.acquire('scan', self.folder, OLD_ID, self.folder), {'pdf': True})
        detect.assert_called_once_with(self.folder, OLD_ID, refresh=True)
        replacement.scan.assert_called_once_with(self.folder)
        self.assertEqual((self.folder/'page.pdf').read_bytes(), b'fixture')

    def test_windows_default_printer_does_not_choose_a_scanner(self):
        rows = [{'id': 'scan-a', 'name': 'Kyocera', 'windows_default': True},
                {'id': 'scan-b', 'name': 'Kyocera'}]
        items, selected = scanner.normalize_devices(rows)
        self.assertIsNone(selected)
        self.assertEqual(len({item['label'] for item in items}), 2)
        scanner.remember('scan-a')
        items, selected = scanner.normalize_devices(rows[1:])
        self.assertEqual(selected, 'scan-a')
        self.assertFalse(items[0]['detected'])
        self.assertEqual(items[0]['id'], 'scan-a')

    def test_corrupted_preference_does_not_break_discovery(self):
        (self.folder/'preferences.json').write_text('{"default_device_id": []}', encoding='utf-8')
        items, selected = scanner.normalize_devices([{'id': 'scan-a', 'name': 'Kyocera'}])
        self.assertEqual(selected, 'scan-a')
        self.assertEqual(items[0]['id'], 'scan-a')
        with patch.object(escl, 'discovery', return_value=({}, True)):
            self.assertTrue(escl.devices(self.folder, preferred=[])[1])

    def test_refresh_and_certificate_routes_use_current_contract(self):
        app = FastAPI()
        scanner.install(app)
        client = TestClient(app)
        with patch.object(scanner, 'devices', return_value={'devices': []}) as devices, \
             patch.object(escl, 'certificate_challenge', return_value={'sha256': PIN}) as certificate:
            self.assertEqual(client.get('/api/v1/scanner/devices?refresh=true').status_code, 200)
            self.assertEqual(client.post('/api/v1/scanner/escl', json={'action': 'certificate', 'device': OLD_ID}).status_code, 200)
            self.assertEqual(client.get('/api/v1/scanner/devices?refresh=true', headers={'sec-fetch-site': 'cross-site'}).status_code, 403)
        devices.assert_called_once_with(True)
        certificate.assert_called_once_with(self.folder, OLD_ID)


if __name__ == '__main__':
    unittest.main(verbosity=2)
