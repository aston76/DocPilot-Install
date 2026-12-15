"""Build the resume-enabled candidate from the verified beta 44 release."""
import json
import sys
import zipfile
from copy import copy
from pathlib import Path, PurePosixPath

from build_beta23 import PRIVATE_FILES, file_sha
from build_beta37 import HERE, original_patch, replace_one, windows
from build_beta44 import BASE_SHA as SHA43
from build_beta44 import NEW_JS as OLD_JS
from build_beta44 import OLDER, SHA37, SHA38, SHA39, SHA40, SHA41, SHA42
from ui_resume45 import patch_ui

BASE_SHA = "cc05699ca35b78b1c8e691df531e7b7b49951896f7a56a42eb587cb08f24c03b"
BASE = "v0.1.0-beta.44"
TAG = "v0.1.0-beta.45"
NEW_JS = "index-CEFd-v_U.support-beta45.js"


def patch_updater(original):
    src = original.decode("utf-8-sig").replace("\r\n", "\n")
    start, end = src.index("function Download-Archive("), src.index("function Extract-Archive(")
    src = src[:start] + (HERE / "resume45.ps1").read_text(encoding="utf8") + src[end:]
    src = replace_one(src, "'downloading' { return 'Téléchargement' }",
                      "'downloading' { if ($advice -eq 'En attente du réseau') { return $advice }; return 'Téléchargement' }")
    src = replace_one(src, "        Download-Archive $asset.browser_download_url $package",
                      """        $transferring=$true
        Download-Archive $asset.browser_download_url $package ($asset.digest.Substring(7)) $asset.size
        $transferring=$false""")
    src = replace_one(src, "        Start-FullRecovery", """        if ($transferring) { throw }
        Start-FullRecovery""")
    src = replace_one(src, "        Download-Archive $archive.browser_download_url $zip",
                      """        $hash=((Get-Content -LiteralPath $sha -Raw).Trim() -split '\\s+')[0].ToLowerInvariant()
        if ($archive.digest -cne ('sha256:'+$hash)) { throw 'Empreintes du paquet incompatibles.' }
        Download-Archive $archive.browser_download_url $zip $hash $archive.size""")
    for line in ("$releases=Invoke-RestMethod 'https://api.github.com/repos/aston76/DocPilot-Install/releases?per_page=20' -TimeoutSec 20",
                 "Invoke-WebRequest $checksum.browser_download_url -OutFile $sha -TimeoutSec 60"):
        src = replace_one(src, line, """$failures=0
    while ($true) {
        try {
            """ + line + """
            break
        } catch {
            if (!(Test-RetryNetwork $_.Exception)) { throw }
            $failures++
            Wait-ForNetwork $failures 0
        }
    }""")
    return src.replace("\n", "\r\n").encode("utf-8-sig")


def build(base, output, older):
    if file_sha(base) != BASE_SHA or (older and [file_sha(z) for z in older] != [*OLDER, SHA37, SHA38, SHA39, SHA40, SHA41, SHA42, SHA43]):
        raise ValueError("Unexpected Windows baseline")
    output.mkdir(exist_ok=True, parents=True)
    target = output / "DocPilot-Windows-portable.zip"
    pending = target.with_suffix(".pending")
    if {z.resolve() for z in [base, *older]} & {target.resolve(), pending.resolve()}:
        raise ValueError("Source package overlaps output")
    windows.BASE_TAG, windows.TAG = BASE, TAG
    windows.patch_modules = original_patch
    with zipfile.ZipFile(base) as old, zipfile.ZipFile(pending, "w") as new:
        if json.loads(old.read("version.json"))["version"] != BASE:
            raise ValueError("Unexpected version marker")
        previous = old.getinfo("web/assets/" + OLD_JS)
        bundle = patch_ui(old.read(previous).decode("utf-8")).encode("utf-8")
        updater = patch_updater(old.read("DocPilot-Update.ps1"))
        changed = {
            "web/index.html": replace_one(old.read("web/index.html").decode(), OLD_JS, NEW_JS).encode(),
            "DocPilot.exe": windows.patch_exe(old.read("DocPilot.exe")),
            "version.json": (json.dumps({"version": TAG}) + "\n").encode(),
            "DocPilot-Update.ps1": updater,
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
    (output / NEW_JS).write_bytes(bundle)
    print("Full package", target.stat().st_size, digest, flush=True)
    for path in [base, *older]:
        patch = windows.build_delta(path, target, output)
        print(patch.name, patch.stat().st_size, flush=True)


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]), list(map(Path, sys.argv[3:])))
