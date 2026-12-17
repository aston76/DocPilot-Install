"""Assemble the local Windows build from the pinned, tested beta 48 baseline."""
import hashlib
import marshal
from pathlib import Path
import struct
import sys
import zlib

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / 'simple' / 'DocPilot.exe'
EXPECTED = '8e4fb4e389dc80d290050ba6bdb39869f111c6ef23f3895dab203a7c3d1ba4ba'
sys.path.insert(0, str(HERE.parent / '../tools'))
from build_beta37 import windows


def source(name):
    return (HERE / name).read_text(encoding='utf-8-sig') + '\n'


def entries(pyz):
    return marshal.loads(pyz[struct.unpack_from('!i', pyz, 8)[0]:])


def build():
    original = BASE.read_bytes()
    if sys.version_info[:2] != (3, 12) or hashlib.sha256(original).hexdigest() != EXPECTED:
        raise RuntimeError('Python 3.12 et la base locale contrôlée sont requis.')
    extra = {
        'document_checks': source('lecture/lecture.py') + source('manual.py') + source('preview_backend.py'),
        'docpilot_auto_engine': source('classement/auto_guard.py'),
        'docpilot_archive_recovery': source('classement/drive.py'),
        'app.main': ('import document_checks as _checks_local\n_checks_local.install_manual(app)\n'
                     '_checks_local.install_page_preview(app)\n')
    }
    hashes = {}

    def patch(pyz):
        out, toc = bytearray(pyz[:12]), []
        for name, (kind, start, size) in entries(pyz):
            payload = pyz[start:start + size]
            if name in extra:
                src = 'import marshal\nexec(marshal.loads(' + repr(zlib.decompress(payload)) + '),globals())\n'
                payload = zlib.compress(marshal.dumps(compile(src + extra[name], name + '.py', 'exec')))
            toc.append((name, (kind, len(out), len(payload))))
            hashes[name] = (kind, hashlib.sha256(payload).digest())
            out.extend(payload)
        assert extra.keys() <= hashes.keys()
        struct.pack_into('!i', out, 8, len(out))
        return bytes(out) + marshal.dumps(toc)

    def check(pyz):
        assert hashes == {name: (kind, hashlib.sha256(pyz[start:start + n]).digest())
                          for name, (kind, start, n) in entries(pyz)}
        return pyz

    windows.patch_modules = patch
    result = windows.patch_exe(original)
    windows.patch_modules = check
    windows.patch_exe(result)
    (HERE / 'DocPilot.exe').write_bytes(result)
    print('Modules vérifiés', len(hashes), 'SHA256', hashlib.sha256(result).hexdigest())


if __name__ == '__main__':
    build()
