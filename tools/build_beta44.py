"""Build the beta 44 candidate from the verified beta 43 package."""
import marshal
import struct
import sys
import zlib
from pathlib import Path

from build_beta23 import file_sha
from build_beta37 import HERE, original_patch, windows
from build_beta38 import BASE_SHA as SHA37
from build_beta38 import OLDER
from build_beta39 import BASE_SHA as SHA38
from build_beta40 import BASE_SHA as SHA39
from build_beta41 import BASE_SHA as SHA40
from build_beta42 import BASE_SHA as SHA41
from build_beta43 import BASE_SHA as SHA42
from filing44 import patch_ui
from routes44 import local_source, workspace_source
from support44 import support_source

BASE_SHA = "4f5f138264919132988a0ca5678854ade4a25740c5ac319e26d8550a016ce683"
BASE = "v0.1.0-beta.43"
TAG = "v0.1.0-beta.44"
OLD_JS = "index-CEFd-v_U.support-beta43.js"
NEW_JS = "index-CEFd-v_U.support-beta44.js"


def read(file):
    return (HERE / file).read_text(encoding="utf-8")


def patch_modules(pyz):
    pyz = original_patch(pyz)
    entries = marshal.loads(pyz[struct.unpack_from("!i", pyz, 8)[0]:])
    result = bytearray(pyz[:12])
    updated = []
    replacements = {
        "docpilot_workspace": workspace_source(),
        "docpilot_local_filing": local_source(),
        "docpilot_nas43": read("nas44.py"),
        "docpilot_support": support_source(),
    }
    required = {"app.main", "docpilot_support", "docpilot_update", "docpilot_local_filing", *replacements}
    names = [n for n, _ in entries]
    if any(names.count(n) != 1 for n in required):
        raise ValueError("Unexpected Python modules")

    def append(name, kind, data):
        updated.append((name, (kind, len(result), len(data))))
        result.extend(data)

    for name, (kind, start, size) in entries:
        data = pyz[start:start + size]
        if name in replacements:
            data = zlib.compress(marshal.dumps(compile(replacements[name], name + ".py", "exec")), 6)
        append(name, kind, data)
    struct.pack_into("!i", result, 8, len(result))
    result.extend(marshal.dumps(updated))
    return bytes(result)


def build(base, output, older):
    if older and [file_sha(path) for path in older] != [*OLDER, SHA37, SHA38, SHA39, SHA40, SHA41, SHA42]:
        raise ValueError("Unexpected source for a differential update")
    windows.BASE_TAG, windows.TAG, windows.BASE_SHA = BASE, TAG, BASE_SHA
    windows.OLD_ASSET, windows.NEW_ASSET = OLD_JS, NEW_JS
    windows.patch_filing_ui = patch_ui
    windows.patch_modules = patch_modules
    windows.build(base, output)
    for path in older:
        windows.build_delta(path, output / "DocPilot-Windows-portable.zip", output)


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]), list(map(Path, sys.argv[3:])))
