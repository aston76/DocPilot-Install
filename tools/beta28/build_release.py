"""Build the Windows support release from the official beta.27 package."""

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
from build_beta23 import COOKIE, ENTRY, MAGIC, PRIVATE_FILES, file_sha
from beta28.fast_update import build_delta, patch_updater
from beta28.patch_support_ui import patch_support_ui

TAG = "v0.1.0-beta.28"
BASE_SHA = "e1281103acac1ab727e75cce6847899abf3acc53cd9293df288c484f9d05726b"
OLD_ASSET = "index-CEFd-v_U.filing-beta27.js"
NEW_ASSET = "index-CEFd-v_U.support-beta28.js"
MODULES = (
    "support_schema",
    "docpilot_support",
    "docpilot_support_destination",
    "docpilot_action_update",
)


def rewrite_pyz(pyz):
    index = struct.unpack_from("!i", pyz, 8)[0]
    original = dict(marshal.loads(pyz[index:]))
    if (
        set(MODULES).intersection(original)
        or not {"app.main", "docpilot_update"} <= original.keys()
    ):
        raise ValueError("Base Windows inattendue")
    data = bytearray(pyz[:12])
    entries = []

    def append(name, kind, blob):
        entries.append((name, (kind, len(data), len(blob))))
        data.extend(blob)

    def compiled(source, name):
        return zlib.compress(marshal.dumps(compile(source, name + ".py", "exec")), 6)

    for name, (kind, start, size) in original.items():
        blob = pyz[start : start + size]
        if name in ("app.main", "docpilot_update"):
            extension = (
                "import docpilot_support, docpilot_action_update\ndocpilot_support.install(app)\ndocpilot_action_update.install(app)"
                if name == "app.main"
                else f"VERSION = {TAG!r}\n_state.update(current=VERSION)"
            )
            code = f"import marshal\nexec(marshal.loads({zlib.decompress(blob)!r}), globals())\n{extension}\n"
            blob = compiled(code, name)
        append(name, kind, blob)
    for name in MODULES:
        append(
            name, 0, compiled((HERE / (name + ".py")).read_text(encoding="utf-8"), name)
        )
    struct.pack_into("!i", data, 8, len(data))
    data.extend(marshal.dumps(entries))
    return bytes(data)


def rewrite_executable(exe):
    pos = exe.rindex(MAGIC)
    magic, size, offset, length, version, library = COOKIE.unpack_from(exe, pos)
    if sys.version_info[:2] != (3, 12) or version != 312:
        raise ValueError("Python 3.12 requis")
    start = pos + COOKIE.size - size
    cursor, end = start + offset, start + offset + length
    data, toc = bytearray(), bytearray()
    patched = 0
    while cursor < end:
        row, at, packed, raw, compressed, kind = ENTRY.unpack_from(exe, cursor)
        label = exe[cursor + ENTRY.size : cursor + row]
        blob = exe[start + at : start + at + packed]
        if kind == b"z":
            pyz = rewrite_pyz(zlib.decompress(blob) if compressed else blob)
            raw, blob = len(pyz), zlib.compress(pyz) if compressed else pyz
            patched += 1
        toc.extend(ENTRY.pack(row, len(data), len(blob), raw, compressed, kind) + label)
        data.extend(blob)
        cursor += row
    if cursor != end or patched != 1:
        raise ValueError("Archive Windows mal formée")
    cookie = COOKIE.pack(
        magic, len(data) + len(toc) + COOKIE.size, len(data), len(toc), version, library
    )
    return exe[:start] + data + toc + cookie + exe[pos + COOKIE.size :]


def build(base_path, output):
    if file_sha(base_path) != BASE_SHA:
        raise ValueError("La base ne correspond pas au paquet officiel beta.27")
    output.mkdir(exist_ok=True, parents=True)
    target = output / "DocPilot-Windows-portable.zip"
    if base_path.resolve() == target.resolve():
        raise ValueError("La destination doit être distincte de la base")
    pending = target.with_suffix(".pending")
    with zipfile.ZipFile(base_path) as base, zipfile.ZipFile(pending, "w") as out:
        bundle = patch_support_ui(
            base.read("web/assets/" + OLD_ASSET).decode().replace("\r\n", "\n")
        ).encode()
        index = base.read("web/index.html")
        if index.count(OLD_ASSET.encode()) != 1:
            raise ValueError("Panneau actif inconnu")
        updater = patch_updater(base.read("DocPilot-Update.ps1"))
        replacements = {
            "DocPilot.exe": rewrite_executable(base.read("DocPilot.exe")),
            "Install-DocPilot.ps1": (HERE / "Install-DocPilot.ps1").read_bytes(),
            "DocPilot-Update.ps1": updater,
            "version.json": (json.dumps({"version": TAG}) + "\n").encode(),
            "web/index.html": index.replace(OLD_ASSET.encode(), NEW_ASSET.encode()),
        }
        for member in base.infolist():
            name = member.filename
            if PurePosixPath(name).name in PRIVATE_FILES or name.endswith(
                (".der", ".dpapi", ".log")
            ):
                raise ValueError("Données privées dans le paquet")
            out.writestr(
                member,
                replacements[name] if name in replacements else base.read(member),
            )
        out.writestr("web/assets/" + NEW_ASSET, bundle, zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(pending) as result:
        if result.testzip() is not None:
            raise ValueError("Paquet Windows endommagé")
    pending.replace(target)
    digest = file_sha(target)
    (output / (target.name + ".sha256")).write_text(
        f"{digest}  {target.name}\n", encoding="ascii"
    )
    (output / NEW_ASSET).write_bytes(bundle)
    (output / "DocPilot-Update.ps1").write_bytes(updater)
    delta = build_delta(base_path, target, output)
    print(
        f"{target.stat().st_size} bytes full, {delta.stat().st_size} bytes differential",
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.base, args.output)
