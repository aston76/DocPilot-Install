"""Build the beta 35 Windows package from the verified beta 34 release."""
import argparse
from copy import copy
import json
import marshal
from pathlib import Path, PurePosixPath
import struct
import sys
import zipfile
import zlib

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from beta28.fast_update import build_delta
from build_beta23 import COOKIE, ENTRY, MAGIC, PRIVATE_FILES, file_sha
import subprocess


def patch_filing_ui(source):
    return subprocess.run(["node", str(HERE / "patch_ui.cjs")], input=source.encode("utf-8"),
                          stdout=subprocess.PIPE, check=True).stdout.decode("utf-8")

BASE_TAG = "v0.1.0-beta.34"
BASE_SHA = "1cb9accbb2765cf63736919301402c4bf0f3951619a2b11586495a8d95383535"
TAG = "v0.1.0-beta.35"
OLD_ASSET = "index-CEFd-v_U.support-beta34.js"
NEW_ASSET = "index-CEFd-v_U.support-beta35.js"


def patch_modules(pyz):
    index = struct.unpack_from("!i", pyz, 8)[0]
    entries = marshal.loads(pyz[index:])
    output = bytearray(pyz[:12])
    updated = []
    changed = set()
    for name, (kind, start, size) in entries:
        blob = pyz[start:start + size]
        if name == "docpilot_update":
            code = marshal.loads(zlib.decompress(blob))
            if code.co_consts.count(BASE_TAG) != 1:
                raise ValueError("Version beta.34 absente du module de mise à jour")
            constants = tuple(TAG if value == BASE_TAG else value for value in code.co_consts)
            blob = zlib.compress(marshal.dumps(code.replace(co_consts=constants)), 6)
            changed.add(name)
        elif name == "docpilot_recognition":
            # Keep the beta 33 recognition module, including the payment rules.
            source = (HERE.parent / "beta33/docpilot_recognition.py").read_text(encoding="utf-8")
            source += """
_install_recognition = install
def install(app):
    _install_recognition(app)
    import docpilot_local_filing
    docpilot_local_filing.install(app)
"""
            blob = zlib.compress(marshal.dumps(compile(source, name + ".py", "exec")), 6)
            changed.add(name)
        updated.append((name, (kind, len(output), len(blob))))
        output.extend(blob)
    if changed != {"docpilot_update", "docpilot_recognition"} or any(
            name == "docpilot_local_filing" for name, _ in entries):
        raise ValueError("Runtime Windows inattendu")
    filename = "docpilot_local_filing.py"
    source = (HERE / "local_filing.py").read_text(encoding="utf-8")
    blob = zlib.compress(marshal.dumps(compile(source, filename, "exec")), 6)
    updated.append(("docpilot_local_filing", (0, len(output), len(blob))))
    output.extend(blob)
    struct.pack_into("!i", output, 8, len(output))
    output.extend(marshal.dumps(updated))
    return bytes(output)


def patch_exe(executable):
    cookie_pos = executable.rindex(MAGIC)
    magic, size, offset, length, version, library = COOKIE.unpack_from(executable, cookie_pos)
    if sys.version_info[:2] != (3, 12) or version != 312:
        raise ValueError("Le paquet utilise Python 3.12")
    start = cookie_pos + COOKIE.size - size
    position, end = start + offset, start + offset + length
    payload, toc = bytearray(), bytearray()
    pyz_count = 0
    while position < end:
        row, at, packed, raw, compressed, kind = ENTRY.unpack_from(executable, position)
        label = executable[position + ENTRY.size:position + row]
        blob = executable[start + at:start + at + packed]
        if kind == b"z":
            updated = patch_modules(zlib.decompress(blob) if compressed else blob)
            raw = len(updated)
            blob = zlib.compress(updated) if compressed else updated
            pyz_count += 1
        toc.extend(ENTRY.pack(row, len(payload), len(blob), raw, compressed, kind) + label)
        payload.extend(blob)
        position += row
    if position != end or pyz_count != 1:
        raise ValueError("Archive Windows invalide")
    cookie = COOKIE.pack(magic, len(payload) + len(toc) + COOKIE.size, len(payload), len(toc), version, library)
    return executable[:start] + payload + toc + cookie + executable[cookie_pos + COOKIE.size:]


def build(base_path, output):
    if file_sha(base_path) != BASE_SHA:
        raise ValueError("Le SHA-256 de la distribution Windows beta.34 ne correspond pas")
    output.mkdir(parents=True, exist_ok=True)
    target = output / "DocPilot-Windows-portable.zip"
    pending = target.with_suffix(".pending")
    if base_path.resolve() in {target.resolve(), pending.resolve()}:
        raise ValueError("Le paquet source doit rester en dehors de la destination")
    with zipfile.ZipFile(base_path) as base, zipfile.ZipFile(pending, "w") as out:
        if json.loads(base.read("version.json"))["version"] != BASE_TAG:
            raise ValueError("Marqueur de la version source inattendu")
        index = base.read("web/index.html")
        if index.count(OLD_ASSET.encode()) != 1 or f"web/assets/{NEW_ASSET}" in base.namelist():
            raise ValueError("Bundle source inattendu")
        previous = base.getinfo("web/assets/" + OLD_ASSET)
        bundle = patch_filing_ui(base.read(previous).decode("utf-8")).encode("utf-8")
        updater = base.read("DocPilot-Update.ps1")
        replacements = {
            "DocPilot.exe": patch_exe(base.read("DocPilot.exe")),
            "version.json": (json.dumps({"version": TAG}) + "\n").encode(),
            "web/index.html": index.replace(OLD_ASSET.encode(), NEW_ASSET.encode()),
        }
        for member in base.infolist():
            name = member.filename
            if PurePosixPath(name).name in PRIVATE_FILES or name.endswith((".log", ".dpapi", ".der")):
                raise ValueError("Fichier privé dans le paquet de référence")
            out.writestr(copy(member), replacements[name] if name in replacements else base.read(member))
        asset = copy(previous)
        asset.filename = asset.orig_filename = "web/assets/" + NEW_ASSET
        out.writestr(asset, bundle)
    with zipfile.ZipFile(pending) as result:
        if result.testzip() is not None:
            raise ValueError("Le paquet ne passe pas le contrôle d’intégrité")
    pending.replace(target)
    digest = file_sha(target)
    (output / (target.name + ".sha256")).write_text(f"{digest}  {target.name}\n", encoding="ascii")
    (output / "DocPilot-Update.ps1").write_bytes(updater)
    (output / NEW_ASSET).write_bytes(bundle)
    patch = build_delta(base_path, target, output)
    print(f"{target.stat().st_size} bytes full, {patch.stat().st_size} bytes differential", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--previous", type=Path, nargs=2, metavar=("BETA32", "BETA33"))
    args = parser.parse_args()
    expected = [
        "7abb13d31d111e5ab58bc3541c7e7bf72bb5426a6333384465d81a3d5d06e440",
        "01d0dcb4d520fa486c1bf3df1d5530803931e924106d2d8ff4f863801cccd01d",
    ]
    if args.previous and [file_sha(p) for p in args.previous] != expected:
        raise ValueError("Wrong reference archives for direct updates")
    build(args.base, args.output)

    for previous in args.previous or []:
        print(build_delta(previous, args.output / "DocPilot-Windows-portable.zip", args.output))
