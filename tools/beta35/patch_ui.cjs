'use strict';
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
let source = fs.readFileSync(0,'utf8');
function change(from,to){
  assert.equal(source.split(from).length,2,'Expected one occurrence of '+from);
  source=source.replace(from,()=>to);
}
const extra=fs.readFileSync(path.join(__dirname,'offline_ui.js'),'utf8').replaceAll('\r\n','\n');
change('function detailFilingDraft(',extra+'\nfunction detailFilingDraft(');

// A confirmed duplicate, a pending verification and an already filed PDF are distinct.
change('return JSON.parse(doc.confidence?.archive_duplicate?.detail||"{}")','return JSON.parse(doc.confidence?.archive_duplicate?.detail||"{}")||{}');
change('if(archiveDuplicateFound(doc))missing.push("doublon déjà présent dans l’archive");','if(archiveDuplicateConfirmed(doc))missing.push("doublon confirmé");else if(filingArchiveCheckPending(doc))missing.push("contrôle des doublons à reprendre");');
change('if(archiveDuplicateFound(corrected)||','if(archiveDuplicateConfirmed(corrected)||');
change('if(!onArchiveChecked&&Object.hasOwn(info,"scan_complete")&&!archiveDuplicateConfirmed(doc)&&filingArchiveCheckPending(doc))','if(!onArchiveChecked&&doc.status==="TO_VALIDATE"&&!archiveDuplicateConfirmed(doc)&&filingArchiveCheckPending(doc))');
change('function ArchiveDuplicateNotice({doc,onArchiveChecked}){','function ArchiveDuplicateNotice({doc,onArchiveChecked,onOpenOriginal}){');
change('if(filingSucceeded(doc))return null;',`if(doc.status==="DUPLICATE"&&dpOriginal(doc))return o.jsxs("div",{className:"pilot-archive-duplicate",role:"status",children:[
    o.jsx("strong",{children:"Document déjà importé · original #"+dpOriginal(doc)}),
    onOpenOriginal&&o.jsx("button",{type:"button",className:"pilot-secondary",onClick:()=>onOpenOriginal(dpOriginal(doc)),children:"Ouvrir l’original"})
  ]});
  if(filingSucceeded(doc)){
    const note=dpPathNote(doc);
    const hits=archiveDuplicateInfo(doc).matches;
    if(note)return o.jsx("p",{role:"status",className:"pilot-head-hint",children:note});
    if(!doc.final_path||!Array.isArray(hits)||hits.length<2)return null;
    const others=hits.filter(p=>!dpSamePath(p,doc.final_path));
    return others.length?o.jsx("p",{role:"status",className:"pilot-head-hint",children:"Autres copies identiques dans l’index · "+others.join(" · ")}):null;
  }`);
change('function kp({id:e,onBack:t,onChanged:n,onDelete:r}){',`function kp({id:e,onBack:t,onChanged:n,onDelete:r,onOpenOriginal}){
 const [draftVersion,changeVersion]=N.useState(0),[remoteState,setRemoteState]=N.useState(null);
 N.useEffect(()=>{
  let live=true;
  const check=()=>dpConnection(e).then(v=>{if(live)setRemoteState(v)}).catch(()=>{if(live)setRemoteState(null)});
  check();const timer=setInterval(check,15000);
  return()=>{live=false;clearInterval(timer)};
 },[e]);`);
change('o.jsx(kp,{id:u,onBack:()=>{d(null),te()},onChanged:te,onDelete:v})','o.jsx(kp,{id:u,onBack:()=>{d(null),te()},onChanged:te,onDelete:v,onOpenOriginal:id=>d(id)},u)');
change('o.jsx(ArchiveDuplicateNotice,{doc:l,onArchiveChecked:recheckFilingArchive})','o.jsx(ArchiveDuplicateNotice,{doc:l,onOpenOriginal,onArchiveChecked:recheckFilingArchive})');
change('o.jsx(ArchiveDuplicateNotice,{doc})','o.jsx(ArchiveDuplicateNotice,{doc,onOpenOriginal:onOpen})');
change('o.jsx(DocDiagnostics,{doc,onChanged})','doc.status!=="DUPLICATE"&&o.jsx(DocDiagnostics,{doc,onChanged})');
change('onClick:()=>onOpen(doc.id),children:"Ouvrir / corriger"','onClick:()=>onOpen(doc.id),children:doc.status==="DUPLICATE"?"Voir la copie":dpDraft(doc)?"Ouvrir le brouillon":"Ouvrir / corriger"');
source=source.replaceAll('const pending = docs.filter((d) => ["TO_VALIDATE", "ERROR", "DUPLICATE"].includes(d.status)).length;', 'const pending = docs.filter(d=>dpAttention(d,docs)).length;');
change('const attention=docs.filter(ci).length;', 'const attention=docs.filter(d=>dpAttention(d,docs)).length;');
change('const we=l.filter(ci),Fe=', 'const we=l.filter(d=>dpAttention(d,l)),Fe=');
change('if(review&&!ci(doc)&&','if((review||filter==="attention")&&dpHandled(doc,docs))return false;\n  if(review&&!ci(doc)&&');
change('[doc.original_filename,doc.proposed_filename,doc.creditor_name,doc.legal_entity_name].join','[doc.original_filename,doc.proposed_filename,doc.final_filename,doc.final_path,doc.creditor_name,doc.legal_entity_name].join');
change('const cards=filtered.filter(doc=>doc.status==="TO_VALIDATE"||doc.status==="DUPLICATE");','const cards=filtered.filter(doc=>doc.status==="TO_VALIDATE"||(doc.status==="DUPLICATE"&&!dpHandled(doc,docs)));');
change('const other=filtered.filter(doc=>doc.status!=="TO_VALIDATE"&&doc.status!=="DUPLICATE");','const other=filtered.filter(doc=>!cards.includes(doc));');
change('o.jsx(ArchiveDuplicateNotice,{doc:r})','o.jsx(ArchiveDuplicateNotice,{doc:r,onOpenOriginal:t})');

