"""Rebuild Windows beta 47 from the verified public beta 46 package."""
import hashlib,json,sys
from pathlib import Path
from build_beta37 import windows as w
import build_confirmations,build_supplier_index
version_patch=w.patch_modules
def modules(pyz):
    return version_patch(build_confirmations.patch(build_supplier_index.patch(pyz)))
def ui(source):
    for start,end,text in reversed(json.loads(Path(__file__).with_name("ui47.json").read_text(encoding="utf8"))):
        source=source[:start]+text+source[end:]
    if hashlib.sha256(source.encode()).hexdigest()!="51c612af6c30b7a9cceeca8145143a0edd1bd8807f1608f258eb779be6ad2cd5":
        raise ValueError("Unexpected bundle")
    return source
w.BASE_TAG="v0.1.0-beta.46"
w.TAG="v0.1.0-beta.47"
w.BASE_SHA="94fa27c81fb8537fc7f66f2df793e7d3516f58f5426c9ac086a5ac9c8f751fed"
w.OLD_ASSET="index-CEFd-v_U.support-beta46.js"
w.NEW_ASSET=w.OLD_ASSET.replace("46","47")
w.patch_modules=modules
w.patch_filing_ui=ui
if __name__=="__main__":
    w.build(Path(sys.argv[1]),Path(sys.argv[2]))

