"""Exercise actual Chromium canvas output and offline recovery on an entirely intercepted local origin."""
import argparse
import base64
import io
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
COLORS = set(bytes.fromhex(s) for s in (
    "F4F6F7","FFFFFF","D5DCE0","B8C4CA","687980","263540",
    "29444F","457987","E2ECEE","75424B","F4E2E3","354F5C",
))
TEST_PAGE = """<!doctype html><meta charset=utf-8><style>
*{box-sizing:border-box}body{margin:0;font:16px Arial}.app-shell{display:flex;height:100vh}
aside{width:180px;background:#263540;padding:14px}button{display:block;padding:8px;margin:6px;width:90%}
main{padding:18px;flex:1}.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px}.panel{padding:13px;border:1px solid #999}
.pdf-pane{height:230px}iframe{width:100%;height:180px}input{height:38px;width:90%}
.banner-error{height:38px;padding:9px;margin:8px 0}dialog{width:80vw;height:60vh}</style>
<div id=root><div class=app-shell><aside class=sidebar><button>Tableau de bord</button><button>Documents</button>
<button>Importer un fichier</button><button>Scanner une facture</button></aside><main><h1>4477_ZEBRA_PRIVEE.pdf</h1>
<div class=grid><section class=panel><h2>Aperçu du PDF</h2><div class=pdf-pane><iframe srcdoc="<h1>WATERMARK_ZEBRA_PRIVE</h1>"></iframe></div></section>
<section class=panel><h2>Confirmer le dossier</h2><label>Fournisseur</label><input value=IDENTITE_PRIVEE_AUTRUCHE>
<p>FACTURE_DEMONSTRATION_893_765_CHF</p><button>Valider et classer</button></section></div></main></div></div>
<script src=/screens.js></script>"""
PRIVATE = ["ZEBRA", "PRIVEE", "PRIVE", "AUTRUCHE", "WATERMARK", "893_765", "4477_", "CHEMIN"]


def image_bytes(frame):
    assert set(frame) == {"age_ms","image"} and type(frame["age_ms"]) is int and 0 <= frame["age_ms"] <= 120000
    content = base64.b64decode(frame["image"],validate=True)
    assert len(content) <= 65536
    with Image.open(io.BytesIO(content)) as pic:
        assert pic.format == "PNG" and pic.size == (800,500)
        assert set(pic.convert("RGBA").getchannel("A").getextrema()) == {255}
        derived=set(bytes(c) for _,c in pic.convert("RGB").getcolors(100))
        assert derived <= COLORS, [c.hex() for c in derived-COLORS][:20]
        rgb=pic.convert("RGB")
        for point,want in [((0,0),"29444F"),((799,25),"29444F"),((0,26),"F4F6F7"),((0,480),"B8C4CA"),((799,499),"E2ECEE")]:
            assert rgb.getpixel(point)==tuple(bytes.fromhex(want))
    return content


