"""Build Windows beta.27 using the checksum-verified beta.26 distribution."""

import argparse
import json
import marshal
from pathlib import Path, PurePosixPath
import struct
import sys
import zipfile
import zlib

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from beta27.patch_filing_archive import patch_filing_archive
from build_beta23 import COOKIE, ENTRY, MAGIC, PRIVATE_FILES, file_sha

TAG = 'v0.1.0-beta.27'
BASE_SHA = '206ab0b114b2e625b02a801ba7efaff945a48af4f24d6d1707af3b16873075ad'
OLD_ASSET = 'index-CEFd-v_U.archive-beta26.js'
NEW_ASSET = 'index-CEFd-v_U.filing-beta27.js'
PATCHED_MODULES = {'docpilot_startup_sha', 'docpilot_inline_filing'}


def rewrite_pyz(pyz):
    index = struct.unpack_from('!i', pyz, 8)[0]
    entries = marshal.loads(pyz[index:])
    data = bytearray(pyz[:12])
    verified = []
    changes = set()
    for name, (kind, start, size) in entries:
        blob = pyz[start:start + size]
        if name in PATCHED_MODULES:
            source = (HERE / (name + '.py')).read_text(encoding='utf-8')
            blob = zlib.compress(marshal.dumps(compile(source, name + '.py', 'exec')), 6)
            changes.add(name)
        elif name == 'docpilot_update':
            source = (
                'import marshal as _filing_update_marshal\n'
                f'exec(_filing_update_marshal.loads({zlib.decompress(blob)!r}), globals())\n'
                f'VERSION = {TAG!r}\n_state.update(current=VERSION)\n'
            )
            blob = zlib.compress(marshal.dumps(compile(source, name + '.py', 'exec')), 6)
            changes.add(name)
        verified.append((name, (kind, len(data), len(blob))))
        data.extend(blob)
    if changes != PATCHED_MODULES | {'docpilot_update'}:
        raise ValueError('Modules attendus absents du paquet beta.26.')
    struct.pack_into('!i', data, 8, len(data))
    data.extend(marshal.dumps(verified))
    return bytes(data)


def rewrite_executable(exe):
    cookie_at = exe.rindex(MAGIC)
    magic, size, offset, length, version, library = COOKIE.unpack_from(exe, cookie_at)
    if sys.version_info[:2] != (3, 12) or version != 312:
        raise ValueError('Python 3.12 est nécessaire pour modifier le runtime Windows.')
    start = cookie_at + COOKIE.size - size
    pos, end = start + offset, start + offset + length
    payload, toc = bytearray(), bytearray()
    patched = 0
    while pos < end:
        row_size, at, packed, raw, compressed, kind = ENTRY.unpack_from(exe, pos)
        name = exe[pos + ENTRY.size:pos + row_size]
        blob = exe[start + at:start + at + packed]
        if kind == b'z':
            pyz = rewrite_pyz(zlib.decompress(blob) if compressed else blob)
            raw = len(pyz)
            blob = zlib.compress(pyz) if compressed else pyz
            patched += 1
        toc.extend(ENTRY.pack(row_size, len(payload), len(blob), raw, compressed, kind))
        toc.extend(name)
        payload.extend(blob)
        pos += row_size
    if pos != end or patched != 1:
        raise ValueError('Archive embarquée beta.26 inattendue.')
    cookie = COOKIE.pack(magic, len(payload) + len(toc) + COOKIE.size,
                         len(payload), len(toc), version, library)
    return exe[:start] + payload + toc + cookie + exe[cookie_at + COOKIE.size:]


def build(base_path, output):
    if file_sha(base_path) != BASE_SHA:
        raise ValueError('Empreinte du ZIP beta.26 incorrecte.')
    output.mkdir(parents=True, exist_ok=True)
    target = output / 'DocPilot-Windows-portable.zip'
    temporary = target.with_suffix('.zip.pending')
    if base_path.resolve() in (target.resolve(), temporary.resolve()):
        raise ValueError('Le ZIP source doit être en dehors du dossier de sortie.')
    try:
        with zipfile.ZipFile(base_path) as base:
            index = base.read('web/index.html')
            old_ref = ('/assets/' + OLD_ASSET).encode()
            if index.count(old_ref) != 1:
                raise ValueError('Le panneau actif de la beta.26 est introuvable.')
            bundle = base.read('web/assets/' + OLD_ASSET).decode('utf-8').replace('\r\n', '\n')
            new_bundle = patch_filing_archive(bundle).encode()
            replacements = {
                'DocPilot.exe': rewrite_executable(base.read('DocPilot.exe')),
                'version.json': (json.dumps({'version': TAG}) + '\n').encode(),
                'web/index.html': index.replace(old_ref, ('/assets/' + NEW_ASSET).encode(), 1),
            }
            with zipfile.ZipFile(temporary, 'w', zipfile.ZIP_DEFLATED, compresslevel=3) as output_zip:
                for member in base.infolist():
                    name = member.filename
                    if (PurePosixPath(name).name in PRIVATE_FILES or name.endswith(('.der', '.dpapi', '.log'))
                            or name.startswith('scanner/certificates/')):
                        raise ValueError(f'Fichier local présent dans le ZIP source : {name}')
                    output_zip.writestr(member, replacements[name] if name in replacements else base.read(member))
                original_asset = base.getinfo('web/assets/' + OLD_ASSET)
                new_asset = zipfile.ZipInfo('web/assets/' + NEW_ASSET, original_asset.date_time)
                new_asset.external_attr = original_asset.external_attr
                output_zip.writestr(new_asset, new_bundle, zipfile.ZIP_DEFLATED, compresslevel=3)
        with zipfile.ZipFile(temporary) as result:
            if result.testzip() is not None:
                raise ValueError('ZIP candidat illisible.')
        digest = file_sha(temporary)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    (output / (target.name + '.sha256')).write_text(f'{digest}  {target.name}\n', encoding='ascii')
    (output / NEW_ASSET).write_bytes(new_bundle)
    print(json.dumps({'tag': TAG, 'sha256': digest, 'bytes': target.stat().st_size}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    build(args.base, args.output)
