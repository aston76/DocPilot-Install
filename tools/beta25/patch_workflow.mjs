import {readFileSync, writeFileSync} from "node:fs";
import {resolve} from "node:path";

const [install, output] = process.argv.slice(2);
const asset = "index-CEFd-v_U.js";
let bundle = readFileSync(resolve(install, "web", "assets", asset), "utf8");
let index = readFileSync(resolve(install, "web", "index.html"), "utf8");
const replaceOnce = (source, before, after) => {
  const first = source.indexOf(before);
  if (first < 0 || source.indexOf(before, first + before.length) !== -1) {
    throw new Error("Point de modification absent ou ambigu : " + before.slice(0, 105));
  }
  return source.replace(before, () => after);
};
const change = (before, after) => { bundle = replaceOnce(bundle, before, after); };

change("function detailFilingBlockers", [
'function docPilotWorkflowLog(event,data={}){',
' const entry={at:new Date().toISOString(),event,...data};',
' console.info("[DocPilot]",entry);',
' try{',
'  const key="docpilot.workflow.log";',
'  const entries=JSON.parse(localStorage.getItem(key)||"[]");',
'  localStorage.setItem(key,JSON.stringify([...entries.slice(-199),entry]));',
' }catch{}',
'}',
'function detailFilingDraft(supplier,creditor,kind,subtype,date,year,amount,reference,currency){',
' return JSON.stringify([supplier,creditor,kind,subtype,date,year,amount.trim(),reference,currency]);',
'}',
'function detailPersistedDraft(doc){',
' const archive=archiveDocumentInfo(doc);',
' const kind=archiveDocumentTypes.some(([type])=>type===archive.document_type)?archive.document_type:"other";',
' return detailFilingDraft(String(doc.legal_entity_id||""),String(doc.creditor_id||""),kind,archive.document_subtype||"",doc.invoice_date||"",doc.year?String(doc.year):"",ga(doc.amount_minor),doc.invoice_number||"",doc.currency||"");',
'}',
'function detailFilingBlockers'
].join('\n'));

