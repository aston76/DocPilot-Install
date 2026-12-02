"""Generate incremental packages for consecutive Windows releases and patch the updater."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import zipfile

HERE = Path(__file__).resolve().parent
REQUIRED = {"Install-DocPilot.ps1", "DocPilot.exe", "web/index.html", "version.json"}


def digest_file(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def build_delta(old_zip, new_zip, output):
    with zipfile.ZipFile(old_zip) as old, zipfile.ZipFile(new_zip) as new:
        source = json.loads(old.read("version.json"))["version"]
        target = json.loads(new.read("version.json"))["version"]
        if source == target or not all(
            re.fullmatch(r"v\d+\.\d+\.\d+(?:-beta\.\d+)?", v) for v in (source, target)
        ):
            raise ValueError("Invalid release pair")
        before = {e.filename: e for e in old.infolist() if not e.is_dir()}
        after = {e.filename: e for e in new.infolist() if not e.is_dir()}
        if before.keys() - after.keys() or not REQUIRED <= after.keys():
            raise ValueError(
                "Use a full update for a removal or a change of package layout"
            )
        path = output / f"DocPilot-from-{source}.zip"
        stable = []
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as patch:
            for name in sorted(after):
                content = new.read(name)
                if name in REQUIRED or name not in before or content != old.read(name):
                    patch.writestr(name, content)
                else:
                    stable.append([name, hashlib.sha256(content).hexdigest()])
            manifest = {
                "schema": 1,
                "source": source,
                "target": target,
                "unchanged": stable,
                "full_sha256": digest_file(new_zip),
            }
            patch.writestr(
                "docpilot-delta.json", json.dumps(manifest, separators=(",", ":"))
            )
        return path


def patch_updater(original):
    script = original.decode("utf-8-sig").replace("\r\n", "\n")
    anchor = "function Version-Key("
    start = script.index("    if($PortableArchive){\n        Copy-Item")
    end = script.index("    if($PortableArchive){\n        $release=", start)
    body = script[start:end]
    replacement = (
        """    $files=Join-Path $temp 'files'
    $usedDelta=$false
    if(-not $PortableArchive -and $current){
        $usedDelta=Get-VerifiedDelta $release $current $target $temp $files
    }
    if ($usedDelta) {
        $expected=$archive.digest.Substring(7)
    } else {
"""
        + body
        + "    }\n"
    )
    script = script[:start] + replacement + script[end:]
    if script.count(anchor) != 1:
        raise ValueError("Updater anchor missing")
    script = script.replace(
        anchor,
        (HERE / "Get-VerifiedDelta.ps1").read_text(encoding="utf-8") + "\n" + anchor,
    )
    return script.replace("\n", "\r\n").encode("utf-8-sig")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("base", type=Path)
    p.add_argument("target", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    print(build_delta(args.base, args.target, args.output))
