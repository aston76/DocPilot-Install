import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import docpilot_support as mod
from support_schema import validate_report


class SmartReports(unittest.TestCase):
    def test_precise_bits_with_unchanged_archive_reference_code(self):
        for example, bits in (
            ('Client-Masque.pdf: [WinError 53] Network path not found', '02'),
            ('Client-Masque.pdf: [WinError 67] Network share not found', '02'),
            ('Client-Masque.pdf: [WinError 1326] Logon failure', '04'),
            ('Client-Masque.pdf: [WinError 121] Semaphore timeout', '10'),
            ('Client-Masque.pdf: Fichier uniquement en ligne : rendez-le disponible hors connexion pour le vérifier.', '08'),
            ('Faux [WinError 53].pdf: [WinError 2] File not found', '00'),
        ):
            with self.subTest(example=example):
                result = mod.beta30_archive_diagnostic(
                    lambda: Path('.'), {'scan_errors': 1, 'scan_error_examples': [example]}, 'archive_incomplete')
                self.assertEqual(result, {'count': 1, 'site': 'd30' + bits + '0000000'})

    def test_known_causes_accumulate_without_leaking_input(self):
        result = mod.beta30_archive_diagnostic(
            lambda: Path('.'), {'scan_error_examples': [
                'Secret.pdf: [WinError 64] Network name is no longer available',
                'Secret.pdf: [WinError 10060] timed out',
                'Secret.pdf: [WinError 5] Access is denied',
            ]}, 'archive_incomplete')
        self.assertEqual(result, {'site': 'd30160000000'})

    def test_local_middleware_report_lifecycle(self):
        with TemporaryDirectory() as d, patch.dict(os.environ, DOCPILOT_SUPPORT_URL='disabled'):
            app = FastAPI()
            workspace = {'state': 'missing', 'ready': False, 'message': r'private \nas\finance\Alice.pdf'}
            @app.get('/api/v1/workspace')
            def archive():
                return workspace
            @app.post('/api/v1/workspace/select')
            def select():
                raise HTTPException(423, {'code': 'workspace_invalid', 'message': 'Dossier de travail incorrect ou inaccessible. Secret.pdf'})
            mod.install(app)
            j = app.state.docpilot_support
            j.folder = lambda: Path(d)
            j.version = lambda: 'v0.1.0-beta.32'
            with TestClient(app) as c:
                a = c.get('/api/v1/workspace')
                self.assertIn('x-docpilot-support-reference', a.headers)
                self.assertEqual(a.json(), workspace)
                workspace['state'] = 'checking'
                self.assertNotIn('x-docpilot-support-event', c.get('/api/v1/workspace').headers)
                workspace['state'] = 'missing'
                b = c.get('/api/v1/workspace')
                self.assertEqual(a.headers['x-docpilot-support-event'], b.headers['x-docpilot-support-event'])
                workspace.update(state='ready', ready=True)
                self.assertNotIn('x-docpilot-support-event', c.get('/api/v1/workspace').headers)
                self.assertEqual(c.post('/api/v1/workspace/select').status_code, 423)
            with j.db() as db:
                reports = [json.loads(r[0]) for r in db.execute('SELECT payload FROM events ORDER BY id')]
            self.assertEqual(len(reports), 2)
            self.assertEqual([(r['code'],r['site']) for r in reports],
                             [('archive_unreadable', 'd30020000000'), ('http_error', 'd30020000000')])
            for report in reports:
                self.assertTrue(validate_report(report))
                self.assertNotRegex(json.dumps(report), 'Alice|Secret|finance|private')

    def test_exception_signals_only_known_windows_codes(self):
        class WindowsFailure(OSError):
            def __init__(self, code):
                super().__init__('private path and name.pdf')
                self.winerror = code
        for n, code in [(53,'network_error'), (67,'network_error'), (121,'timeout_10060'),
                        (1326,'permission_denied'), (2,'internal_error')]:
            with self.subTest(winerror=n):
                self.assertEqual(mod.exception_fields(WindowsFailure(n)), {'code': code})

if __name__ == '__main__':
    unittest.main()
