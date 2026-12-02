"""Add incident-bound, entirely local interactive help to the verified .28 bundle."""
import json
from pathlib import Path

from .patch_surfaces import patch_surfaces

HERE = Path(__file__).resolve().parent


def change(bundle, old, new):
    if bundle.count(old) != 1:
        raise ValueError(f"Unexpected contextual support anchor: {old[:100]!r}")
    return bundle.replace(old, new, 1)


def section(bundle, start, end, replacement):
    a = bundle.index(start)
    b = bundle.index(end, a)
    return change(bundle, bundle[a:b], replacement)


def patch_ui(bundle):
    bundle = bundle.replace("\r\n", "\n")
    css = json.dumps((HERE / "support_dialog.css").read_text(encoding="utf-8"), ensure_ascii=False)
    screens = (HERE / "support_screens.js").read_text(encoding="utf-8") + "\ndocPilotScreens.install();\n"
    runtime = (HERE / "support_context.js").read_text(encoding="utf-8")
    dialog = (HERE / "support_dialog.js").read_text(encoding="utf-8")
    mount = 'const dpHelpStyle = document.createElement("style"); dpHelpStyle.textContent = ' + css + '; document.head.appendChild(dpHelpStyle);\n'
    bundle = change(bundle, "const docPilotSupport = (() => {", mount + screens + runtime + "\n" + dialog + "\nconst docPilotSupport = (() => {")
    bundle = section(bundle, "  const root = \"/api/v1/support/\";", "  const specs = {", "  let fallback;\n")
    bundle = section(bundle, "  async function request(path, body)", "  const observations = new Map();", """
  function record(event, data = {}) {
    const payload = normalize(event, data);
    return payload ? docPilotContext.record(payload) : null;
  }
""")
    bundle = section(bundle, "  function observe(channel, payload, identity)", "  function archive(state)", """
  function observe(channel, payload, identity) {
    const key = payload ? JSON.stringify([payload, identity]) : "";
    const previous = observations.get(channel);
    if (previous?.key === key) return previous.item;
    const item = payload ? record(channel === "archive" ? "archive.error" : "scan.error", payload) : null;
    observations.set(channel,{key,item});
    return item;
  }
""" + (HERE / "support_transport.js").read_text(encoding="utf-8") + "\n")
    bundle = change(bundle, 'if (!state || state.running) return;', 'if (!state || state.running || docPilotContext.from(state)) return;')
    bundle = change(bundle, 'observe("archive", {code: timedOut ? "timeout_10060" : "archive_incomplete", count}, state.last_scan || state.snapshot_at);',
                    'docPilotContext.bind(state, observe("archive", {code: timedOut ? "timeout_10060" : "archive_incomplete", count}, state.last_scan || state.snapshot_at));')
    bundle = change(bundle, "      record(event, {source:data.source, http_status:data.httpStatus});", "      return record(event, {source:data.source, http_status:data.httpStatus});")
    bundle = section(bundle, "  function createPanel() {", "  function checkFallback() {", '  function open() { docPilotContext.open(null, "unknown"); }\n')
    bundle = change(bundle, '  window.addEventListener("online", flush);\n  window.setInterval(flush, 30000);\n  window.setTimeout(checkFallback, 2000);', '  window.setTimeout(checkFallback, 2000);')
    bundle = change(bundle, '  void flush();\n  return {open, record, workflow, archive, pdfLink, canDropLink};', '  return {open, record, workflow, archive, pdfLink, canDropLink};')
    bundle = change(bundle, 'u.supportReported=!!r.headers?.get?.("X-DocPilot-Support-Reference"),u', 'u.supportReported=!!docPilotContext.from(r),docPilotContext.bind(u,r)')
    bundle = change(bundle, 'issue.supportReported=!!response.headers?.get?.("X-DocPilot-Support-Reference"); throw issue;', 'issue.supportReported=!!docPilotContext.from(response); throw docPilotContext.bind(issue,response);')
    bundle = change(bundle, 'box.querySelector("[data-support]").onclick=()=>docPilotSupport.open();',
                    'box.querySelector("[data-support]").onclick=()=>box.dpIssue ? docPilotContext.open(box.dpIssue,"interface") : docPilotSupport.open();')
    bundle = change(bundle, 'function tell(message, label, next, progress, force=true)', 'function tell(message, label, next, progress, force=true, occurrence=null)')
    bundle = change(bundle, '    if (status.textContent!==message)', '    box.dpIssue=occurrence;\n    if (status.textContent!==message)')
    bundle = change(bundle, 'if(!response.ok && response.status!==423) throw Error("Vérification indisponible");',
                    'if(!response.ok && response.status!==423) throw docPilotContext.bind(Error("Vérification indisponible"),response);')
    bundle = change(bundle, '    } catch {\n      tell("DocPilot ne répond pas à la vérification', '    } catch (error) {\n      const occurrence=docPilotContext.from(error) || docPilotContext.record({event:"ui.error",stage:"interface",source:"browser",code:"network_error"});\n      tell("DocPilot ne répond pas à la vérification')
    bundle = change(bundle, 'reste en attente.","Réessayer",()=>void check(gesture.run,gesture.target,gesture.native));',
                    'reste en attente.","Réessayer",()=>void check(gesture.run,gesture.target,gesture.native),undefined,true,occurrence);')
    return patch_surfaces(bundle)
