"""Package the offline document list fix on top of the verified beta 45."""
import marshal
from pathlib import Path
import struct
import sys
from types import CodeType
import zlib

from build_beta23 import file_sha
from build_beta37 import original_patch, replace_one, windows
from build_beta45 import BASE_SHA as SHA44, NEW_JS as OLD_JS, OLDER, SHA37, SHA38, SHA39, SHA40, SHA41, SHA42, SHA43
from routes44 import workspace_source as workspace44

BASE_SHA = "e14dc864406ffbfe7289614728fa0676c1244e14cbd4be894b0dbbebf29ff4b6"
BASE = "v0.1.0-beta.45"
TAG = "v0.1.0-beta.46"
NEW_JS = OLD_JS.replace("beta45", "beta46")


def workspace_source():
    # Keep the checked write path, including the write probe, strictly separate
    # from the optional absolute destination shown in a document response.
    src = replace_one(workspace44(), "    def verified_root(session):", """    def verified_root(session):
        return resolve_root(session, preview=False)

    def preview_root(session):
        if not _state.get('ready'):
            raise FileNotFoundError('Dossier de travail non vérifié')
        return resolve_root(session, preview=True)

    d._preview_root = preview_root

    def resolve_root(session, *, preview):""")
    src = replace_one(src, "            if (_same_path(root, _drive_archive())",
                      "            if (not preview and _same_path(root, _drive_archive())")
    return replace_one(src, "            raise HTTPException(423,{'code':'workspace_invalid'",
                       """            if preview:
                # The serializer handles an unavailable destination by returning null.
                raise FileNotFoundError('Dossier de travail indisponible') from None
            raise HTTPException(423,{'code':'workspace_invalid'""")


def patch_documents(code):
    """Redirect only the optional preview inside the frozen Python 3.12 serializer."""
    changes = 0

    def visit(value):
        nonlocal changes
        if isinstance(value, bytes) and len(value) > 1024 and value[:1] in (b"\xe3", b"c"):
            nested = marshal.loads(value)
            if isinstance(nested, CodeType):
                return marshal.dumps(visit(nested))
        if not isinstance(value, CodeType):
            return value
        if value.co_name == "_to_out" and "destination_absolute" in value.co_consts:
            names = value.co_names
            if (names.count("_filing_root") != 1 or "FileNotFoundError" not in names
                    or "_safe_destination" not in names or "_preview_root" in names):
                raise ValueError("Unexpected destination preview")
            changes += 1
            return value.replace(co_names=tuple("_preview_root" if n == "_filing_root" else n for n in names))
        return value.replace(co_consts=tuple(visit(c) for c in value.co_consts))

    result = visit(code)
    if changes != 1:
        raise ValueError("Missing or ambiguous document serializer")
    return result


def patch_modules(pyz):
    pyz = original_patch(pyz)
    entries = marshal.loads(pyz[struct.unpack_from("!i", pyz, 8)[0]:])
    output = bytearray(pyz[:12])
    updated = []
    for module in ("app.api.documents", "docpilot_workspace"):
        if sum(name == module for name, _ in entries) != 1:
            raise ValueError("Unexpected Windows module layout")
    for name, (kind, start, size) in entries:
        data = pyz[start:start + size]
        if name == "app.api.documents":
            data = zlib.compress(marshal.dumps(patch_documents(marshal.loads(zlib.decompress(data)))), 6)
        elif name == "docpilot_workspace":
            data = zlib.compress(marshal.dumps(compile(workspace_source(), name + ".py", "exec")), 6)
        updated.append((name, (kind, len(output), len(data))))
        output.extend(data)
    struct.pack_into("!i", output, 8, len(output))
    output.extend(marshal.dumps(updated))
    return bytes(output)


def build(base, output, older):
    if older and [file_sha(z) for z in older] != [*OLDER, SHA37, SHA38, SHA39, SHA40, SHA41, SHA42, SHA43, SHA44]:
        raise ValueError("Unexpected differential baseline")
    windows.BASE_TAG, windows.TAG, windows.BASE_SHA = BASE, TAG, BASE_SHA
    windows.OLD_ASSET, windows.NEW_ASSET = OLD_JS, NEW_JS
    windows.patch_filing_ui = lambda source: source
    windows.patch_modules = patch_modules
    windows.build(base, output)
    for path in older:
        windows.build_delta(path, output / "DocPilot-Windows-portable.zip", output)


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]), list(map(Path, sys.argv[3:])))
