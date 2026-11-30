"""Install the shared filing review fix into the Windows web asset."""

from pathlib import Path


def replace_one(source, before, after):
    if source.count(before) != 1:
        raise ValueError(f'Point de modification de la fiche introuvable ou ambigu : {before[:90]}')
    return source.replace(before, after, 1)


SAVE = r''',Ol=async E=>{
 if(!l||Tn||filingBlockers.length)return;
 qs(true);Mt(null);
 try{
  let je=h?Number(h):null,Jt=p?Number(p):null;
  if(!je&&L.trim()){
   const supplier=await F.createEntity(L.trim(),[]);
   je=supplier.id;
   a(entries=>entries.some(entry=>entry.id===je)?entries:[...entries,supplier]);
   v(String(je));O("");
  }
  if(!Jt&&I.trim()){
   const creditor=await F.createCreditor(I.trim(),[]);
   Jt=creditor.id;
   d(entries=>entries.some(entry=>entry.id===Jt)?entries:[...entries,creditor]);
   g(String(Jt));ee("");
  }
  await saveArchiveDocumentType(l.id,Ak,As);
  const corrected=await F.correct(l.id,{
   legal_entity_id:je,creditor_id:Jt,invoice_date:w||null,year:T?Number(T):null,
   amount:archiveMonetary(Ak)?c.trim()||null:null,
   invoice_number:j||null,currency:archiveMonetary(Ak)?_||null:null,
   ...(y?{proposed_filename:Fe.trim()||null}:{}),
   ...(filingOverride?{proposed_path:filingOverride}:{})
  });
  i(corrected);
  const savedPath=String(corrected.proposed_path||"").trim();
  me(savedPath);setPreparedDestination(null);
  if(archiveDuplicateFound(corrected)){
   Ml(false);n();return;
  }
  if(!savedPath||savedPath!==filingVisiblePath){
   Ml(false);
   if(!savedPath){
    const proposal=await detailFilingProposal(corrected);
    const proposedPath=String(proposal.path||"").trim();
    if(!proposedPath){
     Mt("Aucun dossier proposé pour ces informations. Choisissez le sous-dossier de classement.");
    }else{
     setPreparedDestination({path:proposedPath,draft:detailFilingDraft(String(je||""),String(Jt||""))});
     me(proposedPath);
    }
    setDestinationRoot(proposal.root||"");
   }
   we(false);n();return;
  }
  const filed=await F.validate(l.id,E);
  i(filed);Ml(false);n();
 }catch(error){
  if(error.detail?.code==="file_exists")Ml(true);
  else Mt(error.message||String(error));
 }finally{qs(false)}
};'''


FILING_STATE = r'''
 const filingBlockers=detailFilingBlockers(l,{supplier:h||L.trim(),creditor:p||I.trim(),kind:Ak,date:w,amount:c,currency:_});
 function detailFilingDraft(supplier,creditor){return JSON.stringify([supplier,creditor,Ak,As,w,T,c.trim(),j,_])}
 const filingDraft=detailFilingDraft(h||L.trim(),p||I.trim());
 const preparedIsCurrent=preparedDestination?.draft===filingDraft;
 const filingVisiblePath=(te?Z:preparedDestination&&!preparedIsCurrent?"":Z||l.proposed_path||"").trim();
 const filingOverride=te?Z.trim():preparedIsCurrent?preparedDestination.path:"";
 const archiveCheckIncomplete=archiveDuplicateInfo(l).verification_complete===false;
 async function recheckFilingArchive(){
  if(filingRechecking||Tn)return;
  setFilingRechecking(true);Mt(null);
  try{
   const fresh=await F.document(l.id);
   const evidence=fresh.confidence?.archive_duplicate;
   const checked=archiveDuplicateInfo(fresh);
   if(!evidence||!Array.isArray(checked?.matches)||typeof checked.verification_complete!=="boolean"){
    throw Error("L’état de vérification de l’archive est indisponible.");
   }
   i(current=>current?.id===fresh.id?{...current,confidence:{...current.confidence,archive_duplicate:evidence}}:current);
  }catch(error){Mt(error.message||String(error));}
  finally{setFilingRechecking(false);}
 }
'''