def run(export):
    source=(ROOT/"support_screens.js").read_text(encoding="utf-8")
    source += "\nwindow.testIncident=id=>docPilotScreens.onIncident(id);docPilotScreens.install();"
    with sync_playwright() as pw:
        exe=os.environ.get("DOCPILOT_TEST_BROWSER_EXECUTABLE")
        browser=pw.chromium.launch(executable_path=exe,args=["--disable-background-networking"],headless=True)
        context=browser.new_context(viewport={"width":1040,"height":680})
        context.add_init_script("""window.__painted=[]; const original=CanvasRenderingContext2D.prototype.fillText;
            CanvasRenderingContext2D.prototype.fillText=function(t,...xs){window.__painted.push(t);return original.call(this,t,...xs)};
            CanvasRenderingContext2D.prototype.drawImage=function(){throw Error('Source images must never be read')};""")
        calls=[]; mode=["offline"]
        def route(r):
            u=urlsplit(r.request.url)
            if u.hostname!="127.0.0.1":raise AssertionError("Unexpected destination")
            if u.path=="/screens.js":return r.fulfill(content_type="text/javascript; charset=utf-8",body=source)
            if u.path=="/":return r.fulfill(content_type="text/html; charset=utf-8",body=TEST_PAGE)
            if u.path=="/api/v1/support/screens":
                data=r.request.post_data_json
                assert set(data)=={"event_id","frames"} and 1<=len(data["frames"])<=3
                calls.append(data)
                if mode[0]=="offline":return r.fulfill(status=503,json={"error":"unavailable"})
                return r.fulfill(status=200,json={"event_id":str(uuid4()) if mode[0]=="wrong_id" else data["event_id"],"stored":mode[0] in {"ok","wrong_id"}})
            return r.fulfill(status=404,body="")
        context.route("**/*",route)
        page=context.new_page();page.goto("http://127.0.0.1:8765/",wait_until="load")
        page.wait_for_function("window.__painted.length>0")
        assert not calls
        page.evaluate("""() => {document.querySelector('main').insertAdjacentHTML('afterbegin','<div class="banner-error" role="alert">CHEMIN_PRIVE</div>')}""")
        id1=str(uuid4())
        with page.expect_response(lambda r:r.url.endswith("/api/v1/support/screens")):
            assert page.evaluate("id=>testIncident(id)",id1)
        assert calls[0]["event_id"]==id1 and len(calls[0]["frames"])>=2
        frames=calls[0]["frames"]; assert [f["age_ms"] for f in frames] == sorted([f["age_ms"] for f in frames],reverse=True)
        before=image_bytes(frames[-1])
        for frame in frames:image_bytes(frame)
        if export:export.write_bytes(before)
        key="docpilot.support.masked.1."+id1
        assert page.evaluate("key=>JSON.parse(localStorage.getItem(key)).frames.length",key)==len(frames)
        assert page.evaluate("id=>testIncident(id)",id1)
        mode[0]="no_ack"
        with page.expect_response(lambda r:r.url.endswith("/api/v1/support/screens")):page.reload(wait_until="load")
        assert page.evaluate("key=>!!JSON.parse(localStorage.getItem(key)).frames",key)
        mode[0]="wrong_id"
        with page.expect_response(lambda r:r.url.endswith("/api/v1/support/screens")):page.evaluate("window.dispatchEvent(new Event('online'))")
        assert page.evaluate("key=>!!JSON.parse(localStorage.getItem(key)).frames",key)
        mode[0]="ok"
        with page.expect_response(lambda r:r.url.endswith("/api/v1/support/screens")):page.evaluate("window.dispatchEvent(new Event('online'))")
        page.wait_for_function("key=>JSON.parse(localStorage.getItem(key)).sent===true",arg=key)
        assert "frames" not in json.loads(page.evaluate("key=>localStorage.getItem(key)",key))
        assert all(item==calls[0] for item in calls)
        # Same layout, completely different secrets and embedded pixels. The supported output must be identical.
        page.evaluate("""() => {document.querySelector('main').insertAdjacentHTML('afterbegin','<div role="alert" class="banner-error">PRIVATE CHANGED</div>');
          document.querySelector('h1').textContent='OTHER_SECRET.pdf';document.querySelector('input').value='SECRET REPLACED';
          document.querySelector('p').textContent='OTHER_SECRET_VALUE';document.querySelector('iframe').srcdoc='<h1>CHANGED PIXELS</h1>';}""")
        id2=str(uuid4())
        with page.expect_response(lambda r:r.url.endswith("/api/v1/support/screens")):assert page.evaluate("id=>testIncident(id)",id2)
        assert calls[-1]["event_id"]==id2 and image_bytes(calls[-1]["frames"][-1])==before
        texts=page.evaluate("window.__painted.join(' ')").upper()
        assert not any(word in texts for word in PRIVATE+["SECRET","CHANGED","PRIVATE"])
        assert "APERÇU MASQUÉ" in texts and "CONFIRMER LE DOSSIER" in texts
        # The network failure can precede React's visible alert by one paint.
        page.evaluate("document.querySelector('[role=alert]').remove()")
        late_id=str(uuid4())
        with page.expect_response(lambda r:r.url.endswith("/api/v1/support/screens")):
            assert page.evaluate("""id=>{
              const recorded=testIncident(id);setTimeout(()=>{
                document.querySelector('main').insertAdjacentHTML('afterbegin','<div role="alert" class="banner-error">LATE PRIVATE ERROR</div>');
              },30);return recorded;
            }""",late_id)
        assert calls[-1]["event_id"]==late_id and image_bytes(calls[-1]["frames"][-1])==before
        # Open help in a separate tab and confirm the dialog contents are never painted.
        isolated=context.new_page()
        isolated.goto("http://127.0.0.1:8765/",wait_until="load")
        isolated.evaluate("document.querySelector('main').insertAdjacentHTML('beforeend','<dialog open id=docpilot-support-dialog>PRIVATE CHAT</dialog>')")
        old_count=len(calls)
        # Prior clean frames may be sent, but no drawing can happen while the dialog is open.
        drawn=isolated.evaluate("window.__painted.length")
        isolated.evaluate("id=>testIncident(id)",str(uuid4()))
        assert isolated.evaluate("window.__painted.length")==drawn
        assert not page.evaluate("()=>testIncident('not-a-uuid')")
        assert len(calls) <= old_count+1
        browser.close()
    print("PASS. Browser-generated masked PNG, stable private geometry, local persistence, strict receipts, retries, dialog exclusion and correlation.")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--export",type=Path)
    run(parser.parse_args().export)
