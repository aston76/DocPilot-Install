"""Build the published portable archive from the verified public beta.24."""
from copy import copy
import hashlib
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS.parent))
import build_beta24
from build_beta23 import PRIVATE_FILES

TAG = "v0.1.0-beta.25"

BASE, OUTPUT = map(lambda value: Path(value).resolve(), sys.argv[1:])
OUTPUT.mkdir(parents=True, exist_ok=True)
RELEASE = OUTPUT / "DocPilot-Windows-portable.zip"
ASSET = "index-CEFd-v_U.js"
NEW_ASSET = "index-CEFd-v_U.workflow-20261130.js"
expected_base = "a4e319c07d00296a109de285f4a4e8fd0089345e8c0e1473539893aed694a164"
expected_html = "ed91bb47aae6a3ecb7f830e4fd44101c5ba087a0a0b1e38328dd9af485aa217e"
expected_js = "f2f0b164231e33c36b834bf5723e89a996492b6b2dcf89653aa8d16e8ef6ef98"
expected_fix = "d95eb7fd6764fbaf99f4f13d75b404c40810a75fbe6975edfbd83b0ac42b8fd3"

def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

assert digest(BASE) == expected_base, "Unexpected base ZIP"
partial = RELEASE.with_suffix(".zip.pending")
with ZipFile(BASE) as original:
    manifest = original.infolist()
    names = original.namelist()
    assert len(set(names)) == len(names), "Duplicate ZIP paths"
    for name in names:
        if (PurePosixPath(name).name in PRIVATE_FILES
                or name.endswith((".der", ".dpapi", ".log"))
                or name.startswith("scanner/certificates/")):
            raise ValueError(f"Local file in source ZIP: {name}")
    [index] = [name for name in names if name.endswith("web/index.html")]
    root = index.removesuffix("web/index.html")
    primary = root + "web/assets/" + ASSET
    updated = root + "web/assets/" + NEW_ASSET
    marker = root + "version.json"
    main = root + "DocPilot.exe"
    assert main in names and updated not in names
    index_data = original.read(index)
    assert hashlib.sha256(index_data).hexdigest() == expected_html
    assert hashlib.sha256(original.read(primary)).hexdigest() == expected_js
    with TemporaryDirectory(prefix="docpilot-beta25-build-") as temp:
        stage = Path(temp)
        assets = stage / "web" / "assets"
        assets.mkdir(parents=True)
        (assets / ASSET).write_bytes(original.read(primary))
        (assets.parent / "index.html").write_bytes(index_data)
        subprocess.run(["node", str(TOOLS / "patch_workflow.mjs"), str(stage), str(stage)], check=True)
        patch = (stage / ASSET).read_bytes()
    assert hashlib.sha256(patch).hexdigest() == expected_fix, "Unexpected patched asset"
    (OUTPUT / ASSET).write_bytes(patch)
    old_ref = b"/assets/index-CEFd-v_U.js?v=automatic-index-beta20"
    new_ref = b"/assets/index-CEFd-v_U.workflow-20261130.js"
    assert index_data.count(old_ref) == 1
    new_html = index_data.replace(old_ref, new_ref)
    new_marker = ('{"version": "' + TAG + '"}\n').encode("ascii")
    build_beta24.TAG = TAG
    updated_executable = build_beta24.rewrite_executable(original.read(main))
    with ZipFile(partial, "w", ZIP_DEFLATED, compresslevel=3) as candidate:
        for member in manifest:
            if member.filename == index:
                candidate.writestr(index, new_html)
            elif member.filename == marker:
                candidate.writestr(marker, new_marker)
            elif member.filename == main:
                candidate.writestr(main, updated_executable)
            elif member.is_dir():
                candidate.writestr(copy(member), b"")
            else:
                with original.open(member) as src, candidate.open(copy(member), "w") as dst:
                    shutil.copyfileobj(src, dst, 1024 * 1024)
        if marker not in names:
            candidate.writestr(marker, new_marker)
        candidate.writestr(updated, patch)
    with ZipFile(partial) as candidate:
        assert candidate.testzip() is None
        assert set(candidate.namelist()) == set(names) | {updated, marker}
        for member in manifest:
            if member.filename not in (marker, index, main):
                check = candidate.getinfo(member.filename)
                assert (check.CRC,check.file_size) == (member.CRC,member.file_size), member.filename
        assert candidate.read(index) == new_html
        assert candidate.read(marker) == new_marker
        assert candidate.read(updated) == patch
        assert candidate.read(main) == updated_executable
partial.replace(RELEASE)
checksum = digest(RELEASE)
RELEASE.with_suffix(".zip.sha256").write_text(f"{checksum}  {RELEASE.name}\n", encoding="ascii")
print(f"Verified beta.25 {RELEASE.stat().st_size} bytes sha256={checksum}")
