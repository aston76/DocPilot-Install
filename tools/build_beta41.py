"""Build the beta 41 candidate from the verified beta 40 package."""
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
from relocate_ui41 import patch_ui

BASE_SHA = "e97c35546338850c21f84beb03b1a29ff5a9a85c2bcdc722b1b878cb76a0b0c2"
BASE = "v0.1.0-beta.40"
TAG = "v0.1.0-beta.41"
OLD_JS = "index-CEFd-v_U.support-beta40.js"
NEW_JS = "index-CEFd-v_U.support-beta41.js"


def read(file):
    return (HERE / file).read_text(encoding="utf-8")


def patch_modules(pyz):
    pyz = original_patch(pyz)
    entries = marshal.loads(pyz[struct.unpack_from("!i", pyz, 8)[0]:])
    result = bytearray(pyz[:12])
    updated = []
    extra = {"docpilot_folders41": "folders41.py", "docpilot_relocate41": "relocate41.py",
             "docpilot_relocate_files41": "relocate_files41.py"}
    required = {"app.main", "docpilot_naming40", "docpilot_companies", "docpilot_startup_sha",
                "docpilot_workspace", "docpilot_local_filing", "docpilot_inline_filing"}
    names = [n for n, _ in entries]
    if any(names.count(n) != 1 for n in required) or set(names).intersection(extra):
        raise ValueError("Unexpected Python modules")

    def append(name, kind, data):
        updated.append((name, (kind, len(result), len(data))))
        result.extend(data)

    for name, (kind, start, size) in entries:
        data = pyz[start:start + size]
        if name == "app.main":
            code = marshal.loads(zlib.decompress(data))
            src = ("import marshal\nexec(marshal.loads(" + repr(marshal.dumps(code)) + "),globals())\n"
                   "import docpilot_folders41, docpilot_relocate41\n"
                   "docpilot_folders41.install()\ndocpilot_relocate41.install(app)\n")
            data = zlib.compress(marshal.dumps(compile(src, code.co_filename, "exec")), 6)
        append(name, kind, data)
    for name, file in extra.items():
        append(name, 0, zlib.compress(marshal.dumps(compile(read(file), name + ".py", "exec")), 6))
    struct.pack_into("!i", result, 8, len(result))
    result.extend(marshal.dumps(updated))
    return bytes(result)


def build(base, output, older):
    if older and [file_sha(path) for path in older] != [*OLDER, SHA37, SHA38, SHA39]:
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
