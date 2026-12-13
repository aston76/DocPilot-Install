"""Build a Synology routing candidate on the unmodified public beta 36."""
import sys
import marshal
import struct
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "beta34"))
from beta34 import build_release as windows

original_patch = windows.patch_modules


def replace_one(text, before, after):
    if text.count(before) != 1:
        raise ValueError("Unexpected source near " + before[:60])
    return text.replace(before, after)


def workspace_source():
    source = (HERE / "beta11/docpilot_workspace.py").read_text(encoding="utf8")
    source = replace_one(source, """            state=dict(_state)
            valid=state['ready'] and await run_in_threadpool(identity,state['root'],state.get('company'))""",
                         """            valid=await run_in_threadpool(_begin_operation,d)""")
    source = replace_one(source, "        return await call_next(request)", """        try:
            return await call_next(request)
        finally:
            if guarded:
                _end_operation()""")
    source = replace_one(source, "                apply_root(session,d,root,company,catalogue)", """                if _active_operations:
                    raise HTTPException(409,'Un classement est en cours. Réessayez dans un instant.')
                selected = str(Path(root).resolve())
                if key(company) == key(DRIVE_COMPANY) and _network_archive(selected):
                    if catalogue:
                        catalogue = dict(catalogue, synology_smb=selected)
                elif catalogue:
                    catalogue.pop('synology_smb', None)
                apply_root(session,d,selected,company,catalogue)
                _state.pop('synology', None)
                _state.pop('mode', None)
                global _checked
                _checked = 0""")
    source = replace_one(source, "            return root.resolve()", """            if _state.get('synology') and key(catalogue.get('company')) == key(DRIVE_COMPANY):
                from docpilot_local_filing import interrupted
                if not _same_path(root, _state.get('root')) or interrupted(root):
                    raise ValueError('La connexion à cette archive a changé. Réessayez le classement.')
            return root.resolve()""")
    return source + "\n" + (HERE / "synology_routes.py").read_text(encoding="utf8")


def patch_modules(pyz):
    pyz = original_patch(pyz)
    index = struct.unpack_from("!i", pyz, 8)[0]
    entries = marshal.loads(pyz[index:])
    result = bytearray(pyz[:12])
    updated = []
    for name, (kind, offset, size) in entries:
        data = pyz[offset:offset + size]
        if name == "docpilot_workspace":
            code = compile(workspace_source(), "docpilot_workspace.py", "exec")
            data = zlib.compress(marshal.dumps(code), 6)
        updated.append((name, (kind, len(result), len(data))))
        result.extend(data)
    if sum(name == "docpilot_workspace" for name, _ in entries) != 1:
        raise ValueError("Missing or ambiguous workspace manager")
    struct.pack_into("!i", result, 8, len(result))
    result.extend(marshal.dumps(updated))
    return bytes(result)


def patch_ui(source):
    source = replace_one(source, '"Dossier accessible sur ce poste · "+(info.root',
                         '(info.mode||"Dossier accessible sur ce poste")+" · "+(info.root')
    return replace_one(source, '...(info?.choices||[]).map(choice=>', '''
        info?.synology&&o.jsx("a",{href:"https://quickconnect.to/viniserveur",
            target:"_blank",rel:"noopener noreferrer",children:"Ouvrir QuickConnect · ViniServeur"}),
        ...(info?.choices||[]).map(choice=>''')


if __name__ == "__main__":
    windows.BASE_TAG = "v0.1.0-beta.36"
    windows.TAG = "v0.1.0-beta.37"
    windows.BASE_SHA = "ec12a3c31c018850e35de74ee5774262c74834ebc6c0cebf9489ef8de286f30c"
    windows.OLD_ASSET = "index-CEFd-v_U.support-beta36.js"
    windows.NEW_ASSET = "index-CEFd-v_U.support-beta37.js"
    windows.patch_filing_ui = patch_ui
    windows.patch_modules = patch_modules
    previous = list(map(Path, sys.argv[3:]))
    expected = [
        "7abb13d31d111e5ab58bc3541c7e7bf72bb5426a6333384465d81a3d5d06e440",
        "01d0dcb4d520fa486c1bf3df1d5530803931e924106d2d8ff4f863801cccd01d",
        "1cb9accbb2765cf63736919301402c4bf0f3951619a2b11586495a8d95383535",
        "05e4b560fde72f6f4d4f19f04b2793fd2d8779ac1dd16f1f69d1732e9d54b755",
    ]
    if previous and [windows.file_sha(path) for path in previous] != expected:
        raise ValueError("Unexpected source package for direct update")
    output = Path(sys.argv[2])
    windows.build(Path(sys.argv[1]), output)
    for source in previous:
        windows.build_delta(source, output / "DocPilot-Windows-portable.zip", output)
