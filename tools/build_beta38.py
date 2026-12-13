"""Produce beta 38 from the published Windows runtime and the pinned patch sources."""
import json
import marshal
import struct
import sys
import zipfile
import zlib
from copy import copy
from pathlib import Path, PurePosixPath

from build_beta23 import PRIVATE_FILES, file_sha
from build_beta37 import replace_one, windows

HERE = Path(__file__).resolve().parent
BASE = "v0.1.0-beta.37"
TAG = "v0.1.0-beta.38"
BASE_SHA = "26acc2a9bedeee122b9f49acbedc794fca9fe818638f75d7afd76819c9410dd5"
OLDER = [
    "7abb13d31d111e5ab58bc3541c7e7bf72bb5426a6333384465d81a3d5d06e440",
    "01d0dcb4d520fa486c1bf3df1d5530803931e924106d2d8ff4f863801cccd01d",
    "1cb9accbb2765cf63736919301402c4bf0f3951619a2b11586495a8d95383535",
    "05e4b560fde72f6f4d4f19f04b2793fd2d8779ac1dd16f1f69d1732e9d54b755",
    "ec12a3c31c018850e35de74ee5774262c74834ebc6c0cebf9489ef8de286f30c",
]
OLD_JS = "index-CEFd-v_U.support-beta37.js"
NEW_JS = "index-CEFd-v_U.support-beta38.js"
update_version = windows.patch_modules


def read(path):
    return (HERE / path).read_text(encoding="utf-8-sig")


def scanner_source():
    src = "import docpilot_archive_recovery as recovery\n" + read("beta27/docpilot_startup_sha.py")
    src = replace_one(src, "'scan_errors','scan_error_examples','shared_status'",
                      "'scan_errors','scan_error_examples','scan_online_pending','scan_online_manual',"
                      "'scan_online_recovered','shared_status'")
    src = replace_one(src, """        if online_only(stat):
            raise DuplicateCheckIncomplete(f'Copie possible uniquement en ligne : {relative}.')
        try:
            digest = read_hash(path, stat)""", """        try:
            digest = (recovery.candidate(root, path, stat) if online_only(stat)
                      else read_hash(path, stat))
        except recovery.Pending as error:
            raise DuplicateCheckIncomplete(
                f'Une copie possible reste à vérifier. {error} Fichier · {relative}'
            ) from error""")
    src = replace_one(src, "    for index,path in enumerate(files,1):",
                      "    batch = recovery.Batch()\n    for index,path in enumerate(files,1):")
    src = replace_one(src, """            # Avoid automatically downloading every on-demand Drive document.
            if online_only(before):
                raise OSError('Fichier uniquement en ligne : rendez-le disponible hors connexion pour le vérifier.')""",
                      """            if online_only(before):
                batch.items.append((path, before))
                continue""")
    src = replace_one(src, "digest=w.bounded(lambda:read_hash(path,before),20)",
                      "digest=w.bounded(lambda path=path,before=before:read_hash(path,before),20)")
    src = replace_one(src, "    data={'root':str(root),'entries':found,'files':saved,'snapshot_at':None,",
                      """    if batch.items:
        with _lock:
            _states[key].update(percent=None, message="Récupération des fichiers en ligne…")
        batch.process(root, saved, found, errors)
    data={'root':str(root),'entries':found,'files':saved,'snapshot_at':None,
          'scan_online_pending':batch.pending,'scan_online_recovered':batch.recovered,
          'scan_online_manual':batch.manual,""")
    src = replace_one(src, "    index_store(root).save(data)",
                      "    index_store(root).save(data)\n    message = batch.summary(errors, len(saved))")
    src = replace_one(src, """            message='Scan incomplet : '+str(len(errors))+' erreur(s). Vérifiez les fichiers et relancez le scan.' if errors else 'Scan automatique terminé : '+str(len(saved))+' fichier(s) vérifié(s).')""",
                      """            processed_files=index if files else 0, message=message)""")
    src = replace_one(src, """            with _lock:_states[key].update(phase='error',percent=None,message='Scan SHA-256 interrompu : '+str(error))""",
                      """            recovery.note("error", "Contrôle interrompu. Vérifiez le dossier de travail et la connexion, puis relancez le contrôle.")
            with _lock:_states[key].update(phase='error',percent=None,message='Scan SHA-256 interrompu : '+str(error))""")
    return src


def support_source():
    src = read("beta32/docpilot_support.py")
    src = replace_one(src, '    count = payload.get("scan_errors")',
                      '''    if payload.get("scan_online_pending"):
        flags |= _ARCHIVE_HINTS["online_only"]
    count = payload.get("scan_errors")''')
    src = replace_one(src, '            # Do not change the existing incident fingerprint or fire a new file operation.',
                      """            if code and stage == "filing" and path.endswith(("/quick-filing", "/validate", "/reclassify")):
                from docpilot_archive_recovery import filing_failure
                await asyncio.to_thread(filing_failure, status, code, payload.get("detail"))
            # Keep the existing incident fingerprint.""")
    return replace_one(src, '                code = classify(payload.get("message"), "archive_incomplete")',
                       '''                waiting = (payload.get("phase") == "partial" and payload.get("scan_online_pending")
                           and payload.get("scan_errors") == payload["scan_online_pending"]
                           and not payload.get("scan_online_manual"))
                if not waiting:
                    code = classify(payload.get("message"), "archive_incomplete")''')


