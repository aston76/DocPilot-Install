import http.server
import json
from pathlib import Path
import subprocess
import tempfile
import sys
import threading
import time

workspace = Path(sys.argv[1]).resolve()
asset = "index-CEFd-v_U.js"
document = {
    "id": 86, "status": "TO_VALIDATE", "original_filename": "test.pdf",
    "proposed_filename": "Fournisseur Test 13.08.26 CHF 12.34.pdf", "proposed_path": None,
    "legal_entity_id": 356, "legal_entity_name": "FedEx",
    "creditor_id": 2, "creditor_name": "ViniWine Sàrl", "invoice_date": "2026-08-13",
    "year": 2026, "amount_minor": 1234, "currency": "CHF", "invoice_number": "TEST-2026-01",
    "confidence": {"archive": {"detail": json.dumps({"document_type": "invoice"})}},
    "naming_choices": [], "dry_run": True,
}
destination = "Factures/FedEx/2026"
report = {}
calls = []
archive_ready = False
finished = threading.Event()

test_js = r"""
const results = [];
const runtimeErrors=[];
window.addEventListener("error", e=>runtimeErrors.push(String(e.error?.stack||e.message)));
window.addEventListener("unhandledrejection", e=>runtimeErrors.push(String(e.reason?.stack||e.reason)));
const assert = (condition, label) => {
  if (!condition) throw Error(label);
  results.push(label);
};
const waitFor = async (test, label) => {
  for (let i = 0; i < 200; i++) {
    const value = test();
    if (value) return value;
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  throw Error(label);
};
const button = pattern => Array.from(document.querySelectorAll("button")).find(b => pattern.test(b.textContent));
const traces = () => JSON.parse(localStorage.getItem("docpilot.workflow.log") || "[]");
try {
  await waitFor(() => document.querySelector("h1"), "DocPilot ne s’affiche pas");
  const transfer = new DataTransfer();
  transfer.items.add(new File(["%PDF-1.4 test"], "test.pdf", {type:"application/pdf"}));
  const event = name => new DragEvent(name,{dataTransfer:transfer,bubbles:true,cancelable:true});
  await waitFor(() => {
    const probe = event("dragover");
    document.querySelector("h1").dispatchEvent(probe);
    return probe.defaultPrevented;
  }, "Le gestionnaire de dépôt n’a pas été initialisé");
  const over = event("dragover");
  const drop = event("drop");
  document.querySelector("h1").dispatchEvent(over);
  document.querySelector("h1").dispatchEvent(drop);
  assert(over.defaultPrevented && drop.defaultPrevented, "Firefox intercepte le dépôt sur le tableau de bord");
  await waitFor(() => traces().some(x=>x.event==="import.result"), "Import multipart absent");
  assert(traces().filter(x=>x.event==="import.result").length===1,"Un seul import et trace de résultat");
  await waitFor(() => button(/ouvrir la fiche|ouvrir|voir la facture/i), "Fiche introuvable").then(b=>b.click());
  await waitFor(() => document.querySelector(".pilot-destination strong")?.textContent==="Factures/FedEx/2026", "Destination FedEx non affichée");
  assert(document.querySelector(".pilot-destination").textContent.includes("n’existe pas encore"),"Proposition et avertissement de création visibles");
  assert(button(/Valider en simulation/).disabled,"Validation bloquée tant que l’index est incomplet");
  await fetch("/test/archive-ready",{method:"POST"});
  button(/Vérifier de nouveau l’archive/).click();
  await waitFor(() => button(/Valider en simulation/) && !button(/Valider en simulation/).disabled,"Contrôle relancé sans déblocage");
  button(/Valider en simulation/).click();
  await waitFor(()=>traces().some(x=>x.event==="filing.result"),"Validation simulée non exécutée");
  assert(traces().some(x=>x.event==="filing.result" && x.simulation),"Classement simulé et résultat journalisé");
  assert(!JSON.stringify(traces()).includes("test.pdf"),"Les traces excluent les noms de fichiers");

  const target = document.querySelector("h1");
  const urlTransfer = new DataTransfer();
  urlTransfer.setData("text/uri-list", "https://example.invalid/");
  const urlDrop = new DragEvent("drop", {dataTransfer:urlTransfer,bubbles:true,cancelable:true});
  target.dispatchEvent(urlDrop);
  assert(!urlDrop.defaultPrevented, "Un simple lien reste un lien et ne déclenche pas d’import");

  const dropFiles = (names) => {
    const dataTransfer = new DataTransfer();
    for (const name of names) dataTransfer.items.add(new File(["%PDF-1.4 test"], name, {type:"application/pdf"}));
    const event = new DragEvent("drop",{dataTransfer,bubbles:true,cancelable:true});
    (document.querySelector(".pilot-simple-drop") || document.querySelector("h1")).dispatchEvent(event);
    return event;
  };
  assert(dropFiles(["multi-a.pdf","multi-b.pdf"]).defaultPrevented,"Dépôt de plusieurs fichiers accepté");
  assert(dropFiles(["ignored-busy.pdf"]).defaultPrevented,"Firefox ne navigue pas pendant un import en cours");
  await waitFor(()=>traces().filter(x=>x.event==="import.result").length===3,"Les deux fichiers attendus n’ont pas été importés");
  assert(traces().some(x=>x.event==="import.drop" && x.busy),"Le double dépôt est journalisé sans second lot");
  await waitFor(()=>document.querySelector(".pilot-simple-drop strong")?.textContent.includes("Glissez"),"L’import multiple ne s’est pas terminé");

  dropFiles(["unsupported-test.pdf"]);
  await waitFor(()=>traces().some(x=>x.event==="import.error" && x.httpStatus===415),"Erreur HTTP 415 absente du journal");
  await waitFor(()=>document.querySelector(".pilot-alert.error")?.textContent.includes("Fixture format refused"),"Erreur d’import absente de l’écran");
  await new Promise(resolve=>setTimeout(resolve,3200));
  assert(document.querySelector(".pilot-alert.error")?.textContent.includes("Fixture format refused"),"Le rafraîchissement de la liste conserve l’erreur d’import");

  await fetch("/test/confirmed-duplicate",{method:"POST"});
  const nav = Array.from(document.querySelectorAll("button")).find(b=>b.textContent.trim()==="Documents");
  nav.click();
  const dupFilter = await waitFor(()=>button(/^Doublons \(1\)$/),"Le doublon confirmé n’est pas compté");
  dupFilter.click();
  await waitFor(()=>document.querySelector(".pilot-quick-card"),"Le doublon confirmé n’est pas visible dans le filtre");
  assert(!button(/Valider et classer|Valider en simulation/),"Un doublon confirmé ne peut pas être classé depuis la liste");
  button(/Ouvrir \/ corriger/).click();
  await waitFor(()=>document.querySelector(".pilot-detail"),"Fiche du doublon indisponible");
  await waitFor(()=>document.querySelector(".pilot-detail")?.textContent.includes("Déjà reçue"),"État du doublon absent de la fiche");
  assert(!button(/Valider et classer|Valider en simulation/),"La fiche du doublon ne propose pas de validation");
} catch (error) {
  results.push("ECHEC : "+error.message);
  results.push([...document.querySelectorAll("button")].map(b=>b.textContent).join(" | ").slice(0,600));
}
await fetch("/test/result",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({results,runtimeErrors,traces:traces()})});
"""

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def send(self, value, kind="application/json", status=200):
        data = value if isinstance(value, bytes) else json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        route = self.path.split("?")[0]
        if route == "/":
            self.send(('<!doctype html><meta charset="utf-8"><div id="root"></div>'
                       '<script type="module" src="/assets/'+asset+'"></script>'
                       '<script type="module" src="/test.js"></script>').encode(), "text/html")
        elif route == "/assets/" + asset:
            self.send((workspace / asset).read_bytes(), "text/javascript")
        elif route == "/test.js":
            self.send(test_js.encode(), "text/javascript")
        elif route == "/api/v1/documents":
            self.send([self.document()])
        elif route == "/api/v1/documents/86":
            self.send(self.document())
        elif route.endswith("/86/quick-filing"):
            keys=("proposed_path","proposed_filename","legal_entity_id","creditor_id","invoice_date","amount_minor","currency")
            self.send(dict(path=destination,root="test",exists=False,expected={k:document[k] for k in keys}))
        elif route.endswith("/legal-entities"):
            self.send([{"id":356,"name":"FedEx","active":True}])
        elif route.endswith("/creditors"):
            self.send([{"id":2,"name":"ViniWine Sàrl","active":True}])
        elif route.endswith("/settings"):
            self.send({"storage_dry_run":True})
        elif route == "/api/v1/sync/status":
            self.send({"client":{"label":"Fixture NAS", "message":"Fixture isolated"},"files":[]})
        elif route == "/api/v1/processing":
            self.send({"jobs":[]})
        elif route == "/api/v1/workspace":
            self.send({"ready":True,"root":"Fixture archive","choices":[]})
        elif route.endswith("/diagnostics"):
            self.send({"document_id":86,"needs_action":False,"messages":[],"dates":[]})
        else:
            self.send({})

    def document(self):
        status = {"verification_complete":archive_ready, "matches":[]}
        confidence = {**document["confidence"],"archive_duplicate":{"detail":json.dumps(status)}}
        return {**document,"confidence":confidence}

    def do_POST(self):
        global archive_ready
        body = self.rfile.read(int(self.headers.get("Content-Length","0")))
        if self.path == "/api/v1/documents/upload":
            names = ("test.pdf", "multi-a.pdf", "multi-b.pdf", "unsupported-test.pdf", "ignored-busy.pdf")
            filename = next((name for name in names if f'filename="{name}"'.encode() in body), "unexpected")
            calls.append(["upload", filename, b"%PDF-1.4 test" in body])
            if filename == "unsupported-test.pdf":
                self.send({"detail":"Fixture format refused"},status=415)
            else:
                if filename == "multi-a.pdf":
                    time.sleep(0.3)
                self.send(self.document(),status=201)
        elif self.path == "/test/confirmed-duplicate":
            document.update(status="DUPLICATE", error_message="Synthetic duplicate")
            self.send({})
        elif self.path == "/test/archive-ready":
            archive_ready = True
            self.send({})
        elif self.path == "/api/v1/documents/86/validate":
            calls.append(["validate",archive_ready and document["proposed_path"]==destination])
            document.update(status="STORED",final_path=destination)
            self.send(self.document())
        elif self.path == "/test/result":
            report.update(json.loads(body))
            self.send({})
            finished.set()
        else:
            self.send({})

    def do_PATCH(self):
        self.rfile.read(int(self.headers.get("Content-Length","0")))
        self.send({})

    def do_PUT(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        document["proposed_path"] = payload.get("proposed_path")
        calls.append(["save_destination",document["proposed_path"]==destination])
        self.send(self.document())

with tempfile.TemporaryDirectory(prefix="docpilot-firefox-") as profile:
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        firefox = subprocess.Popen([r"C:\Program Files\Mozilla Firefox\firefox.exe","-headless","-no-remote","-profile",profile,"http://127.0.0.1:"+str(server.server_port)],creationflags=subprocess.CREATE_NO_WINDOW,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            if not finished.wait(35):
                report["results"] = ["ECHEC : Firefox n’a pas remonté le résultat"]
        finally:
            firefox.terminate()
            firefox.wait(timeout=8)
            server.shutdown()
report["api_calls"] = calls
(workspace / "docpilot-firefox-test.log").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
print(json.dumps(report,ensure_ascii=True,indent=2))
assert all(not line.startswith("ECHEC") for line in report["results"])
assert not report.get("runtimeErrors"), report.get("runtimeErrors")
assert calls == [
    ["upload", "test.pdf", True], ["save_destination", True], ["validate", True],
    ["upload", "multi-a.pdf", True], ["upload", "multi-b.pdf", True],
    ["upload", "unsupported-test.pdf", True],
], calls
