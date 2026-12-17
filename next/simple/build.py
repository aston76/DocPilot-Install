from pathlib import Path
s=Path("doublons/quick.mjs").read_text(encoding="utf8")
def replace(a,b):
 global s
 assert s.count(a)==1,(a,s.count(a))
 s=s.replace(a,b)
def cut(a,b):
 global s
 i=s.index(a);j=s.index(b,i)
 v=s[i:j];s=s[:i]+s[j:];return v
replace('if(compact&&!blocked)return null;', 'if(!blocked)return null;')
replace('if(checkedText&&(compact||!showFilingArchiveScanNotice(doc,info)))','if(checkedText&&!doc.confidence?.naming_review?.detail&&(compact||!showFilingArchiveScanNotice(doc,info)))')
replace('const section=input.closest("details");if(section)section.open=true;', 'for(let a=input.parentElement;a;a=a.parentElement)if(a.tagName==="DETAILS")a.open=true;')
replace('qs(true);Mt(null);','qs(true);Mt(null);dpFilingFlow.minimize();')
replace('flow.finish(filed);\n  if(filingSucceeded(filed))dpRemove(l);','flow.finish(filed);\n  if(filingSucceeded(filed)){dpRemove(l);dpFilingFlow.close()}else dpFilingFlow.restore();')
replace('}finally{qs(false)}','}finally{qs(false);if(dpFilingFlow.get()?.minimized)dpFilingFlow.restore()}')
replace('flow.stop(2,"Confirmez le dossier proposé avant de classer.","Vérifier le dossier",()=>focusDetail("folder"),"review");','flow.stop(2,"Vérifiez la destination.","Vérifier",()=>focusDetail("folder"),"review");if(savedPath||proposedPath)dpFilingFlow.close();')
replace('if(savedPath||proposedPath)dpFilingFlow.close();','if(savedPath)dpFilingFlow.close();')
start=s.index('return o.jsxs("div",{className:"pilot-detail",children:[o.jsxs("div",{className:"pilot-detail-head"')
end=s.index(',C&&o.jsx("div",{className:"pilot-modal-backdrop"',start)
old=s[start:end]
def part(a,b):
 i=old.index(a)
 return old[i:old.index(b,i)]
