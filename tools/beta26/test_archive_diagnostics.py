import hashlib
import os
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import sys
import tempfile
import time
from types import ModuleType, SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(1, str(TOOLS / 'beta20'))
sys.path.insert(2, str(TOOLS / 'update-support'))
import docpilot_startup_sha as sha


def wait(client, url):
    for _ in range(100):
        state = client.get(url).json()
        if not state['running']:
            return state
        time.sleep(.02)
    raise AssertionError('Archive verification did not finish')


with tempfile.TemporaryDirectory() as folder:
    os.environ['LOCALAPPDATA'] = folder
    roots = {key: Path(folder) / key / 'archive' for key in ('First', 'Second')}
    for root in roots.values():
        (root / 'Factures').mkdir(parents=True)
    existing = roots['Second'] / 'Factures' / 'existing.pdf'
    existing.write_bytes(b'the same invoice')
    digest = hashlib.sha256(existing.read_bytes()).hexdigest()
    for number in range(9):
        (roots['Second'] / 'Factures' / f'locked-{number}.pdf').write_bytes(b'another invoice')

    selected = ContextVar('selected_archive', default='First')
    catalogue = lambda: {'root': str(roots[selected.get()]), 'company': selected.get()}
    documents = ModuleType('app.api.documents')
    documents.Document = object()
    documents.get_session = lambda: SimpleNamespace(
        get=lambda model, key: {1: 'First', 2: 'Second'}.get(key),
    )
    documents._archive = SimpleNamespace(catalogue=catalogue)
    documents._filing_root = lambda session: roots[selected.get()]
    documents._mark_filed = lambda *args: None

    @contextmanager
    def company_context(session, company):
        token = selected.set(company)
        try:
            yield
        finally:
            selected.reset(token)

    documents._company_context = company_context
    app_module, api_module = ModuleType('app'), ModuleType('app.api')
    app_module.api = api_module
    api_module.documents = documents
    duplicates = ModuleType('docpilot_duplicates')
    workspace = SimpleNamespace(
        _state={'ready': True}, apply_root=lambda: None, check=lambda: {},
        identity=lambda root, company: Path(root) == roots[company],
        bounded=lambda operation, seconds=2: operation(),
    )
    sys.modules.update({
        'app': app_module, 'app.api': api_module, 'app.api.documents': documents,
        'docpilot_duplicates': duplicates, 'docpilot_workspace': workspace,
        'docpilot_update': SimpleNamespace(_state={'status': 'current'}),
    })
    sha.refresh_catalogue = lambda *args, **kwargs: None
    sha.watch_archive = lambda root: None

    read_hash = sha.read_hash
    locks = True

    def read_with_locks(path, before):
        if locks and path.name.startswith('locked-'):
            raise PermissionError('Accès de lecture refusé pour le test')
        return read_hash(path, before)

    sha.read_hash = read_with_locks
    app = FastAPI()
    sha.install(app)
    client = TestClient(app)
    first_url = '/api/v1/documents/1/archive-verification'
    second_url = '/api/v1/documents/2/archive-verification'
    assert client.get('/api/v1/documents/999/archive-verification').status_code == 404
    assert client.post(second_url, headers={'origin': 'https://invalid.example'}).status_code == 403
    assert client.post(first_url).status_code == 200
    assert wait(client, first_url)['verification_complete']
    assert client.post(second_url).status_code == 200
    partial = wait(client, second_url)
    assert partial['phase'] == 'partial' and not partial['verification_complete']
    assert partial['scan_errors'] == len(partial['scan_error_examples']) == 9
    assert all('locked-' in reason and 'refusé' in reason for reason in partial['scan_error_examples'])
    assert wait(client, first_url)['scan_errors'] == 0
    with company_context(None, 'Second'):
        evidence = duplicates.lookup(digest)
        assert evidence['matches'] == ['Factures/existing.pdf'] and not evidence['verification_complete']
        assert evidence['scan_errors'] == 9

    locks = False
    assert client.post(second_url).status_code == 200
    complete = wait(client, second_url)
    assert complete['verification_complete'] and complete['scan_errors'] == 0
    with company_context(None, 'Second'):
        assert duplicates.lookup(digest)['matches'] == ['Factures/existing.pdf']

print('PASS: nine archive errors, distinct per-document archives, scoped retry, and duplicate matching before and after recovery.')