const start = bundle.indexOf('N.useEffect(()=>{if(!l)return;let active=true;setDestinationRoot("")');
const end = bundle.indexOf('const bs=l&&',start);
if(start<0||end<0) throw Error("Effet de destination introuvable");
change(bundle.slice(start,end), [
'const persistedDraft=l?detailPersistedDraft(l):"";',
'N.useEffect(()=>{',
' if(!l||!["TO_VALIDATE","ERROR","VALIDATED"].includes(l.status))return;',
' let active=true;',
' detailFilingProposal(l).then(option=>{',
'  if(!active)return;',
'  setDestinationRoot(option.root||"");',
'  if(!l.proposed_path&&option.path){',
'   setPreparedDestination(current=>current??{path:option.path,draft:persistedDraft,exists:option.exists});',
'  }',
' }).catch(()=>{if(active)docPilotWorkflowLog("filing.proposal_error",{id:l.id});});',
' return()=>{active=false};',
'},[l?.id,l?.status,l?.proposed_path,l?.proposed_filename,persistedDraft]);'
].join('\n'));
change('async function detailFilingProposal(doc) {\n  const response = await fetch(',
'async function detailFilingProposal(doc) {\n  const response = await docPilotFetch(');
change('  if (!response.ok) {\n    throw Error(typeof proposal.detail',
'  docPilotWorkflowLog("filing.proposal",{id:doc.id,httpStatus:response.status,hasPath:!!proposal.path,folderExists:proposal.exists===true});\n  if (!response.ok) {\n    throw Error(typeof proposal.detail');
change(' qs(true);Mt(null);\n try{',' qs(true);Mt(null);\n docPilotWorkflowLog("filing.started",{id:l.id,hasPath:!!filingVisiblePath});\n try{');
change('  i(corrected);\n  const savedPath=', '  i(corrected);\n  docPilotWorkflowLog("filing.saved",{id:l.id,hasPath:!!corrected.proposed_path});\n  const savedPath=');
change('  if(archiveDuplicateFound(corrected)){\n   Ml(false);n();return;\n  }',
'  if(archiveDuplicateFound(corrected)){\n   docPilotWorkflowLog("filing.archive_blocked",{id:l.id,verificationComplete:archiveDuplicateInfo(corrected).verification_complete!==false});\n   Ml(false);n();return;\n  }');
change('draft:detailFilingDraft(String(je||""),String(Jt||""))','draft:currentFilingDraft(String(je||""),String(Jt||"")),exists:proposal.exists');
change('  i(filed);Ml(false);n();\n }catch(error){',
'  i(filed);Ml(false);n();\n  docPilotWorkflowLog("filing.result",{id:l.id,status:filed.status,simulation:!!filed.dry_run});\n }catch(error){\n  docPilotWorkflowLog("filing.error",{id:l.id,httpStatus:Number(error.status)||null});');
change(' function detailFilingDraft(supplier,creditor){return JSON.stringify([supplier,creditor,Ak,As,w,T,c.trim(),j,_])}\n const filingDraft=detailFilingDraft(h||L.trim(),p||I.trim());',
' function currentFilingDraft(supplier,creditor){return detailFilingDraft(supplier,creditor,Ak,As,w,T,c,j,_)}\n const filingDraft=currentFilingDraft(h||L.trim(),p||I.trim());');
change(' const filingVisiblePath=(te?Z:preparedDestination&&!preparedIsCurrent?"":Z||l.proposed_path||"").trim();',
' const filingVisiblePath=(te?Z:preparedIsCurrent?preparedDestination.path:preparedDestination?"":Z||l.proposed_path||"").trim();');
change('value:preparedDestination&&!preparedIsCurrent&&!te?"":Z,onChange:E=>{me(E.target.value),we(!0),setPreparedDestination(null)}',
'value:filingVisiblePath,onChange:E=>{me(E.target.value),we(!0),setPreparedDestination(null)}');
change('o.jsx("small",{children:"Vérifiez le dossier proposé avant de confirmer le classement."})',
'preparedIsCurrent&&!te&&preparedDestination.exists===false&&o.jsx("small",{children:"Ce dossier n’existe pas encore. Vérifiez la destination avant de confirmer."}),o.jsx("small",{children:"Vérifiez le dossier proposé avant de confirmer le classement."})');
change('   const checked=archiveDuplicateInfo(fresh);\n   if(!evidence',
'   const checked=archiveDuplicateInfo(fresh);\n   docPilotWorkflowLog("filing.archive_recheck",{id:fresh.id,verificationComplete:checked.verification_complete??null,matches:checked.matches?.length??null});\n   if(!evidence');
change('onDrop:event=>{event.preventDefault();onDrag(false);upload(event.dataTransfer.files)},','');
change('y=async C=>{if(!(C!=null&&C.length)||T)return;f(!0),O(null),P(null),m(0);',
'y=async (C,source="picker")=>{if(!C?.length||uploadRunning.current)return;uploadRunning.current=true;docPilotWorkflowLog("import.started",{source,count:C.length});f(!0),O(null),P(null),m(0);');
change('try{ne.push(await F.upload(It))}catch(Zt){K.push(It.name+" : "+(Zt instanceof Error?Zt.message:String(Zt)))}',
'try{const imported=await F.upload(It);ne.push(imported);docPilotWorkflowLog("import.result",{source,id:imported.id,status:imported.status})}catch(Zt){docPilotWorkflowLog("import.error",{source,httpStatus:Number(Zt.status)||null});K.push(It.name+" : "+(Zt instanceof Error?Zt.message:String(Zt)))}');
change('await te(),f(!1);const Rt=','await te();uploadRunning.current=false;f(!1);const Rt=');
change('const navigate=(page,section,filter)=>',[
'const uploadRunning=N.useRef(false), uploadHandler=N.useRef(y);',
'uploadHandler.current=y;',
'N.useEffect(()=>{',
' const isFileDrag=event=>Array.from(event.dataTransfer?.types||[]).includes("Files")||!!event.dataTransfer?.files?.length;',
' const dragOver=event=>{',
'  if(!isFileDrag(event))return;',
'  event.preventDefault();',
'  event.dataTransfer.dropEffect=uploadRunning.current?"none":"copy";',
' };',
' const drop=event=>{',
'  if(!isFileDrag(event))return;',
'  event.preventDefault();event.stopPropagation();S(false);',
'  const files=Array.from(event.dataTransfer.files||[]);',
'  docPilotWorkflowLog("import.drop",{count:files.length,busy:uploadRunning.current});',
'  if(uploadRunning.current){O("Une analyse est déjà en cours. Déposez le fichier à nouveau après sa fin.");return;}',
'  if(!files.length){O("Le navigateur n’a transmis aucun fichier. Déposez le document depuis l’Explorateur Windows ou utilisez le bouton d’import.");return;}',
'  void uploadHandler.current(files,"drop");',
' };',
' window.addEventListener("dragover",dragOver,true);',
' window.addEventListener("drop",drop,true);',
' return()=>{window.removeEventListener("dragover",dragOver,true);window.removeEventListener("drop",drop,true)};',
'},[]);',
'const navigate=(page,section,filter)=>'
].join('\n'));
change('function ArchiveDuplicateNotice({doc}){',[
'function archiveDuplicateConfirmed(doc){',
' const evidence=archiveDuplicateInfo(doc);',
' return doc.status==="DUPLICATE"||!!evidence.matches?.length||!!archiveSemanticDuplicateReason(doc);',
'}',
'function ArchiveDuplicateNotice({doc}){'
].join('\n'));
change('const duplicates=docs.filter(doc=>doc.status==="DUPLICATE"||archiveDuplicateFound(doc)).length;',
'const duplicates=docs.filter(archiveDuplicateConfirmed).length;');
change('if(!review&&filter==="duplicates"&&doc.status!=="DUPLICATE"&&!archiveDuplicateFound(doc))return false;',
'if(!review&&filter==="duplicates"&&!archiveDuplicateConfirmed(doc))return false;');
change('try{i(await F.documents()),O(null)}catch(C){O(C instanceof Error?C.message:String(C))}',
'try{i(await F.documents())}catch(C){O(C instanceof Error?C.message:String(C))}');

index=replaceOnce(index,asset+"?v=automatic-index-beta20",asset+"?v=workflow-20261130");
writeFileSync(resolve(output,asset),bundle);
writeFileSync(resolve(output,"index.html"),index);
console.log("Correctif prêt : dépôt global, proposition anticipée et traces de traitement.");
