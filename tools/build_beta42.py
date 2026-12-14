"""Build beta 42 from the official beta 41 archive."""
import sys
from pathlib import Path
from build_beta41 import file_sha, original_patch, windows, OLDER, SHA37, SHA38, SHA39, BASE_SHA as SHA40
from build_local_checks import patch, patch_ui, ASSET

BASE_SHA = "2a2dfc4d18366116c03071f4e79480f4d37af0ea83b1696407acea655e0cc43d"
BASE = "v0.1.0-beta.41"
TAG = "v0.1.0-beta.42"
OLD_JS = ASSET
NEW_JS = ASSET.replace("beta41","beta42")


def patch_modules(pyz):
    return patch(original_patch(pyz))


def build(base, output, older):
    if older and [file_sha(path) for path in older] != [*OLDER, SHA37, SHA38, SHA39, SHA40]:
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
