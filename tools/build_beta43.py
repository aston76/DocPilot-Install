"""Build the beta 43 candidate from the verified beta 42 package."""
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
from nas_routes43 import folders_source, workspace_source
from nas_ui43 import patch_ui

BASE_SHA = "051bc24481af459de3e63f79c66b6356fe37353f0d1a4216b5f477b79edf463f"
BASE = "v0.1.0-beta.42"
TAG = "v0.1.0-beta.43"
OLD_JS = "index-CEFd-v_U.support-beta42.js"
NEW_JS = "index-CEFd-v_U.support-beta43.js"


def read(file):
    return (HERE / file).read_text(encoding="utf-8")


def patch_modules(pyz):
    pyz = original_patch(pyz)
    entries = marshal.loads(pyz[struct.unpack_from("!i", pyz, 8)[0]:])
    result = bytearray(pyz[:12])
    updated = []
    extra = {"docpilot_nas43": "nas43.py"}
    replacements = {"docpilot_workspace": workspace_source(), "docpilot_folders41": folders_source()}
    required = {"app.main", "docpilot_support", "docpilot_update", "docpilot_local_filing", *replacements}
    names = [n for n, _ in entries]
    if any(names.count(n) != 1 for n in required) or set(names).intersection(extra):
        raise ValueError("Unexpected Python modules")

    def append(name, kind, data):
        updated.append((name, (kind, len(result), len(data))))
        result.extend(data)

    for name, (kind, start, size) in entries:
        data = pyz[start:start + size]
        if name in replacements:
            data = zlib.compress(marshal.dumps(compile(replacements[name], name + ".py", "exec")), 6)
        elif name == "app.main":
            code = marshal.loads(zlib.decompress(data))
            src = ("import marshal\nexec(marshal.loads(" + repr(marshal.dumps(code)) + "),globals())\n"
                   "import docpilot_nas43\ndocpilot_nas43.install(app)\n")
            data = zlib.compress(marshal.dumps(compile(src, code.co_filename, "exec")), 6)
        append(name, kind, data)
    for name, file in extra.items():
        append(name, 0, zlib.compress(marshal.dumps(compile(read(file), name + ".py", "exec")), 6))
    struct.pack_into("!i", result, 8, len(result))
    result.extend(marshal.dumps(updated))
    return bytes(result)


def build(base, output, older):
    if older and [file_sha(path) for path in older] != [*OLDER, SHA37, SHA38, SHA39, SHA40, SHA41]:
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
