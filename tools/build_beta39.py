"""Beta 39 UI on top of the published, verified beta 38 package."""
import json
import marshal
import struct
import sys
import zlib
from pathlib import Path

from build_beta23 import file_sha
from build_beta37 import replace_one, windows
from build_beta38 import BASE_SHA as SHA37
from build_beta38 import OLDER, gate_source, read

BASE_SHA = "15cf5116ae8bccb911520a82ffb8808c9dd2eae4e0dd98d3f3f4a13fb1567bca"
patch_version = windows.patch_modules


def patch_ui(src):
    def change(before, after):
        nonlocal src
        src = replace_one(src, before, after)

    # Display-only controls can safely bypass the gesture version gate.
    change('const bypass = "#docpilot-support-dialog', 'const bypass = "[data-dp-filing-view],#docpilot-support-dialog')
    change('o.jsx(ThemeSwitch,{}),o.jsx(AppUpdateButton,{})',
           'o.jsx(FilingProgressDialog,{}),o.jsx(ThemeSwitch,{}),o.jsx(AppUpdateButton,{})')
    change('async function dpCheck(doc,quick=false){', 'async function dpCheck(doc,quick=false,flow=null){')
    change(' const [remote,current]=await Promise.all([dpConnection(doc.id),F.document(doc.id)]);',
           ''' flow?.at(2,doc);
 const [remote,current]=await Promise.all([
   dpConnection(doc.id).then(remote=>{
     if(remote.configured&&!remote.interrupted)flow?.at(3);
     return remote;
   }),F.document(doc.id)]);''')
    change(' if(dpSnapshot(doc)!==dpSnapshot(current))throw Error("La fiche a changé. Rouvrez-la avant de classer.");',
           ''' if(flow&&archiveDuplicateConfirmed(current))flow.duplicate(current);
 if(dpSnapshot(doc)!==dpSnapshot(current))throw Error("La fiche a changé. Rouvrez-la avant de classer.");''')
    change(' if(archiveDuplicateConfirmed(current))throw Error("Un doublon a été détecté. Vérifiez le document.");',
           ''' if(flow)flow.check(current);
 if(archiveDuplicateConfirmed(current))throw Error("Un doublon a été détecté. Vérifiez le document.");''')

    # The editor retains all fields and dialogs underneath the overlay.
    change(' qs(true);Mt(null);\n docPilotWorkflowLog("filing.started",',
           ''' const flow=startDetailFlow();
 if(!flow)return;
 qs(true);Mt(null);
 docPilotWorkflowLog("filing.started",''')
    change('  await dpCheck(l);\n  let je=', '  await dpCheck(l);\n  flow.at(1,l);\n  let je=')
    change('  me(savedPath);setPreparedDestination(null);',
           '  flow.at(2,corrected,savedPath);\n  me(savedPath);setPreparedDestination(null);')
    change('   docPilotWorkflowLog("filing.archive_blocked",', '''   flow.check(corrected);
   docPilotWorkflowLog("filing.archive_blocked",''')
    change('     Mt("Aucun dossier proposé pour ces informations. Choisissez le sous-dossier de classement.");',
           '''     flow.stop(2,"Aucun dossier proposé pour cette facture.","Choisir le dossier",openDetailFolder);
     Mt("Aucun dossier proposé pour ces informations. Choisissez le sous-dossier de classement.");''')
    change('     me(proposedPath);', '''     me(proposedPath);
     flow.at(2,corrected,proposedPath);''')
    change('   we(false);n();return;\n  }\n  await dpCheck(corrected);',
           '''   flow.stop(2,"Confirmez le dossier proposé avant de classer.","Vérifier le dossier",()=>focusDetail("folder"),"review");
   we(false);n();return;
  }
  await dpCheck(corrected,false,flow);
  flow.at(4);''')
    change('  const filed=await F.validate(l.id,E);', '  const filed=await F.validate(l.id,E);\n  flow.finish(filed);')
    change('  const occurrence=docPilotWorkflowLog("filing.error",', '  flow.fail(error);\n  const occurrence=docPilotWorkflowLog("filing.error",')
    change(' async function recheckFilingArchive(){', ''' function focusDetail(field){
  const root=document.querySelector('.pilot-detail-head[data-flow-document="'+l.id+'"]')?.closest(".pilot-detail");
  if(!root)return;
  const input=root.querySelector('[data-filing-field="'+field+'"]');
  if(input&&!input.disabled){
   const section=input.closest("details");if(section)section.open=true;
   input.focus();input.scrollIntoView({block:"center"});
  }else (root.querySelector(".pilot-review-card")||root).scrollIntoView({block:"center"});
 }
 function openDetailFolder(){if(We)Uc();else focusDetail("folder")}
 function startDetailFlow(){
  return dpFilingFlow.begin(l,{
   open:onOpenOriginal, folder:openDetailFolder, check:recheckFilingArchive,
   inspect:()=>focusDetail(missingField||"folder"),
   filename:()=>{D(true);window.requestAnimationFrame(()=>focusDetail("filename"))},
   result:async()=>{
    try{
     const fresh=await F.document(l.id);
     if(fresh.id!==l.id)throw Error("Fiche inattendue");
     const stored=filingSucceeded(fresh)&&fresh.final_path;
     const simulated=fresh.dry_run&&["FILED","STORED","VALIDATED","SIMULATED"].includes(fresh.status);
     if(stored||simulated){
      if(stored)dpRemove(l);
      Mt(null);Ml(false);i(fresh);
     }else await recheckFilingArchive();
     n();
    }catch{Mt("Le résultat reste à vérifier. Rouvrez la fiche avant de réessayer.")}
   }
  },filingVisiblePath);
 }
 function showFilingSteps(){
  const flow=startDetailFlow();
  if(!flow)return;
  if(archiveDuplicateConfirmed(l))return flow.duplicate(l);
  if(draft&&!resumed)return flow.stop(1,"Un brouillon est en attente.","Reprendre la fiche",()=>focusDetail("supplier"));
  if(missingField){
   const field={supplier:"le fournisseur",company:"la société",date:"la date",amount:"le montant",currency:"la devise"}[missingField];
   return flow.stop(1,"Il manque "+field+".","Compléter",()=>focusDetail(missingField));
  }
  if(!remoteState||remoteState.interrupted||!remoteState.configured)
   return flow.stop(2,"Le dossier partagé est inaccessible.","Vérifier à nouveau",recheckFilingArchive);
  if(!flow.check(l))return;
  flow.stop(2,"Vérifiez le dossier proposé.","Choisir le dossier",openDetailFolder,"review");
 }
 async function recheckFilingArchive(){''')
    change('return o.jsxs("div",{className:"pilot-detail",children:[o.jsxs("div",{className:"pilot-detail-head",',
           'return o.jsxs("div",{className:"pilot-detail",children:[o.jsxs("div",{className:"pilot-detail-head","data-flow-document":l.id,')
    change('filingBlockers.length>0&&o.jsx(FilingNextStep,{',
           '''filingBlockers.length>0&&o.jsx("button",{type:"button",className:"pilot-secondary",
   disabled:Tn||filingRechecking||R,onClick:showFilingSteps,children:"Voir les étapes"}),
  filingBlockers.length>0&&o.jsx(FilingNextStep,{''')

    # One-click confirmation and inline destination both keep the original write path.
    change('  if(busy!==null)return;\n  setBusy(doc.id);', '''  if(busy!==null)return;
  const flow=dpFilingFlow.begin(doc,{inspect:()=>onOpen(doc.id),open:onOpen,result:()=>onOpen(doc.id)});
  if(!flow)return;
  setBusy(doc.id);''')
    change('   const current=await dpCheck(doc,true);', '   flow.at(1);\n   const current=await dpCheck(doc,true,flow);')
    change('   const result=await F.validate(doc.id);','''   flow.at(4);
   const result=await F.validate(doc.id);
   flow.finish(result);''')
    change('  }catch(error){setErrors(previous=>({...previous,[doc.id]:docPilotContext.',
           '  }catch(error){flow.fail(error);setErrors(previous=>({...previous,[doc.id]:docPilotContext.')
    change('className:"pilot-quick-actions",children:[quickFilingReady(doc)&&',
           '''className:"pilot-quick-actions",children:[
     !quickFilingReady(doc)&&o.jsx("button",{type:"button",className:"pilot-secondary",disabled:busy!==null,
       onClick:()=>dpFilingFlow.begin(doc)?.preview(doc,onOpen),children:"Voir les étapes"}),
     quickFilingReady(doc)&&''')
    change("o.jsx(InlineDestination,{doc,onChanged,simulation})","o.jsx(InlineDestination,{doc,onChanged,simulation,onOpen})")
    change("function InlineDestination({doc,onChanged,simulation})", "function InlineDestination({doc,onChanged,simulation,onOpen})")
    change('if(busy||!ready||!proposal||!path.trim())return;setBusy(true);setError("");',
           '''if(busy||!ready||!proposal||!path.trim())return;
  const flow=dpFilingFlow.begin(doc,{open:onOpen,inspect:()=>onOpen(doc.id),folder:()=>setPickerOpen(true),result:()=>onOpen(doc.id)},path);
  if(!flow)return;
  setBusy(true);setError("");''')
    change('try{await dpCheck(doc,true);const response=', 'try{flow.at(1);await dpCheck(doc,true,flow);flow.at(4);const response=')
    change('data.detail?.message||"Classement impossible"),response);await onChanged()}\n  catch(e){setError(',
           '''data.detail?.message||"Classement impossible"),response);flow.finish(data);await onChanged()}
  catch(e){flow.fail(e);setError(''')

    # A bulk drop retains its aggregate view. One file follows its own API response.
    change('try{const imported=await F.upload(It);ne.push(imported);',
           '''const flow=C.length===1&&dpFilingFlow.get()?.state!=="running"?dpFilingFlow.begin({original_filename:It.name}):null;
 try{const imported=await F.upload(It);ne.push(imported);flow?.preview(imported,id=>{d(id);t("documents")});''')
    change('catch(Zt){const occurrence=docPilotWorkflowLog("import.error",',
           '''catch(Zt){flow?.stop(0,"L’import n’est pas confirmé. Vérifiez la liste avant de recommencer.","Voir les documents",()=>{d(null);t("documents");r("all")});
 const occurrence=docPilotWorkflowLog("import.error",''')
    style = json.dumps(read("filing_progress39.css"), ensure_ascii=False)
    return ('const dpFlowStyle39=document.createElement("style");dpFlowStyle39.textContent=' +
            style + ';document.head.appendChild(dpFlowStyle39);\n' + read("filing_flow39.js") +
            "\n" + read("filing_progress39.js") + "\n" + src)