head=part('o.jsxs("div",{className:"pilot-detail-head"',',o.jsxs("div",{className:"pilot-detail-title"')
alerts=part('(Il||l.error_message',',o.jsxs("div",{className:"pilot-detail-grid"')
pdf=part('o.jsxs("div",{className:"pilot-pdf-card"',',o.jsxs("div",{className:"pilot-review-card"')
pdf=pdf.replace('src:F.pdfUrl(l.id)','src:F.pdfUrl(l.id)+"#view=FitH&pagemode=none"')
fields=part('o.jsxs("div",{className:"pilot-simple-fields"',',((lo=l.confidence')
assert fields.endswith(']})]})')
fields=fields[:-3]
fields=fields.replace('l.confidence?.invoice_date?.detail&&','false&&').replace('l.confidence?.amount?.detail&&','false&&').replace('Société destinataire','Destinataire')
extra=part('o.jsx(DocPilotName40,',',o.jsxs("details",{className:"pilot-review-options"')
extra+=','+part('l.confidence?.requests?.detail&&',',o.jsxs("div",{className:"pilot-simple-fields"')
extra+=','+part('((lo=l.confidence',',!archiveDuplicateConfirmed(l)&&o.jsx(DpDraftButtons')
i=fields.rindex(',o.jsxs("label",{children:[')
extra+=fields[i:-3]
fields=fields[:i]+"]})"
draft=part('!archiveDuplicateConfirmed(l)&&o.jsx(DpDraftButtons',',filingBlockers.length>0&&o.jsx("button"')
primary=part('o.jsx("button",{className:"pilot-primary pilot-full",disabled:Tn',']}):o.jsxs(o.Fragment,{children:[o.jsxs("div",{className:"pilot-result"')
primary=primary.replace('"pilot-primary pilot-full"','"pilot-primary simple-go"').replace('"Préparer le classement"','"Préparer"').replace('"Valider et classer"','"Classer"')
other=old[old.index('o.jsxs(o.Fragment,{children:[o.jsxs("div",{className:"pilot-result"'):]
assert other.endswith(']})]})]})')
other=other[:-6]
main='''const simpleReady=bs&&!archivedLocation(l)&&!archiveDuplicateConfirmed(l);
 const simpleTitle=archiveDocumentTypes.find(([key])=>key===Ak)?.[1]||"Document";
 const simpleBusy=Tn||R||filingRechecking;
 const simplePlace=filingVisiblePath.split(/[\\\\/]/).filter(Boolean).slice(-2).join(" · ");
 const simpleIssue=review40&&!confirmed40?review40:filingBlockers[0];
 return o.jsxs("div",{className:"pilot-detail simple-sheet",children:[
 HEAD,
 o.jsxs("section",{className:"simple-top",children:[
  o.jsxs("div",{className:"simple-line",children:[
    o.jsx("h1",{title:l.original_filename,children:simpleTitle+(j?" "+j:"")}),
    o.jsx("span",{className:"pilot-pill pill-"+l.status,children:clearStatus(l)}),
    simpleReady&&PRIMARY]}),
  simpleReady?o.jsxs(o.Fragment,{children:[
    FIELDS,
    l.confidence?.invoice_roles?.detail?.startsWith("Vente")&&o.jsx("strong",{children:l.confidence.invoice_roles.detail}),
    o.jsxs("div",{className:"simple-line simple-info",children:[
      o.jsx("span",{id:"filing-detail-blockers",role:"status",children:simpleBusy?"Vérification en cours…":simpleIssue|| (simplePlace?"Destination · "+simplePlace:"DocPilot va rechercher le dossier.")}),
      review40&&!confirmed40&&o.jsx("button",{type:"button",className:"pilot-secondary",disabled:simpleBusy,onClick:()=>setTypeApproval40(approvalKey40(Ak)),children:"Confirmer le type"}),
      filingArchiveCheckPending(l)&&o.jsx("button",{className:"pilot-secondary",disabled:simpleBusy,onClick:recheckFilingArchive,children:"Vérifier à nouveau"}),
      !simpleIssue&&simplePlace&&o.jsx("button",{className:"pilot-text-button",onClick:()=>focusDetail("folder"),children:"Modifier le dossier"})
    ]}),
    draft&&!resumed&&DRAFT,
    o.jsxs("details",{className:"simple-options",children:[o.jsx("summary",{children:"Type, nom et options de classement"}),
     o.jsxs("div",{className:"pilot-review-card",children:[EXTRA,!draft||resumed?DRAFT:null,
     filingBlockers.length>0&&o.jsx("button",{className:"pilot-secondary",disabled:simpleBusy,onClick:showFilingSteps,children:"Voir les étapes"})]})]})
  ]}):bs?(archivedLocation(l)?o.jsxs(o.Fragment,{children:[o.jsx(ArchiveResult,{doc:l}),o.jsx(TreatedButton,{doc:l,back:t})]}):null):OTHER
 ]}),ALERTS,PDF]'''
import re
parts=dict([('HEAD',head),('FIELDS',fields),('EXTRA',extra),('PRIMARY',primary),('DRAFT',draft),('OTHER',other),('ALERTS',alerts),('PDF',pdf)])
main=re.sub("|".join(parts),lambda m:parts[m[0]],main)
main=main[:-1]
s=s[:start]+main+s[end:]
css=Path('simple/style.css').read_text(encoding='utf8')
s+='\nconst simpleStyle=document.createElement("style");simpleStyle.textContent='+repr(css)+';document.head.appendChild(simpleStyle);\n'
Path('simple/fiche.mjs').write_text(s,encoding='utf8')

