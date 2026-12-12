"""Reuse the verified Windows packager. Beta 36 changes only the UI and version."""
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "beta34"))
from beta34 import build_release as windows


def patch_ui(source):
    return subprocess.run(
        ["node", str(HERE / "patch_ui.cjs")], input=source.encode(),
        stdout=subprocess.PIPE, check=True
    ).stdout.decode()


def main(base, output, previous):
    windows.BASE_TAG = "v0.1.0-beta.35"
    windows.TAG = "v0.1.0-beta.36"
    windows.BASE_SHA = "05e4b560fde72f6f4d4f19f04b2793fd2d8779ac1dd16f1f69d1732e9d54b755"
    windows.OLD_ASSET = "index-CEFd-v_U.support-beta35.js"
    windows.NEW_ASSET = "index-CEFd-v_U.support-beta36.js"
    windows.patch_filing_ui = patch_ui
    previous_digests = [
        "7abb13d31d111e5ab58bc3541c7e7bf72bb5426a6333384465d81a3d5d06e440",
        "01d0dcb4d520fa486c1bf3df1d5530803931e924106d2d8ff4f863801cccd01d",
        "1cb9accbb2765cf63736919301402c4bf0f3951619a2b11586495a8d95383535",
    ]
    if previous and [windows.file_sha(f) for f in previous] != previous_digests:
        raise ValueError("Unexpected base package for direct update")
    windows.build(base, output)
    for earlier in previous:
        print(windows.build_delta(earlier, output / "DocPilot-Windows-portable.zip", output))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), list(map(Path, sys.argv[3:])))