def gate_source():
    # The browser checks a gesture and the API checks the subsequent write.
    # Share a short successful probe, never defer an already known update.
    src = read("beta28/docpilot_action_update.py")
    src = replace_one(src, "        self.probe = None", """        self.probe = None
        self.checked_at = float("-inf")""")
    src = replace_one(src, "            self.offline = stale", """            self.offline = stale
            if not stale:
                self.checked_at = time.monotonic()""")
    src = replace_one(src, "        if self.probe is None or self.probe.done():",
                      """        if self.required() or (not self.offline and time.monotonic() - self.checked_at < 5):
            self.update_if_safe()
            return self.view()
        if self.probe is None or self.probe.done():""")
    return src


def patch_modules(pyz):
    pyz = update_version(pyz)
    entries = marshal.loads(pyz[struct.unpack_from("!i", pyz, 8)[0]:])
    patches = {"docpilot_startup_sha": scanner_source(), "docpilot_support": support_source(),
               "docpilot_action_update": gate_source()}
    new_module = "docpilot_archive_recovery"
    if new_module in dict(entries):
        raise ValueError("Recovery module already present")
    output = bytearray(pyz[:12])
    updated = []

    def add(name, kind, data):
        updated.append((name, (kind, len(output), len(data))))
        output.extend(data)

    def encode(name, source):
        return zlib.compress(marshal.dumps(compile(source, name + ".py", "exec")), 6)

    for name, (kind, offset, size) in entries:
        data = pyz[offset:offset + size]
        if name in patches:
            data = encode(name, patches.pop(name))
        add(name, kind, data)
    if patches:
        raise ValueError("Missing modules " + str(patches.keys()))
    add(new_module, 0, encode(new_module, read("archive_recovery.py")))
    struct.pack_into("!i", output, 8, len(output))
    output.extend(marshal.dumps(updated))
    return bytes(output)


def patch_installer(original):
    source = original.decode("utf-8-sig").replace("\r\n", "\n")
    old = """    Get-ChildItem -LiteralPath $source -Force | Where-Object {$_.Name -ne 'Install-DocPilot.ps1'} | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination $stage -Recurse -Force
    }"""
    source = replace_one(source, old, read("stage_program38.ps1").rstrip())
    return source.replace("\n", "\r\n").encode("utf-8-sig")


def build(base, output, older):
    from archive_status_ui import patch_ui
    from fast_updates38 import patch_updater
    from update_progress38 import patch_progress
    if file_sha(base) != BASE_SHA or (older and [file_sha(z) for z in older] != OLDER):
        raise ValueError("Unexpected Windows baseline")
    output.mkdir(exist_ok=True, parents=True)
    target = output / "DocPilot-Windows-portable.zip"
    pending = target.with_suffix(".pending")
    if {z.resolve() for z in [base, *older]} & {target.resolve(), pending.resolve()}:
        raise ValueError("Source package overlaps output")
    windows.BASE_TAG, windows.TAG = BASE, TAG
    windows.patch_modules = patch_modules
    with zipfile.ZipFile(base) as old, zipfile.ZipFile(pending, "w") as new:
        if json.loads(old.read("version.json"))["version"] != BASE:
            raise ValueError("Unexpected version marker")
        previous = old.getinfo("web/assets/" + OLD_JS)
        bundle = patch_progress(patch_ui(old.read(previous).decode("utf-8"))).encode("utf-8")
        updater = patch_updater(old.read("DocPilot-Update.ps1"))
        installer = patch_installer(old.read("Install-DocPilot.ps1"))
        changed = {
            "web/index.html": replace_one(old.read("web/index.html").decode(), OLD_JS, NEW_JS).encode(),
            "DocPilot.exe": windows.patch_exe(old.read("DocPilot.exe")),
            "version.json": (json.dumps({"version": TAG}) + "\n").encode(),
            "DocPilot-Update.ps1": updater,
            "Install-DocPilot.ps1": installer,
        }
        for member in old.infolist():
            name = member.filename
            if PurePosixPath(name).name in PRIVATE_FILES or name.endswith((".log", ".dpapi", ".der")):
                raise ValueError("Unexpected user data")
            new.writestr(copy(member), changed[name] if name in changed else old.read(member))
        asset = copy(previous)
        asset.filename = asset.orig_filename = "web/assets/" + NEW_JS
        new.writestr(asset, bundle)
    with zipfile.ZipFile(pending) as check:
        if check.testzip() or len(set(check.namelist())) != len(check.namelist()):
            raise ValueError("Windows archive failed verification")
    pending.replace(target)
    digest = file_sha(target)
    (output / (target.name + ".sha256")).write_text(f"{digest}  {target.name}\n", encoding="ascii")
    (output / "DocPilot-Update.ps1").write_bytes(updater)
    (output / "Install-DocPilot.ps1").write_bytes(installer)
    (output / NEW_JS).write_bytes(bundle)
    print("Full package", target.stat().st_size, digest, flush=True)
    for path in [base, *older]:
        patch = windows.build_delta(path, target, output)
        print(patch.name, patch.stat().st_size, flush=True)


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]), list(map(Path, sys.argv[3:])))
