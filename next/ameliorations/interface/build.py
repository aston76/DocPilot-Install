"""Rebuild the local invoice UI from the previous, already enhanced bundle."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1] / "simple" / "fiche.mjs"
source = BASE.read_text(encoding="utf-8")


def fragment(name):
    return (HERE / name).read_text(encoding="utf-8").rstrip() + "\n"


def edit(before, after):
    global source
    hits = source.count(before)
    if hits != 1:
        raise ValueError(f"Expected single occurrence, found {hits} for {before[:130]!r}")
    source = source.replace(before, after)


def until(begin, stop, after):
    at = source.index(begin)
    edit(source[at:source.index(stop, at)], after)


def insert(before, js):
    edit(before, js + before)


# Route a discrepancy to its own field, in the sheet and in all shortcuts.
anchor = "function dpName40Review(doc)"
until(anchor, "function dpName40Extension", fragment("review.js") + """
function dpName40Review(doc) { return dpReview48(doc).message; }

""")
edit('correct:(e,t)=>V("/api/v1/documents/"+e,bt(t,"PUT"))',
     'correct:(e,t,ticket)=>V("/api/v1/documents/"+e,dpReviewPut48(t,ticket))')
edit('if (dpName40Review(d)) return stop(1,"Le type du document est à vérifier."',
     'if (dpName40Review(d)) return stop(1,dpName40Review(d)')
edit('if(dpName40Review(doc))return "Ouvrez la fiche pour confirmer le type du document. "+dpName40Review(doc);',
     'if(dpName40Review(doc))return dpName40Review(doc);')
edit('if(doc.confidence?.naming_review?.detail)return "Vérifiez le type du document dans la fiche.";',
     'if(dpName40Review(doc))return dpName40Review(doc);')
edit('if(dpDraft(doc)||doc.confidence?.naming_review?.detail)return false;',
     'if(dpDraft(doc)||dpName40Review(doc))return false;')
until(' if(current.confidence?.naming_review?.detail&&', ' if(dpSnapshot(doc)!==dpSnapshot(current))',
      ''' dpVerifyCurrent48(doc,current);
 if((quick||flow)&&dpName40Review(current))throw Error(dpName40Review(current));
''')
insert(' const [nameMode40,setNameMode40]=', ''' const [fieldApproval48,setFieldApproval48]=N.useState("");
 const [optionsOpen48,setOptionsOpen48]=N.useState(false);
''')
until(' const review40=dpName40Review(l);', ' const changeName40=', fragment("check_fields.js"))
edit('A(!0),Mt(null),setPreparedDestination(null);try{const E=await F.reanalyze',
     'setFieldApproval48("");setTypeApproval40("");A(!0),Mt(null),setPreparedDestination(null);try{const E=await F.reanalyze')
edit('setTypeApproval40("");setPreparedDestination(null);',
     'setTypeApproval40("");setFieldApproval48("");setPreparedDestination(null);')
edit(' const filingBlockers=detailFilingBlockers(l,', ''' const selectionError48=h&&!s.some(entry=>String(entry.id)===h&&entry.active)?"Vérifiez le fournisseur sélectionné.":
    p&&!u.some(entry=>String(entry.id)===p&&entry.active&&archiveCreditorAllowed(entry.name))?"Vérifiez la société destinataire.":"";
 const fieldUsable48=foundReview48.field==="number"?!!j.trim():
   ["amount","currency"].includes(foundReview48.field)?archiveMonetary(Ak):true;
 const filingBlockers=detailFilingBlockers(l,''')
edit(' if(review40&&!confirmed40)filingBlockers.push("Confirmez le type de document.");',
     ''' if(correctable48){
   if(!identityChanged48)filingBlockers.push("Modifiez le numéro, le fournisseur ou le destinataire pour vérifier à nouveau.");
 }
 if(selectionError48)filingBlockers.push(selectionError48);
 if(invalidAmount48)filingBlockers.push("Indiquez le montant avec deux décimales au maximum, par exemple 1’161.00.");
 if(review40&&!confirmed40)filingBlockers.push(review40);
 if(fieldReview48&&!approved48)filingBlockers.push(foundReview48.message);''')
# Exempt only this metadata-only button from the duplicate blocker. Ol returns
# as soon as the PUT finishes, even if the server clears the discrepancy.
edit('if (archiveDuplicateConfirmed(doc)) {\n    reasons.push("Un doublon a été détecté.");',
     'if (archiveDuplicateConfirmed(doc)) {\n    if(!dpSemantic48(doc))reasons.push("Un doublon a été détecté.");')
edit('if(!l||Tn||R||filingRechecking||filingBlockers.length)return;',
     'if(!l||Tn||R||filingRechecking||filingBlockers.length||outgoing48||archiveDuplicateConfirmed(l)&&!correctable48)return;')
edit('\n  await dpCheck(l);', '\n  if(correctable48)await dpEditCheck48(l);else await dpCheck(l);')
edit('  await saveArchiveDocumentType(l.id,Ak,As,confirmed40);',
     '''  const storedType48=archiveDocumentInfo(l);
  if(confirmed40||Ak!==storedType48.document_type||As!==(storedType48.document_subtype||""))
    await saveArchiveDocumentType(l.id,Ak,As,confirmed40);''')
edit('   invoice_number:j||null,currency:archiveMonetary(Ak)?_||null:null,',
     '   invoice_number:j.trim()||null,currency:archiveMonetary(Ak)?_||null:null,')
edit('  });\n  i(corrected);', '''  },ticket48);
  setFieldApproval48("");setTypeApproval40("");
  i(corrected);''')
insert('  if(archiveDuplicateConfirmed(corrected)||filingArchiveCheckPending(corrected)){',
       '''  if(correctable48){
   we(false);Ml(false);n();dpFilingFlow.close();return;
  }
''')
edit('flow.stop(1,"Le type du document reste à confirmer.","Vérifier le type",()=>focusDetail("kind"),"review");',
     '''const next=dpReview48(corrected);
     flow.stop(1,next.message,"Vérifier",()=>focusDetail(next.field),"review");
     dpFilingFlow.close();''')
insert('  flow.fail(error);\n  const occurrence=docPilotWorkflowLog("filing.error"',
       '''  if(ticket48&&error.status===409&&/vérification a expiré/i.test(error.message)){
   setFieldApproval48("");
   const fresh=await F.document(l.id).catch(()=>null);
   if(fresh&&dpSnapshot(fresh)===dpSnapshot(l)){
    i(fresh);dpFilingFlow.close();
    Mt("Vérification expirée. Vérifiez à nouveau les informations avant de classer.");return;
   }
  }
''')
edit('!w?"date":!c.trim()?"amount":!_?"currency":null;', '!w?"date":!c.trim()||invalidAmount48?"amount":!_?"currency":null;')
edit(' const missingField=infoMissing40||(review40&&!confirmed40?"kind":name40.error?"filename":null);',
     ''' const missingField=infoMissing40||(!approved48&&fieldReview48?foundReview48.field:review40&&!confirmed40?"kind":name40.error?"filename":null);''')
insert('  if(missingField==="kind")', '''  if(!infoMissing40&&fieldReview48&&!approved48)
   return flow.stop(1,foundReview48.message,"Vérifier",()=>focusDetail(foundReview48.field),"review");
''')

# A changed invoice identity must never submit an obsolete manual route.
edit(' const filingVisiblePath=(te?Z:preparedIsCurrent?preparedDestination.path:preparedDestination?"":Z||l.proposed_path||"").trim();',
     ''' const routeChanged48=dpRouteChanged48(l,h||L.trim(),p||I.trim(),Ak,As,w,T);
 const filingVisiblePath=(te?Z:preparedIsCurrent?preparedDestination.path:routeChanged48||preparedDestination?"":Z||l.proposed_path||"").trim();''')
edit('const simpleReady=bs&&!archivedLocation(l)&&!archiveDuplicateConfirmed(l);',
     'const simpleReady=bs&&!archivedLocation(l)&&(!archiveDuplicateConfirmed(l)||correctable48);')
until(' const simplePlace=filingVisiblePath.split(', ' return o.jsxs("div",{className:"pilot-detail simple-sheet"',
      fragment("guidance.js"))
edit('children:"Reclasser"}),(!archivedLocation(l)||filingSucceeded(l)||!bs)&&o.jsx(TreatedButton',
     '''children:filingSucceeded(l)?"Reclasser":"Voir l’existant"}),!(simpleReady&&outgoing48)&&(!archivedLocation(l)||filingSucceeded(l)||!bs)&&o.jsx(TreatedButton''')
edit('}),(Il||l.error_message&&!archiveDuplicateConfirmed(l))&&o.jsx(FilingGuidance,{',
     '}),!latestProblem48&&(Il||l.error_message&&!archiveDuplicateConfirmed(l))&&o.jsx(FilingGuidance,{')
edit('}),!(bs&&archivedLocation(l))&&o.jsx(ArchiveDuplicateNotice,{doc:l',
     '}),!correctable48&&!(bs&&archivedLocation(l))&&o.jsx(ArchiveDuplicateNotice,{doc:l')
edit('l.status==="DUPLICATE"?"Déjà reçue":l.dry_run?"Classement simulé":"Classement local"',
     '''l.status==="DUPLICATE"?"Déjà reçue":l.dry_run?"Classement simulé":filingSucceeded(l)?"Document classé":clearStatus(l)''')
edit('  flow.fail(error);\n  const occurrence=docPilotWorkflowLog("filing.error"',
     '''  if([400,409,422].includes(error.status)&&!["archive_duplicate","file_exists"].includes(error.detail?.code)&&dpProblem48(error.message)){
   dpFilingFlow.close();
   docPilotWorkflowLog("filing.error",{id:l.id,httpStatus:error.status,backendReported:!!error.supportReported});
   Mt(error.message);return;
  }
  flow.fail(error);
  const occurrence=docPilotWorkflowLog("filing.error"''')
edit('className:"simple-top",children:', 'className:"simple-top",onChangeCapture:invalidate48,children:')
edit('className:"pilot-back",onClick:t,children:"← Documents"',
     'className:"pilot-back",disabled:simpleBusy,onClick:t,children:"← Documents"')
edit('o.jsx(ProgramTrashButton,{doc:l,onRemove:r})','o.jsx(ProgramTrashButton,{doc:l,onRemove:r,disabled:simpleBusy})')
edit('simpleReady&&o.jsx("button",{className:"pilot-primary simple-go",',
     '''typeChange48&&simpleReady?o.jsx("button",{className:"pilot-primary simple-go",disabled:simpleBusy||!remoteState?.configured||remoteState.interrupted||filingArchiveCheckPending(l)||!!draft&&!resumed,onClick:applyType48,children:"Appliquer le type"}):
     !outgoing48&&simpleReady&&o.jsx("button",{className:"pilot-primary simple-go",''')
edit('children:Tn?"Traitement…":!filingVisiblePath?"Préparer":l.dry_run?"Valider en simulation":"Classer"',
     'children:Tn?"Traitement…":correctable48?"Vérifier les corrections":!filingVisiblePath?"Préparer":l.dry_run?"Valider en simulation":"Classer"')
edit('className:"pilot-simple-fields",children:', 'className:"pilot-simple-fields","data-monetary":archiveMonetary(Ak)?"yes":"no",children:')
edit('select",{value:As,onChange:E=>Aset(E.target.value)','select",{"data-filing-field":"subtype",disabled:simpleBusy,value:As,onChange:E=>Aset(E.target.value)')
edit('input",{value:L,onChange:E=>O(E.target.value)', 'input",{"data-filing-field":"supplier",disabled:simpleBusy,value:L,onChange:E=>O(E.target.value)')
edit('input",{value:j,onChange:E=>S(E.target.value)', 'input",{"data-filing-field":"number",value:j,onChange:E=>S(E.target.value)')
edit('type:"number",min:"1900",max:"2100",value:T,onChange:E=>Hc(E.target.value)',
     '"data-filing-field":"year",disabled:simpleBusy,type:"number",min:"1900",max:"2100",value:T,onChange:E=>Hc(E.target.value)')
edit('"data-filing-field":"folder",value:filingVisiblePath', '"data-filing-field":"folder",disabled:simpleBusy,value:filingVisiblePath')
for field, tail in (("supplier","value:h"),("company","value:p"),("number","value:j"),("date",'type:"date",value:w'),
                    ("amount",'disabled:!archiveMonetary(Ak),inputMode:"decimal"'),("currency","disabled:!archiveMonetary(Ak),value:_")):
    attr = f'"data-filing-field":"{field}",'
    edit(attr + tail, attr + f'...marker48("{field}"),disabled:simpleBusy,' + tail.replace("disabled:!archiveMonetary(Ak),",""))
for label in ('"Total à payer",o.jsx("input",{"data-filing-field":"amount"', '"Devise",o.jsx("select",{"data-filing-field":"currency"'):
    start='o.jsxs("label",{children:[' + label
    edit(start, "archiveMonetary(Ak)&&"+start)
until('    l.confidence?.invoice_roles?.detail?.startsWith("Vente")', '    draft&&!resumed&&!archiveDuplicateConfirmed(l)',fragment("info.js"))
edit('className:"simple-options",children:', 'className:"simple-options",onToggle:event=>{if(event.currentTarget===event.target)setOptionsOpen48(event.currentTarget.open)},children:')
edit('o.jsx(DocDiagnostics,{doc:l,onChanged:', 'optionsOpen48&&o.jsx(DocDiagnostics,{doc:l,onChanged:')
edit('o.jsx(TreatedButton,{doc:l,back:t})','o.jsx(TreatedButton,{doc:l,back:t,disabled:simpleBusy})')
edit('children:"Ce document est déjà classé. Classement bloqué."}),\n   o.jsxs("details",{children:[o.jsx("summary",{children:"Voir l’emplacement de la copie"}),\n    ...info.matches.map(path=>o.jsx("b",{children:path},path))]})',
     '''children:"Ce document est déjà classé."}),
   o.jsx("b",{children:info.matches[0]}),
   info.matches.length>1&&o.jsxs("details",{children:[o.jsx("summary",{children:"Autres emplacements"}),
     ...info.matches.slice(1).map(path=>o.jsx("b",{children:path},path))]})''')
edit('children:"Doublon : classement supplémentaire bloqué"', 'children:"Doublon possible · classement suspendu"')
edit('children:"Contrôlez le document déjà classé avant de conserver un autre exemplaire."',
     'children:"Vérifiez le fournisseur, le destinataire et le numéro de facture."')
insert('function dpName40Extension(value)', fragment("preview.js"))
until('o.jsxs("div",{className:"pilot-pdf-card",children:[',
      ',C&&o.jsx("div",{className:"pilot-modal-backdrop"',
      'o.jsx(DpPreview48,{doc:l},l.id)')

# Lazy destinations and diagnostics. The list already has the status and
# required fields, and therefore needs no recurring per-document requests.
until('o.jsx("span",{children:"Dossier proposé"}),o.jsx("b",{children:doc.proposed_path||',
      '    !dpDraft(doc)&&!archiveDuplicateFound(doc)&&doc.status==="TO_VALIDATE"&&!quickFilingReady(doc)',
      '''!archiveDuplicateConfirmed(doc)&&o.jsx("b",{children:dpPlace48(doc.proposed_path||"")||"Dossier à confirmer"}),
     !dpDraft(doc)&&!archiveDuplicateFound(doc)&&doc.status==="TO_VALIDATE"&&dpReview48(doc).field!=="outgoing"&&
       o.jsx(DpQuickFolder48,{doc,onChanged,simulation,onOpen}),
''')
edit('doc.status!=="DUPLICATE"&&o.jsx(DocDiagnostics,{doc,onChanged}),o.jsx(ArchiveDuplicateNotice,',
     'o.jsx(ArchiveDuplicateNotice,')
edit('return "Aucun fichier identique trouvé dans les archives vérifiées.";','return "";')
edit('const review=page==="home";', '''const review=page==="home";
 const [controls48,setControls48]=N.useState(false);''')
edit('className:"wine-technical",children:[o.jsx("summary",{children:"Contrôle de l’archive et synchronisation"}),o.jsx(ArchiveScanControl,{onChanged}),o.jsx(SyncDashboard,{})]',
     '''className:"wine-technical",onToggle:e=>{if(e.target===e.currentTarget)setControls48(e.currentTarget.open)},children:[
        o.jsx("summary",{children:"Contrôle de l’archive et synchronisation"}),
        controls48&&o.jsx(ArchiveScanControl,{onChanged}),controls48&&o.jsx(SyncDashboard,{})]''')
edit('const other=filtered.filter(doc=>!cards.includes(doc));','const cardSet48=new Set(cards);const other=filtered.filter(doc=>!cardSet48.has(doc));')
edit('o.jsx("small",{children:"Vérifiez le fournisseur, le destinataire et le numéro de facture."})',
     '''o.jsx("small",{children:"Vérifiez le fournisseur, le destinataire et le numéro de facture."}),
     onArchiveChecked&&filingArchiveCheckPending(doc)&&o.jsx("button",{type:"button",className:"pilot-secondary",onClick:onArchiveChecked,children:"Vérifier à nouveau"})''')
edit('!quickFilingReady(doc)&&o.jsx("button",{type:"button",className:"pilot-secondary",disabled:busy!==null,',
     '!quickFilingReady(doc)&&!dpExactCopy(doc)&&o.jsx("button",{type:"button",className:"pilot-secondary",disabled:busy!==null,')
edit('N.useEffect(()=>{load()},[doc.id,doc.proposed_path,doc.proposed_filename,doc.legal_entity_id,doc.creditor_id,doc.invoice_date,doc.amount_minor,doc.currency]);',
     '''N.useEffect(()=>{load()},[doc.id,doc.proposed_path,doc.proposed_filename,doc.legal_entity_id,doc.creditor_id,doc.invoice_number,doc.invoice_date,doc.amount_minor,doc.currency]);''')
edit('refresh();const timer=setInterval(refresh,4000);return()=>{live=false;clearInterval(timer)}},[doc.id,doc.status,doc.invoice_date]);',
     'const stop=dpPoll48(refresh,()=>10000);return()=>{live=false;stop()}},[doc.id,doc.status,doc.invoice_date]);')
# Keep a visible indication of the actual issue if the review expires.
insert('  if (/disque|espace (libre|sur le PC)/i.test(reason))',
       '  if (/^Vérification expirée/.test(reason)) return [reason,"draft"];\n')
# Poll only visible tabs and avoid concurrent status requests. A new action
# (upload, update, dismissal) still requests fresh data immediately.
edit('  check();const timer=setInterval(check,15000);\n  return()=>{live=false;clearInterval(timer)};',
     '''  const stop=dpPoll48(check,()=>15000);
  return()=>{live=false;stop()};''')
edit('te=N.useCallback(async()=>{try{i(dpIndexPaths(await F.documents()))}catch(C){O(',
     '''documentsRequest48=N.useRef(0),te=N.useCallback(async()=>{
 const seq=++documentsRequest48.current;
 try{const rows=await F.documents();if(seq===documentsRequest48.current)i(dpIndexPaths(rows))}catch(C){if(seq===documentsRequest48.current)O(''')
edit('N.useEffect(()=>{te(),F.settings().then(a).catch(()=>{});window.addEventListener("docpilot-copy-dismissed",te);const C=window.setInterval(te,3000);return()=>{window.clearInterval(C);window.removeEventListener("docpilot-copy-dismissed",te)}},[te]);',
     '''const onSheet48=N.useRef(false);onSheet48.current=u!==null;
 N.useEffect(()=>{F.settings().then(a).catch(()=>{});window.addEventListener("docpilot-copy-dismissed",te);const stop=dpPoll48(te,()=>onSheet48.current?15000:3500);return()=>{stop();++documentsRequest48.current;window.removeEventListener("docpilot-copy-dismissed",te)}},[te]);''')
edit('N.useEffect(()=>{refresh();const timer=setInterval(refresh,1000);return()=>clearInterval(timer)},[]);',
     '''N.useEffect(()=>dpPoll48(refresh,()=>active?1000:15000,()=>active),[active]);''')
edit('N.useEffect(()=>{load();const id=setInterval(load,15000);return()=>{++seq.current;clearInterval(id)}},[]);',
     '''N.useEffect(()=>{const stop=dpPoll48(load,()=>15000);return()=>{++seq.current;stop()}},[]);''')
source += '\nconst dpCss48=document.createElement("style");dpCss48.textContent=' + json.dumps(fragment("visual.css"),ensure_ascii=False) + ';document.head.appendChild(dpCss48);\n'
# Focus on an editable invoice field doesn't submit a request. Actual filing,
# reanalysis, uploads, and mandatory-update handling retain the version check.
edit('function onFirstEdit(event) {\n    const field=selectors(event);',
     '''function onFirstEdit(event) {
    const field=selectors(event);
    if(!mandatory && field?.matches('.simple-sheet [data-filing-field]'))return;''')
(HERE / "interface.mjs").write_text(source, encoding="utf-8", newline="\n")
