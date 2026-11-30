"""Build a Windows candidate from the verified beta.22 distribution."""

import argparse
import hashlib
import json
import marshal
import struct
import sys
import zipfile
import zlib
from pathlib import Path, PurePosixPath


TOOLS = Path(__file__).resolve().parent
TAG = 'v0.1.0-beta.23'
BASE_SHA = 'f33e75d00715388433adc58cdb5e2c66fad0dc08fffb6057e9a06d42038befff'
COOKIE = struct.Struct('!8sIIII64s')
ENTRY = struct.Struct('!iIIIBc')
MAGIC = b'MEI\x0c\x0b\x0a\x0b\x0e'
ASSET = 'web/assets/index-CEFd-v_U.js'
DEVICE_MODULES = ('docpilot_escl', 'docpilot_scanner', 'docpilot_printers')
PRIVATE_FILES = {
    'archive-catalogue.json', 'archive-companies.json', 'docpilot.db',
    'escl-connections.json', 'preferences.json', 'printer-preferences.json',
    'profile.sql', 'root-path.txt',
}


def file_sha(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def scanner_component(version):
    return (TOOLS / version / 'scanner_ui.js').read_text(encoding='utf-8').replace(
        'export function ScannerPanel', 'function ScannerPanel', 1,
    ).strip()


def rewrite_pyz(pyz):
    offset = struct.unpack('!i', pyz[8:12])[0]
    modules = dict(marshal.loads(pyz[offset:]))
    previous = {'docpilot_escl', 'docpilot_scanner', 'docpilot_update'}
    if not previous <= modules.keys() or 'docpilot_printers' in modules:
        raise ValueError('Le contenu du runtime ne correspond pas à la beta.22.')

    output = bytearray(pyz[:12])
    index = []

    def add(name, kind, blob):
        index.append((name, (kind, len(output), len(blob))))
        output.extend(blob)

    for name, (kind, start, size) in modules.items():
        blob = pyz[start:start + size]
        if name == 'docpilot_update':
            source = (
                'import marshal as _device_update_marshal\n'
                f'exec(_device_update_marshal.loads({zlib.decompress(blob)!r}), globals())\n'
                f'VERSION = {TAG!r}\n_state.update(current=VERSION)\n'
            )
            blob = zlib.compress(marshal.dumps(compile(source, name + '.py', 'exec')), 6)
        if name not in DEVICE_MODULES:
            add(name, kind, blob)

    for name in DEVICE_MODULES:
        source_path = TOOLS / 'beta23' / (name + '.py')
        source = source_path.read_text(encoding='utf-8-sig')
        add(name, 0, zlib.compress(marshal.dumps(compile(source, source_path.name, 'exec')), 6))

    output[8:12] = struct.pack('!i', len(output))
    output.extend(marshal.dumps(index))
    return bytes(output)


def rewrite_executable(executable):
    cookie_at = executable.rindex(MAGIC)
    magic, size, offset, length, version, library = COOKIE.unpack_from(executable, cookie_at)
    if version != 312 or sys.version_info[:2] != (3, 12):
        raise ValueError('Le runtime et le compilateur doivent utiliser Python 3.12.')

    start = cookie_at + COOKIE.size - size
    pos = start + offset
    end = pos + length
    payload, toc = bytearray(), bytearray()
    pyz_count = 0
    while pos < end:
        row_size, at, packed, raw, compressed, kind = ENTRY.unpack_from(executable, pos)
        name = executable[pos + ENTRY.size:pos + row_size]
        blob = executable[start + at:start + at + packed]
        if kind == b'z':
            pyz_count += 1
            pyz = rewrite_pyz(zlib.decompress(blob) if compressed else blob)
            raw = len(pyz)
            blob = zlib.compress(pyz) if compressed else pyz

        toc.extend(ENTRY.pack(row_size, len(payload), len(blob), raw, compressed, kind))
        toc.extend(name)
        payload.extend(blob)
        pos += row_size

    if pos != end or pyz_count != 1:
        raise ValueError('Archive embarquée invalide.')

    cookie = COOKIE.pack(magic, len(payload) + len(toc) + COOKIE.size,
                         len(payload), len(toc), version, library)
    return executable[:start] + payload + toc + cookie + executable[cookie_at + COOKIE.size:]


def build(base_path, destination):
    if file_sha(base_path) != BASE_SHA:
        raise ValueError('Empreinte du ZIP beta.22 incorrecte.')
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / 'DocPilot-Windows-portable.zip'
    temporary = target.with_suffix('.zip.part')
    if target.resolve() == base_path.resolve() or temporary.resolve() == base_path.resolve():
        raise ValueError('Le ZIP source doit être dans un autre dossier.')

    try:
        with zipfile.ZipFile(base_path) as base:
            old = scanner_component('beta22')
            frontend = base.read(ASSET).decode('utf-8').replace('\r\n', '\n')
            if frontend.count(old) != 1:
                raise ValueError('Panneau scanner beta.22 introuvable dans la distribution.')
            replace = {
                'DocPilot.exe': rewrite_executable(base.read('DocPilot.exe')),
                'version.json': (json.dumps({'version': TAG}) + '\n').encode(),
                ASSET: frontend.replace(old, scanner_component('beta23'), 1).encode(),
            }
            with zipfile.ZipFile(temporary, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as output:
                for member in base.infolist():
                    if member.filename in replace:
                        output.writestr(member, replace[member.filename])
                    elif (PurePosixPath(member.filename).name in PRIVATE_FILES
                          or member.filename.endswith(('.der', '.dpapi', '.log'))
                          or member.filename.startswith('scanner/certificates/')):
                        raise ValueError(f'Fichier local dans le ZIP source : {member.filename}')
                    else:
                        output.writestr(member, base.read(member))
        with zipfile.ZipFile(temporary) as result:
            if result.testzip() is not None:
                raise ValueError('ZIP candidat illisible.')
        sha = file_sha(temporary)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)

    (destination / (target.name + '.sha256')).write_text(f'{sha}  {target.name}\n', encoding='ascii')
    print(json.dumps({'tag': TAG, 'sha256': sha, 'bytes': target.stat().st_size}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path, help='ZIP Windows officiel beta.22')
    parser.add_argument('output', type=Path, help='Dossier du paquet candidat')
    args = parser.parse_args()
    build(args.base, args.output)