def action_gate():
    # A temporary outage of the lightweight channel must not delay every click.
    # Consult the same official release feed as startup, at most once every two minutes.
    src = replace_one(gate_source(), '        self.checked_at = float("-inf")',
                      '''        self.checked_at = float("-inf")
        self.last_fallback = float("-inf")
        self.retry_probe_at = float("-inf")''')
    src = replace_one(src, '''        except (OSError, ValueError, RecursionError, TimeoutError):
            self.offline = True''',
                      '''        except (OSError, ValueError, RecursionError, TimeoutError):
            self.offline = True
        if self.offline:
            now = time.monotonic()
            self.retry_probe_at = now + 15
            if now - self.last_fallback >= 120 and not self.required():
                self.last_fallback = now
                try:
                    release = await asyncio.to_thread(self.updater.latest_release)
                    self.remember(release["tag_name"])
                    self.checked_at = time.monotonic()
                    self.offline = False
                except (OSError, ValueError, RecursionError, KeyError, TypeError, TimeoutError):
                    self.offline = True''')
    return replace_one(src, '        if self.required() or (not self.offline and time.monotonic() - self.checked_at < 5):',
                       '        if self.required() or time.monotonic() < self.retry_probe_at or (not self.offline and time.monotonic() - self.checked_at < 5):')


