"""Build the Windows 50 full and incremental packages from the published 49."""
from copy import copy
import hashlib
import json
from pathlib import Path, PurePosixPath
import sys
import zipfile

from build_beta23 import PRIVATE_FILES, file_sha
from build_beta37 import HERE, original_patch, replace_one, windows
import dashboard50
import invoice50
import gate50

BASE_SHA = "302397b56c390f5d8179432f15e260ab8c251d4ee09b8237f81d749c5210096f"
BASE = "v0.1.0-beta.49"
TAG = "v0.1.0-beta.50"
OLD_JS = "index-CEFd-v_U.support-beta49.js"
NEW_JS = "index-CEFd-v_U.support-beta50.js"
MANIFEST = "docpilot-files.sha256"


def patch_modules(data):
    return gate50.patch_modules(invoice50.patch_modules(original_patch(data)))


def patch_ui(data):
    if hashlib.sha256(data).hexdigest() != "c59d11f082af5d3c99db97f86b9247fd4efd0eaf472783f5a97b834f2d40fdf1":
        raise ValueError("Unexpected beta 49 interface")
    return dashboard50.patch_ui(gate50.patch_ui(invoice50.patch_ui(data.decode()))).encode()


def build(base, output, filename="DocPilot-Windows-portable.zip"):
    if file_sha(base) != BASE_SHA:
        raise ValueError("Unexpected Windows baseline")
    output.mkdir(exist_ok=True, parents=True)
    target = output / filename
    pending = target.with_suffix(".pending")
    if base.resolve() in (target.resolve(), pending.resolve()):
        raise ValueError("Source package overlaps output")
    windows.BASE_TAG, windows.TAG = BASE, TAG
    windows.patch_modules = patch_modules
    with zipfile.ZipFile(base) as old, zipfile.ZipFile(pending, "w") as new:
        if json.loads(old.read("version.json"))["version"] != BASE:
            raise ValueError("Unexpected version marker")
        previous = old.getinfo("web/assets/" + OLD_JS)
        bundle = patch_ui(old.read(previous))
        updater = old.read("DocPilot-Update.ps1")
        changed = {
            "web/index.html": replace_one(old.read("web/index.html").decode(), OLD_JS, NEW_JS).encode(),
            "DocPilot.exe": windows.patch_exe(old.read("DocPilot.exe")),
            "version.json": (json.dumps({"version": TAG}) + "\n").encode(),
            "Installer-DocPilot.ps1": (HERE.parent / "Installer-DocPilot.ps1").read_bytes(),
            "Installer-DocPilot.cmd": (HERE.parent / "Installer-DocPilot.cmd").read_bytes(),
        }
        manifest = []
        def write(member, data):
            new.writestr(member, data)
            if not member.is_dir():
                manifest.append(hashlib.sha256(data).hexdigest() + "  " + member.filename + "\n")

        for member in old.infolist():
            name = member.filename
            if PurePosixPath(name).name in PRIVATE_FILES or name.endswith((".log", ".dpapi", ".der")):
                raise ValueError("Unexpected user data")
            write(copy(member), changed.pop(name) if name in changed else old.read(member))
        if changed:
            raise ValueError(f"Missing packaged files {list(changed)}")
        asset = copy(previous)
        asset.filename = asset.orig_filename = "web/assets/" + NEW_JS
        write(asset, bundle)
        index = zipfile.ZipInfo(MANIFEST, date_time=previous.date_time)
        new.writestr(index, "".join(manifest).encode(), compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(pending) as check:
        if check.testzip() or len(set(check.namelist())) != len(check.namelist()):
            raise ValueError("Windows archive failed verification")
    pending.replace(target)
    digest = file_sha(target)
    (output / (target.name + ".sha256")).write_text(f"{digest}  {target.name}\n", encoding="ascii")
    (output / "DocPilot-Update.ps1").write_bytes(updater)
    (output / NEW_JS).write_bytes(bundle)
    print("Full package", target.stat().st_size, digest, flush=True)
    patch = windows.build_delta(base, target, output)
    print(patch.name, patch.stat().st_size, file_sha(patch), flush=True)


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]))