def patch_detail(source):
    if source.count('function kp({id:e,onBack:t,onChanged:n,onDelete:r})') != 1:
        raise ValueError('La fiche Windows attendue est absente ou ambiguë.')
    start = source.index('function kp({id:e,onBack:t,onChanged:n,onDelete:r})')
    end = source.index('function Np()', start)
    detail = source[start:end]
    detail = replace_one(detail, '[Oc,Ml]=N.useState(!1);',
                         '[Oc,Ml]=N.useState(!1),[preparedDestination,setPreparedDestination]=N.useState(null),[filingRechecking,setFilingRechecking]=N.useState(false);')
    detail = replace_one(detail, 'N.useEffect(()=>{F.document(e).then(',
                         'N.useEffect(()=>{setPreparedDestination(null);F.document(e).then(')
    detail = replace_one(detail, 'if(l){A(!0),Mt(null);try{const E=await F.reanalyze',
                         'if(l){A(!0),Mt(null),setPreparedDestination(null);try{const E=await F.reanalyze')
    save_start = detail.index(',Ol=async E=>')
    save_end = detail.index(';if(!l)return', save_start)
    detail = detail[:save_start] + SAVE + '\n' + detail[save_end + 1:]
    detail = replace_one(detail, 'return o.jsxs("div",{className:"pilot-detail",children:[o.jsxs("div",{className:"pilot-detail-head"',
                         FILING_STATE + 'return o.jsxs("div",{className:"pilot-detail",children:[o.jsxs("div",{className:"pilot-detail-head"')
    detail = replace_one(detail, 'children:Z||l.proposed_path||"Dossier à confirmer"',
                         'children:filingVisiblePath||"Dossier à confirmer"')
    detail = replace_one(detail, 'value:Z,onChange:E=>{me(E.target.value),we(!0)}',
                         'value:preparedDestination&&!preparedIsCurrent&&!te?"":Z,onChange:E=>{me(E.target.value),we(!0),setPreparedDestination(null)}')
    detail = replace_one(detail, 'relative&&(me(relative),we(!0),ne(!1))',
                         'relative&&(me(relative),we(!0),ne(!1),setPreparedDestination(null))')
    detail = replace_one(detail, 'o.jsx("button",{className:"pilot-primary pilot-full",disabled:archiveDuplicateFound(l)||Tn||!(h||L.trim())||!(p||I.trim())||!(Z||l.proposed_path)||archiveMonetary(Ak)&&(!w||!c||!_),onClick:()=>Ol(),children:Tn?"Classement…":l.dry_run?"Valider en simulation":"Valider et classer"})',
                         'filingBlockers.length>0&&o.jsx("p",{id:"filing-detail-blockers",className:"pilot-head-hint",role:"status",children:filingBlockers.join(" ")}),'
                         'archiveCheckIncomplete&&o.jsx("button",{className:"pilot-secondary",disabled:filingRechecking||Tn,onClick:recheckFilingArchive,children:filingRechecking?"Vérification de l’archive…":"Vérifier de nouveau l’archive"}),'
                         'o.jsx("button",{className:"pilot-primary pilot-full",disabled:Tn||filingRechecking||filingBlockers.length>0,"aria-describedby":filingBlockers.length?"filing-detail-blockers":undefined,onClick:()=>Ol(),children:Tn?"Traitement…":!filingVisiblePath?"Préparer le classement":l.dry_run?"Valider en simulation":"Valider et classer"})')
    helper = Path(__file__).with_name('filing_ui.js').read_text(encoding='utf-8').strip()
    source = source[:start] + '\n' + helper + '\n' + detail + source[end:]
    return replace_one(source, 'function archiveCreditorAllowed(name){return ["viniwine","wineoclock"].includes(String(name).toLowerCase().replace(/[^a-z]/g,""))}',
                       'function archiveCreditorAllowed(name){return ["viniwine","viniwinesarl","wineoclock"].includes(String(name).normalize("NFKD").toLowerCase().replace(/[^a-z]/g,""))}')