def patch_modules(pyz):
    pyz = patch_version(pyz)
    entries = marshal.loads(pyz[struct.unpack_from("!i", pyz, 8)[0]:])
    output = bytearray(pyz[:12])
    updated = []
    for name, (kind, start, size) in entries:
        data = pyz[start:start + size]
        if name == "docpilot_action_update":
            code = compile(action_gate(), name + ".py", "exec")
            data = zlib.compress(marshal.dumps(code), 6)
        updated.append((name, (kind, len(output), len(data))))
        output.extend(data)
    if sum(name == "docpilot_action_update" for name, _ in updated) != 1:
        raise ValueError("Missing update gate")
    struct.pack_into("!i", output, 8, len(output))
    output.extend(marshal.dumps(updated))
    return bytes(output)


def build(base, output, older):
    if older and [file_sha(path) for path in older] != [*OLDER, SHA37]:
        raise ValueError("Unexpected source for a differential update")
    windows.BASE_TAG = "v0.1.0-beta.38"
    windows.TAG = "v0.1.0-beta.39"
    windows.BASE_SHA = BASE_SHA
    windows.OLD_ASSET = "index-CEFd-v_U.support-beta38.js"
    windows.NEW_ASSET = "index-CEFd-v_U.support-beta39.js"
    windows.patch_filing_ui = patch_ui
    windows.patch_modules = patch_modules
    windows.build(base, output)
    for path in older:
        windows.build_delta(path, output / "DocPilot-Windows-portable.zip", output)


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]), list(map(Path, sys.argv[3:])))
