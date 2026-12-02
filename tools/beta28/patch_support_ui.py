"""Patch the verified Windows interface with a local, privacy-limited support client."""

from pathlib import Path


SUPPORT = r"""
const docPilotSupport = (() => {
  const root = "/api/v1/support/";
  const queue = [];
  const seen = new Map();
  let sending = false;
  let reportPanel;
  let fallback;
  const pendingKey = "docpilot.support.pending.v1";
  const validReference = value => typeof value === "string" && /^DP-[A-F0-9]{12}$/.test(value);
  const specs = {
    "import.error": ["import", "browser", "http_error"], "import.pdf_link": ["import", "drop", "pdf_link"],
    "import.empty_drop": ["import", "drop", "empty_drop"], "scan.error": ["scan", "scanner", "device_unavailable"],
    "archive.error": ["archive", "browser", "archive_incomplete"], "filing.error": ["filing", "browser", "http_error"],
    "filing.proposal_error": ["filing", "browser", "internal_error"],
    "filing.archive_blocked": ["filing", "browser", "archive_incomplete"],
    "ui.error": ["interface", "browser", "script_error"],
    "ui.unhandled_rejection": ["interface", "browser", "unhandled_rejection"],
    "support.manual": ["support", "manual", "user_report"]
  };

  function normalize(event, data = {}) {
    if (!Object.hasOwn(specs, event)) return null;
    const [stage, defaultSource, defaultCode] = specs[event];
    const payload = {event, stage, source: defaultSource, code: defaultCode};
    if (event === "import.error" && ["picker", "drop", "scanner"].includes(data.source)) payload.source = data.source;
    if (["scan.error", "archive.error"].includes(event) && ["network_error","timeout_10060"].includes(data.code)) payload.code = data.code;
    if (Number.isInteger(data.http_status) && data.http_status >= 400 && data.http_status <= 599) payload.http_status = data.http_status;
    else if (defaultCode === "http_error") payload.code = "network_error";
    if (event === "archive.error" && Number.isInteger(data.count) && data.count > 0) payload.count = Math.min(data.count, 1000);
    if (event === "ui.error") for (const field of ["line", "column"]) {
      if (Number.isInteger(data[field]) && data[field] > 0 && data[field] <= 10000000) payload[field] = data[field];
    }
    return payload;
  }

  async function request(path, body) {
    const options = {cache: "no-store", signal: AbortSignal.timeout(8000)};
    if (body) Object.assign(options, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)});
    const response = await fetch(root + path, options);
    if (!response.ok) throw Error("support_api");
    return await response.json();
  }
  function save() {
    try { sessionStorage.setItem(pendingKey, JSON.stringify(queue)); } catch {}
  }
  try {
    for (const item of JSON.parse(sessionStorage.getItem(pendingKey) || "[]").slice(-50)) {
      const payload = normalize(item.event, item);
      if (payload && item.event !== "support.manual") queue.push(payload);
    }
  } catch {}
  async function flush() {
    if (sending) return;
    sending = true;
    try {
      while (queue.length) {
        const receipt = await request("events", queue[0]);
        if (!validReference(receipt.reference)) break;
        queue.shift();
        save();
      }
    } catch {} finally { sending = false; }
  }
  function record(event, data = {}) {
    const payload = normalize(event, data);
    if (!payload) return;
    const key = JSON.stringify(payload);
    const now = Date.now();
    for (const [signature, time] of seen) if (now - time >= 4000) seen.delete(signature);
    if (seen.has(key)) return;
    seen.set(key, now);
    if (queue.length < 50) { queue.push(payload); save(); }
    void flush();
  }
  const observations = new Map();
  function observe(channel, payload, identity) {
    const key = payload ? JSON.stringify([payload, identity]) : "";
    if (observations.get(channel) === key) return;
    observations.set(channel, key);
    if (payload) record(channel === "archive" ? "archive.error" : "scan.error", payload);
  }
  // The local API owns scanner failures, including HTTP 200 results from its polls.
  // The browser can also observe a lost connection before the API answers.
  const transport = window.fetch.bind(window);
  const networkDown = new Set();
  window.fetch = async function(input, options) {
    let channel;
    try {
      const url = new URL(typeof input === "string" ? input : input.url, location.href);
      if (url.origin === location.origin) {
        if (/^\/api\/v1\/scanner(?:\/|$)/.test(url.pathname)) channel = "scan";
        if (/^\/api\/v1\/(?:archive\/sha256|documents\/\d+\/archive-verification)(?:\/|$)/.test(url.pathname)) channel = "archive";
      }
    } catch {}
    try {
      const result = await transport(input, options);
      if (channel) networkDown.delete(channel);
      return result;
    } catch (error) {
      if (channel && !networkDown.has(channel)) {
        networkDown.add(channel);
        record(channel + ".error", {code:"network_error"});
      }
      throw error;
    }
  };
  function archive(state) {
    if (!state || state.running) return;
    const examples = Array.isArray(state.scan_error_examples) ? state.scan_error_examples : [];
    const count = Number(state.scan_errors) || examples.length;
    if (!count && state.status !== "error") { observe("archive", null); return; }
    const timedOut = [state.scan_message, ...examples].some(value => typeof value === "string" && /\b10060\b/.test(value));
    observe("archive", {code: timedOut ? "timeout_10060" : "archive_incomplete", count}, state.last_scan || state.snapshot_at);
  }
  function workflow(event, data) {
    if (["import.error","filing.error","filing.proposal_error","filing.archive_blocked"].includes(event)) {
      if (event === "filing.archive_blocked" && data.verificationComplete === true) return;
      if ((event === "import.error" && data.httpStatus) || data.backendReported) return;
      record(event, {source:data.source, http_status:data.httpStatus});
    }
  }

  const uriFlavours = ["text/uri-list", "text/x-moz-url", "text/x-moz-url-data", "downloadurl"];
  function pdfLink(transfer) {
    const get = type => { try { return transfer?.getData(type) || ""; } catch { return ""; } };
    const pdfName = value => /\.pdf$/i.test(value.trim());
    const download = get("DownloadURL");
    if (/^application\/pdf:/i.test(download)) return true;
    const moz = get("text/x-moz-url").split(/\r?\n/);
    const urls = [...get("text/uri-list").split(/\r?\n/), moz[0], get("text/x-moz-url-data"), get("text/plain")];
    for (const candidate of urls) {
      try {
        const url = new URL(candidate.trim());
        if (!["https:", "http:", "file:", "blob:"].includes(url.protocol)) continue;
        if (pdfName(decodeURIComponent(url.pathname)) ||
            ["filename", "file", "name"].some(key => pdfName(url.searchParams.get(key) || "")) ||
            (candidate === moz[0] && pdfName(moz[1] || ""))) return true;
      } catch {}
    }
    return false;
  }
  function canDropLink(transfer) {
    return Array.from(transfer?.types || []).some(type => uriFlavours.includes(type.toLowerCase()));
  }

  function createPanel() {
    const dialog = document.createElement("dialog");
    dialog.className = "pilot-modal";
    dialog.id = "docpilot-support-dialog";
    dialog.setAttribute("aria-labelledby", "docpilot-support-title");
    dialog.style.cssText = "position:fixed;inset:0;margin:auto;max-width:min(30rem,calc(100vw - 2rem));max-height:85vh;overflow:auto";
    dialog.innerHTML = '<h2 id="docpilot-support-title">Signaler un problème</h2><p>Le support reçoit l’étape et le code technique de l’erreur. Les factures restent sur votre poste.</p><p role="status" aria-live="polite"></p><div class="pilot-modal-actions" style="flex-wrap:wrap"><button type="button" class="pilot-primary" data-action="report">Signaler le problème</button><button type="button" class="pilot-secondary" data-action="resolve" hidden>Le nouvel essai a réussi</button><button type="button" class="pilot-secondary" data-action="close">Fermer</button></div>';
    document.body.appendChild(dialog);
    const status = dialog.querySelector('[role="status"]');
    const report = dialog.querySelector('[data-action="report"]');
    const resolve = dialog.querySelector('[data-action="resolve"]');
    const close = dialog.querySelector('[data-action="close"]');
    const showResolve = show => {
      resolve.hidden = !show;
      resolve.style.display = show ? "" : "none";
    };
    let reference, busy = false, timer, revision = 0;
    function display(value) {
      if (!validReference(value.reference)) {
        reference = null;
        report.textContent = "Signaler le problème";
        status.textContent = "Aucun signalement enregistré sur ce poste.";
        showResolve(false);
        return;
      }
      reference = value.reference;
      report.textContent = "Signaler un autre problème";
      status.textContent = "Référence " + reference + ". " +
        (value.delivered === true ? "Reçu par le support." : value.configured === false ? "Enregistré sur ce poste. La transmission au support reste à configurer." : "Enregistré sur ce poste. Réception par le support en attente.") +
        (value.resolved === true ? " Votre nouvel essai a été confirmé." : "");
      showResolve(value.resolved !== true);
    }
    async function refresh() {
      if (busy || !dialog.open) return;
      const current = ++revision;
      try {
        const result = await request("status" + (reference ? "?reference=" + encodeURIComponent(reference) : ""));
        if (current === revision && (!reference || result.reference === reference)) display(result);
      } catch {
        if (current === revision) status.textContent = (reference ? "Référence " + reference + ". " : "") + "État du signalement indisponible. Vérifiez que DocPilot est démarré.";
      }
    }
    async function act(kind) {
      if (busy || (kind === "resolve" && !reference)) return;
      ++revision; busy = true; report.disabled = resolve.disabled = true;
      status.textContent = "Enregistrement en cours…";
      try {
        const receipt = kind === "resolve" ? await request("resolve", {reference}) : await request("events", normalize("support.manual"));
        if (!validReference(receipt.reference)) throw Error("invalid_reference");
        reference = receipt.reference;
        status.textContent = "Référence " + reference + ". Vérification de la réception…";
        busy = false;
        await refresh();
      } catch {
        status.textContent = (reference ? "Référence " + reference + ". " : "") + "Enregistrement non confirmé. Réessayez quand DocPilot répond.";
      } finally { busy = false; report.disabled = resolve.disabled = false; }
    }
    report.onclick = () => void act("report");
    resolve.onclick = () => void act("resolve");
    close.onclick = () => dialog.close();
    dialog.addEventListener("close", () => { ++revision; clearInterval(timer); });
    return () => {
      if (dialog.open) return;
      reference = null; showResolve(false); status.textContent = "Recherche du dernier signalement…";
      dialog.showModal();
      void refresh();
      timer = window.setInterval(refresh, 5000);
    };
  }
  function open() {
    if (!reportPanel) reportPanel = createPanel();
    reportPanel();
  }
  function checkFallback() {
    if (!document.body) return;
    const hasMenu = document.getElementById("docpilot-support-button");
    if (hasMenu) { fallback?.remove(); fallback = null; return; }
    if (fallback) return;
    fallback = document.createElement("button");
    fallback.type = "button"; fallback.dataset.docpilotSupport = ""; fallback.className = "pilot-secondary";
    fallback.textContent = "Signaler un problème";
    fallback.style.cssText = "position:fixed;bottom:1rem;right:1rem;z-index:1000";
    fallback.onclick = open;
    document.body.appendChild(fallback);
  }
  window.addEventListener("error", event => {
    if (!event.message && !event.error) return;
    const own = [...document.scripts].some(script => script.type === "module" && script.src === event.filename && new URL(script.src,location.href).origin === location.origin);
    record("ui.error", own ? {line:event.lineno, column:event.colno} : {});
    window.setTimeout(checkFallback, 0);
  });
  window.addEventListener("unhandledrejection", () => { record("ui.unhandled_rejection"); window.setTimeout(checkFallback, 0); });
  window.addEventListener("online", flush);
  window.setInterval(flush, 30000);
  window.setTimeout(checkFallback, 2000);
  window.addEventListener("docpilot-support-mounted", () => {fallback?.remove(); fallback = null;});
  void flush();
  return {open, record, workflow, archive, pdfLink, canDropLink};
})();
"""


