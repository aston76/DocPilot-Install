"""Build the beta 40 test candidate directly from the signed-off beta 39 package."""
import marshal
import struct
import sys
import types
import zlib
from pathlib import Path

from build_beta23 import file_sha
from build_beta37 import HERE, original_patch, replace_one, windows
from build_beta38 import BASE_SHA as SHA37
from build_beta38 import OLDER
from build_beta39 import BASE_SHA as SHA38
from naming_ui40 import patch_ui

BASE_SHA = "a36afe9829a9ab869ba28fb551c638f380bee045e180b9928919725d23bd1016"
BASE = "v0.1.0-beta.39"
TAG = "v0.1.0-beta.40"
OLD_JS = "index-CEFd-v_U.support-beta39.js"
NEW_JS = "index-CEFd-v_U.support-beta40.js"


def read(file):
    return (HERE / file).read_text(encoding="utf-8")


def archive_source(source):
    source = replace_one(source, """    if _archive.category(info.get('document_type')) and not _archive.monetary_kind(info.get('document_type')):
        doc.proposed_filename = normalize_pdf_filename(doc.original_filename)
    else: doc.proposed_filename = _generated_filename(session,doc)""",
                         """    doc.proposed_filename = _generated_filename(session,doc)""")
    source = replace_one(source, "            filename=sanitize_component(doc.original_filename)",
                         "            filename=doc.proposed_filename")
    source = replace_one(source, "    old_kind=info.get('document_type','invoice');",
                         "    previous_name=_before_type40(session,doc,kind,payload)\n    old_kind=info.get('document_type','invoice');")
    return replace_one(source, "    if (old_kind,old_subtype)!=(kind,subtype):",
                       "    _restore_choice40(session,doc,previous_name)\n    if (old_kind,old_subtype)!=(kind,subtype):")


def rewrite(code, module):
    """Keep the existing Python 3.12 module layers and patch their embedded source once."""
    changes = 0

    def transform(item):
        nonlocal changes
        if isinstance(item, types.CodeType):
            return item.replace(co_consts=tuple(transform(value) for value in item.co_consts))
        if isinstance(item, bytes) and item[:1] in (b"\xe3", b"c") and len(item) > 1024:
            nested = marshal.loads(item)
            if isinstance(nested, types.CodeType):
                return marshal.dumps(transform(nested))
        if isinstance(item, str):
            if module == "app.api.documents" and "Route proposals to the inspected archive" in item:
                changes += 1
                return archive_source(item)
            if module.endswith("heuristics") and "GPT‑5.6 Luna" in item:
                changes += 1
                return item.replace("GPT‑5.6 Luna", "ChatGPT")
        return item

    result = transform(code)
    if not isinstance(result, types.CodeType):
        raise TypeError("Compiled module required")
    if not changes or (module == "app.api.documents" and changes != 1):
        raise ValueError("Unexpected embedded module " + module)
    return result


def filing_source(name, code):
    inline = name == "docpilot_inline_filing"
    src = read("beta27/docpilot_inline_filing.py" if inline else "beta11/docpilot_auto_engine.py")
    if compile(src, code.co_filename, "exec") != code:
        raise ValueError("Filing engine does not match verified baseline " + name)
    if inline:
        src = replace_one(src, "'expected': snapshot(doc)", "'expected': dict(snapshot(doc), proposed_filename=d._displayed_name40(session,doc))")
        src = replace_one(src, "        doc.proposed_path = path",
                          "        d._naming_guard(session, doc, path)\n        doc.proposed_path = path")
        src = replace_one(src, "                    from app.pipeline.act.naming import sanitize_component\n", "")
        return replace_one(src, "sanitize_component(doc.original_filename)", "doc.proposed_filename")
    src = replace_one(src, "    def perform(session, doc, on_conflict='ask'):",
                      "    def perform(session, doc, on_conflict='ask'):\n        d._naming_guard(session, doc, doc.proposed_path)")
    return replace_one(src, "        if not monetary and archive.local_document_type",
                       """        review = d._naming_issue(session, doc)
        if review:
            reasons.append(review)
        if not monetary and archive.local_document_type""")


def patch_modules(pyz):
    pyz = original_patch(pyz)
    entries = marshal.loads(pyz[struct.unpack_from("!i", pyz, 8)[0]:])
    result = bytearray(pyz[:12])
    updated = []
    hooks = {
        "app.api.documents": "import sys, docpilot_naming40 as _name40\n_name40.install(sys.modules[__name__])",
        "docpilot_chatgpt": "import docpilot_vision40 as _vision40\n_vision40.install(globals())",
    }
    required = {*hooks, "app.pipeline.decide.heuristics", "docpilot_inline_filing", "docpilot_auto_engine"}
    extra = {"docpilot_naming40": "naming40.py", "docpilot_vision40": "vision40.py"}
    names = [n for n, _ in entries]
    if any(names.count(n) != 1 for n in required) or set(names).intersection(extra):
        raise ValueError("Unexpected Python modules")

    def append(name, kind, data):
        updated.append((name, (kind, len(result), len(data))))
        result.extend(data)

    for name, (kind, start, size) in entries:
        data = pyz[start:start + size]
        if name in required:
            code = marshal.loads(zlib.decompress(data))
            if name.startswith("app."):
                code = rewrite(code, name)
            if name in hooks:
                src = "import marshal\nexec(marshal.loads(" + repr(marshal.dumps(code)) + "),globals())\n" + hooks[name]
                code = compile(src, code.co_filename, "exec")
            elif name != "app.pipeline.decide.heuristics":
                code = compile(filing_source(name, code), code.co_filename, "exec")
            data = zlib.compress(marshal.dumps(code), 6)
        append(name, kind, data)
    for name, file in extra.items():
        append(name, 0, zlib.compress(marshal.dumps(compile(read(file), name + ".py", "exec")), 6))
    struct.pack_into("!i", result, 8, len(result))
    result.extend(marshal.dumps(updated))
    return bytes(result)


def build(base, output, older):
    if older and [file_sha(path) for path in older] != [*OLDER, SHA37, SHA38]:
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
