"""Build the filing correction from the official Windows beta.23 package."""

import argparse
import json
import marshal
import struct
import sys
import zipfile
import zlib
from pathlib import Path, PurePosixPath

from beta24.patch_detail import patch_detail
from build_beta23 import ASSET, COOKIE, ENTRY, MAGIC, PRIVATE_FILES, file_sha


TAG = 'v0.1.0-beta.24'
BASE_SHA = 'dc587d977aedca2eba126810652067fc1813390e9ef515fa1479250c8369849b'


def update_runtime(pyz):
    index = struct.unpack_from('!i', pyz, 8)[0]
    modules = marshal.loads(pyz[index:])
    if sum(name == 'docpilot_update' for name, _ in modules) != 1:
        raise ValueError('Module de mise à jour beta.23 introuvable.')

    data = bytearray(pyz[:12])
    entries = []
    for name, (kind, start, size) in modules:
        blob = pyz[start:start + size]
        if name == 'docpilot_update':
            source = (
                'import marshal as _filing_update_marshal\n'
                f'exec(_filing_update_marshal.loads({zlib.decompress(blob)!r}), globals())\n'
                f'VERSION = {TAG!r}\n_state.update(current=VERSION)\n'
            )
            blob = zlib.compress(marshal.dumps(compile(source, name + '.py', 'exec')), 6)
        entries.append((name, (kind, len(data), len(blob))))
        data.extend(blob)
    struct.pack_into('!i', data, 8, len(data))
    data.extend(marshal.dumps(entries))
    return bytes(data)


def rewrite_executable(executable):
    cookie_at = executable.rindex(MAGIC)
    magic, size, offset, length, version, library = COOKIE.unpack_from(executable, cookie_at)
    if sys.version_info[:2] != (3, 12) or version != 312:
        raise ValueError('Python 3.12 est nécessaire pour le runtime Windows.')

    start = cookie_at + COOKIE.size - size
    pos, end = start + offset, start + offset + length
    payload, toc = bytearray(), bytearray()
    patched = 0
    while pos < end:
        row_size, at, packed, raw, compressed, kind = ENTRY.unpack_from(executable, pos)
        name = executable[pos + ENTRY.size:pos + row_size]
        blob = executable[start + at:start + at + packed]
        if kind == b'z':
            pyz = update_runtime(zlib.decompress(blob) if compressed else blob)
            raw = len(pyz)
            blob = zlib.compress(pyz) if compressed else pyz
            patched += 1
        toc.extend(ENTRY.pack(row_size, len(payload), len(blob), raw, compressed, kind))
        toc.extend(name)
        payload.extend(blob)
        pos += row_size
    if pos != end or patched != 1:
        raise ValueError('Archive embarquée beta.23 inattendue.')

    cookie = COOKIE.pack(magic, len(payload) + len(toc) + COOKIE.size,
                         len(payload), len(toc), version, library)
    return executable[:start] + payload + toc + cookie + executable[cookie_at + COOKIE.size:]


def build(base_path, destination):
    if file_sha(base_path) != BASE_SHA:
        raise ValueError('Empreinte du ZIP beta.23 incorrecte.')
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / 'DocPilot-Windows-portable.zip'
    staging = target.with_suffix('.zip.part')
    if base_path.resolve() in (target.resolve(), staging.resolve()):
        raise ValueError('Le ZIP source doit être dans un autre dossier.')

    try:
        with zipfile.ZipFile(base_path) as base:
            frontend = base.read(ASSET).decode('utf-8').replace('\r\n', '\n')
            replacements = {
                'DocPilot.exe': rewrite_executable(base.read('DocPilot.exe')),
                'version.json': (json.dumps({'version': TAG}) + '\n').encode(),
                ASSET: patch_detail(frontend).encode(),
            }
            with zipfile.ZipFile(staging, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as output:
                for member in base.infolist():
                    if (PurePosixPath(member.filename).name in PRIVATE_FILES
                            or member.filename.endswith(('.der', '.dpapi', '.log'))
                            or member.filename.startswith('scanner/certificates/')):
                        raise ValueError(f'Fichier local détecté dans le ZIP source : {member.filename}')
                    blob = replacements.get(member.filename)
                    output.writestr(member, base.read(member) if blob is None else blob)
        with zipfile.ZipFile(staging) as result:
            if result.testzip() is not None:
                raise ValueError('ZIP candidat illisible.')
        sha = file_sha(staging)
        staging.replace(target)
    finally:
        staging.unlink(missing_ok=True)

    (destination / (target.name + '.sha256')).write_text(f'{sha}  {target.name}\n', encoding='ascii')
    print(json.dumps({'tag': TAG, 'sha256': sha, 'bytes': target.stat().st_size}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path, help='ZIP Windows officiel beta.23')
    parser.add_argument('output', type=Path, help='Dossier du paquet candidat')
    args = parser.parse_args()
    build(args.base, args.output)