def replace_once(bundle, old, new):
    if bundle.count(old) != 1:
        raise ValueError(f"Unexpected Windows support patch anchor: {old[:85]}")
    return bundle.replace(old, new, 1)


def patch_support_ui(bundle):
    bundle = bundle.replace("\r\n", "\n")
    change = replace_once
    anchor = 'function docPilotWorkflowLog(event,data={}){'
    bundle = change(bundle, anchor, anchor + '\n docPilotSupport.workflow(event,data);')
    anchor = 'nav("history", "Historique", "history")'
    bundle = change(bundle, anchor, anchor + ',\n        o.jsx("button", {type:"button", id:"docpilot-support-button", ref:button=>{if(button)window.dispatchEvent(new Event("docpilot-support-mounted"));}, className:"wine-nav-link", onClick:docPilotSupport.open, children:"Signaler un problème"})')
    anchor = 'const dragOver=event=>{\n  if(!isFileDrag(event))return;'
    bundle = change(bundle, anchor, 'const dragOver=event=>{\n  if(!isFileDrag(event) && !docPilotSupport.canDropLink(event.dataTransfer))return;')
    anchor = 'const drop=event=>{\n  if(!isFileDrag(event))return;'
    bundle = change(bundle, anchor, '''const drop=event=>{
  if(!event.dataTransfer?.files?.length && docPilotSupport.pdfLink(event.dataTransfer)){
    event.preventDefault();event.stopPropagation();S(false);
    O("Ce dépôt contient un lien vers un PDF. Enregistrez le PDF dans Téléchargements, puis cliquez sur « Importer un fichier » et « Choisir un document ».");
    docPilotSupport.record("import.pdf_link");return;
  }
  if(!isFileDrag(event))return;''')
    bundle = change(bundle, 'if(!files.length){O("Le navigateur', 'if(!files.length){docPilotSupport.record("import.empty_drop");O("Le navigateur')
    # Preserve the server's receipt on exceptions, without persisting it in the old workflow log.
    anchor = 'throw u.detail=a,u.status=r.status,u'
    bundle = change(bundle, anchor, 'throw u.detail=a,u.status=r.status,u.supportReported=!!r.headers?.get?.("X-DocPilot-Support-Reference"),u')
    anchor = 'docPilotWorkflowLog("filing.error",{id:l.id,httpStatus:Number(error.status)||null})'
    bundle = change(bundle, anchor, 'docPilotWorkflowLog("filing.error",{id:l.id,httpStatus:Number(error.status)||null,backendReported:!!error.supportReported})')
    anchor = 'throw Error(typeof proposal.detail === "string" ? proposal.detail : "Impossible de proposer un dossier de classement.");'
    bundle = change(bundle, anchor, 'const issue = ' + anchor[len("throw "):] + ' issue.supportReported=!!response.headers?.get?.("X-DocPilot-Support-Reference"); throw issue;')
    anchor = '.catch(()=>{if(active)docPilotWorkflowLog("filing.proposal_error",{id:l.id});});'
    bundle = change(bundle, anchor, '.catch(error=>{if(active)docPilotWorkflowLog("filing.proposal_error",{id:l.id,backendReported:!!error.supportReported});});')
    anchor = 'if (!session.active) return;\n        setState(result);'
    bundle = change(bundle, anchor, 'if (!session.active) return;\n        if (!["blocked","partial","error"].includes(result.phase)) docPilotSupport.archive(result);\n        setState(result);')
    anchor = 'if(active){setState(result);if(previous&&!result.running)'
    bundle = change(bundle, anchor, 'if(active){docPilotSupport.archive(result);setState(result);if(previous&&!result.running)')
    if __package__:
        from .patch_action_update_ui import patch_action_update_ui
    else:
        from patch_action_update_ui import patch_action_update_ui
    return patch_action_update_ui(SUPPORT + "\n" + bundle)


if __name__ == "__main__":
    import sys

    source, target = map(Path, sys.argv[1:])
    target.write_text(patch_support_ui(source.read_text(encoding="utf-8")), encoding="utf-8")