// A saved browser draft must never be silently bypassed via either shortcut.
change('const needsCheck=requireVerified||Object.hasOwn(evidence,"scan_complete");','if(dpDraft(doc))return false;const needsCheck=true;');
change('const current=await F.document(doc.id);','const current=await dpCheck(doc,true);');
change('const ready=!archiveDuplicateFound(doc)&&','const ready=doc.status==="TO_VALIDATE"&&!dpDraft(doc)&&!archiveDuplicateConfirmed(doc)&&!filingArchiveCheckPending(doc)&&');
change('if(busy||!proposal)return;setBusy(true);setError("");','if(busy||!ready||!proposal||!path.trim())return;setBusy(true);setError("");');
change('try{const response=await docPilotFetch(`/api/v1/documents/${doc.id}/quick-filing`,{method:"POST"', 'try{await dpCheck(doc,true);const response=await docPilotFetch(`/api/v1/documents/${doc.id}/quick-filing`,{method:"POST"');
change('!archiveDuplicateFound(doc)&&doc.status==="TO_VALIDATE"&&','!dpDraft(doc)&&!archiveDuplicateFound(doc)&&doc.status==="TO_VALIDATE"&&');
change('!archiveDuplicateFound(doc)&&doc.status!=="DUPLICATE"&&!quickFilingReady(doc)&&','!dpDraft(doc)&&!archiveDuplicateFound(doc)&&doc.status!=="DUPLICATE"&&!quickFilingReady(doc)&&');

change('let je=h?Number(h):null,Jt=p?Number(p):null;',`await dpCheck(l);
  let je=h?Number(h):null,Jt=p?Number(p):null;`);
change('const filed=await F.validate(l.id,E);',`await dpCheck(corrected);
  const filed=await F.validate(l.id,E);
  if(filingSucceeded(filed))dpRemove(l);`);
change('const evidence=fresh.confidence?.archive_duplicate;',`if(dpSnapshot(fresh)!==dpSnapshot(l)){
    n();throw Error("La fiche a changé. Rouvrez-la pour contrôler les modifications.");
   }
   const evidence=fresh.confidence?.archive_duplicate;`);
change('function currentFilingDraft(supplier,creditor){',`const draft=dpDraft(l);
 const resumed=!!draft&&draft.at===draftVersion;
 if(draft&&!resumed)filingBlockers.push("Reprenez ou effacez le brouillon avant de classer.");
 if(!remoteState)filingBlockers.push("Diagnostic de connexion en attente.");
 else if(remoteState.interrupted)filingBlockers.push("Synology Drive hors connexion. Vous pouvez garder le brouillon.");
 const draftValues={kind:Ak,subtype:As,supplier:h,creditor:p,date:w,year:T,amount:c,reference:j,currency:_,newSupplier:L,newCreditor:I,path:Z,customPath:te,filename:Fe,customName:y};
 function restoreFields(value){
  Ask(value.kind);Aset(value.subtype);v(value.supplier);g(value.creditor);x(value.date);f(value.year);
  m(value.amount);S(value.reference);P(value.currency);O(value.newSupplier);ee(value.newCreditor);
  me(value.path);we(value.customPath);Pe(value.filename);D(value.customName);setPreparedDestination(null);
 }
 function currentFilingDraft(supplier,creditor){`);
change('filingBlockers.length>0&&o.jsx("p",{id:"filing-detail-blockers"', '!archiveDuplicateConfirmed(l)&&o.jsx(DpDraftButtons,{doc:l,values:draftValues,restore:restoreFields,busy:Tn||R,resumed,onVersion:changeVersion},l.id),filingBlockers.length>0&&o.jsx("p",{id:"filing-detail-blockers"');
change('className: "wine-dashboard", children: [','className: "wine-dashboard", children: [o.jsx(DpLocalStatus,{docs,onOpen}),');
change('children:[o.jsx(WorkspaceGate,{}),','children:[o.jsx(WorkspaceGate,{}),o.jsx(DpLocalStatus,{docs,onOpen}),');
change('l.dry_run?"Classement simulé":"Fichier classé"', 'l.dry_run?"Classement simulé":"Classement local"');
change('✓ Intégrité du fichier vérifiée','Intégrité contrôlée au classement. Consultez le suivi NAS pour la synchronisation.');
change('STORED:"Classé",FILED:"Classé (vérifié)"','STORED:"Classé localement",FILED:"Classé localement"');
change('FILED: "Class\\xE9", STORED: "Class\\xE9"','FILED: "Classé localement", STORED: "Classé localement"');
change('Copie identique sur le NAS','Copie identique dans l’archive');
change('Moteur SHA indisponible : vérifier l’installation de la mise à jour','État du contrôle indisponible. Nouvelle tentative automatique.');
change('onChanged();previous=result.running}}catch{}','onChanged();previous=result.running}}catch{if(active)setState(null)}');
process.stdout.write(source);
