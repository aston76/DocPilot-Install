// Browser-local drafts contain edited form fields only. The original stays in DocPilot.
function dpDraftKey(doc){
 return "docpilot.filing.v1."+doc.id+"."+encodeURIComponent(doc.received_at||"");
}
function dpSnapshot(doc){
 return JSON.stringify([doc.id,doc.received_at,doc.original_filename,doc.pdf_size,doc.status,doc.legal_entity_id,
   doc.creditor_id,doc.invoice_date,doc.year,doc.amount_minor,doc.invoice_number,doc.currency,doc.proposed_path,
   doc.proposed_filename,archiveDocumentInfo(doc).document_type,archiveDocumentInfo(doc).document_subtype]);
}
function dpDraft(doc){
 if(!doc?.id||!doc.received_at)return null;
 try{
  const d=JSON.parse(localStorage.getItem(dpDraftKey(doc))||"null");
  return d&&d.version===1&&d.values&&d.name===doc.original_filename?d:null;
 }catch{return null}
}
function dpSave(doc,values){
 if(!doc?.received_at||!["TO_VALIDATE","VALIDATED","ERROR"].includes(doc.status)||archiveDuplicateConfirmed(doc))
   throw Error("Cette fiche ne peut pas être enregistrée en attente.");
 const d={version:1,name:doc.original_filename,snapshot:dpSnapshot(doc),values,at:Date.now()};
 localStorage.setItem(dpDraftKey(doc),JSON.stringify(d));
 if(dpDraft(doc)?.at!==d.at)throw Error("Brouillon non enregistré.");
 return d;
}
function dpRemove(doc){
 try{localStorage.removeItem(dpDraftKey(doc));return true}catch{return false}
}
function dpSamePath(a,b){
 const norm=v=>String(v||"").replaceAll("\\","/").toLowerCase();
 return !!a&&!!b&&norm(a)===norm(b);
}
function dpOriginal(doc){
 const link=/^Doublon du document #([0-9]+)$/.exec(doc.error_message||"");
 return link&&Number(link[1])!==doc.id?Number(link[1]):null;
}
function dpHandled(doc,docs){
 if(doc.status!=="DUPLICATE")return false;
 const target=dpOriginal(doc),hits=archiveDuplicateInfo(doc).matches;
 const original=target&&docs.find(item=>item.id===target);
 return !!original&&filingSucceeded(original)&&Array.isArray(hits)&&hits.length===1&&dpSamePath(hits[0],original.final_path);
}
function dpAttention(doc,docs){return ci(doc)&&!dpHandled(doc,docs)}
function dpMoved(doc){
 if(!filingSucceeded(doc)||!doc.final_path)return "";
 const evidence=archiveDuplicateInfo(doc),hits=evidence.matches;
 return !evidence.peer_pending?.length&&Array.isArray(hits)&&hits.length===1&&!dpSamePath(hits[0],doc.final_path)?hits[0]:"";
}
function dpPathNote(doc){
 const moved=dpMoved(doc),info=archiveDuplicateInfo(doc);
 if(moved)return "Un PDF identique est indexé à un autre emplacement. Vérifiez le chemin avant toute modification. "+moved;
 if(info.peer_pending?.length)return "L’index partagé signale encore une copie à vérifier après synchronisation.";
 return "";
}
async function dpConnection(id){
 const path="/api/v1/local-filing/status"+(id?"?document_id="+Number(id):"");
 const r=await docPilotFetch(path,{cache:"no-store"});
 if(!r.ok)throw Error("Diagnostic de connexion indisponible.");
 const data=await r.json();
 if(typeof data.interrupted!=="boolean"||typeof data.configured!=="boolean")throw Error("État de l’archive inconnu.");
 return data;
}
async function dpCheck(doc,quick=false){
 if(quick&&dpDraft(doc))throw Error("Un brouillon existe. Ouvrez la fiche pour le reprendre.");
 const [remote,current]=await Promise.all([dpConnection(doc.id),F.document(doc.id)]);
 if(remote.interrupted)throw Error("Synology Drive est hors connexion. Enregistrez un brouillon puis réessayez après reconnexion.");
 if(!remote.configured)throw Error("Dossier de travail à vérifier.");
 if(dpSnapshot(doc)!==dpSnapshot(current))throw Error("La fiche a changé. Rouvrez-la avant de classer.");
 if(archiveDuplicateConfirmed(current))throw Error("Un doublon a été détecté. Vérifiez le document.");
 if(filingArchiveCheckPending(current))throw Error(filingArchiveCheckMessage(current));
 return current;
}
function DpLocalStatus({docs,onOpen}){
 const [status,setStatus]=N.useState(null),[busy,setBusy]=N.useState(false),[error,setError]=N.useState("");
 const seq=N.useRef(0);
 async function load(){
  const n=++seq.current;
  try{
   const [remote,archive,sync]=await Promise.all([dpConnection(),V("/api/v1/archive/sha256"),V("/api/v1/sync/status").catch(()=>null)]);
   if(n===seq.current){setStatus({remote,archive,sync});setError("")}
  }catch{if(n===seq.current){setStatus(null);setError("Diagnostic indisponible. Vérifiez que DocPilot est ouvert.")}}
 }
 N.useEffect(()=>{load();const id=setInterval(load,15000);return()=>{++seq.current;clearInterval(id)}},[]);
 const drafts=docs.filter(d=>["TO_VALIDATE","VALIDATED","ERROR"].includes(d.status)&&dpDraft(d));
 const moved=docs.filter(dpMoved);
 const pending=docs.filter(d=>filingSucceeded(d)&&archiveDuplicateInfo(d).peer_pending?.length);
 const a=status?.archive,offline=status?.remote?.interrupted;
 const total=Number(a?.scan_errors)||0;
 const complete=a?.verification_complete===true&&!a.running&&!total;
 const blocked=offline||!complete||!status?.remote?.configured;
 const heading=offline?"Synology Drive hors connexion":!status?"Diagnostic de l’archive":!status.remote.configured?"Dossier à vérifier":a.running?"Vérification de l’archive en cours":!complete?"Contrôle de l’archive incomplet":"Archive locale vérifiée";
 const confirmed=status?.sync?.files?.filter(f=>f.state==="synced"&&f.percent===100).length||0;
 const button=(text,action,key)=>o.jsx("button",{type:"button",className:"pilot-secondary",onClick:action,children:text},key);
 return o.jsxs("section",{className:"dp-local",style:{padding:"14px 18px",border:"1px solid var(--wine-border,#cfc9c3)",borderLeft:"4px solid "+(blocked?"#bc782f":"#3a8467"),borderRadius:12,margin:"10px 0",display:"grid",gap:7},children:[
  o.jsx("strong",{role:"status",children:heading}),
  error&&o.jsx("span",{role:"alert",children:error}),
  status&&o.jsx("span",{children:(total?total+" fichiers non vérifiés dans l’archive active. ":"")+(offline?"Importez et préparez vos factures. Le classement attend la reconnexion. ":!complete?"Ouvrez une fiche pour contrôler ses doublons. ":"")+(confirmed?confirmed+" synchronisation(s) confirmée(s) par le client.":"Réception sur le NAS non confirmée.")}),
  drafts.length>0&&o.jsx("strong",{children:"Brouillons sur ce navigateur · "+drafts.length}),
  ...drafts.map(d=>button("Reprendre · "+(d.proposed_filename||d.original_filename),()=>onOpen(d.id),"draft"+d.id)),
  ...moved.map(d=>button("Emplacement à vérifier · #"+d.id,()=>onOpen(d.id),"path"+d.id)),
  ...pending.map(d=>button("Copie signalée par l’index partagé · #"+d.id,()=>onOpen(d.id),"peer"+d.id)),
  o.jsxs("div",{style:{display:"flex",flexWrap:"wrap",gap:8},children:[
   button("Vérifier la connexion",load,"refresh"),
   o.jsx("button",{type:"button",className:"pilot-secondary",disabled:busy||!!a?.running||!status?.remote?.configured,onClick:async()=>{
    setBusy(true);try{await V("/api/v1/archive/sha256/scan",{method:"POST"});await load()}
    catch{setError("Le contrôle n’a pas démarré. Vérifiez le dossier et réessayez.")}finally{setBusy(false)}
   },children:busy||a?.running?"Vérification…":"Relancer le contrôle de l’archive"})
  ]})
 ]});
}
function DpDraftButtons({doc,values,restore,busy,resumed,onVersion}){
 const [note,setNote]=N.useState(""),[failed,setFailed]=N.useState(false);
 const draft=dpDraft(doc);
 const stale=draft&&draft.snapshot!==dpSnapshot(doc);
 function message(value,problem=false){setNote(value);setFailed(problem)}
 return o.jsxs("div",{style:{display:"grid",gap:8,margin:"12px 0"},children:[
  o.jsx("small",{children:draft?(stale?"La fiche a changé depuis la sauvegarde. Vérifiez les champs avant de reprendre.":resumed?"Brouillon repris. Vérifiez les champs avant de valider.":"Brouillon en attente sur ce navigateur."):"Vous pouvez garder vos corrections dans ce navigateur sans classer la facture."}),
  o.jsx("button",{type:"button",disabled:busy,className:"pilot-secondary",onClick:()=>{
    if(draft&&!resumed&&!window.confirm("Remplacer le brouillon de cette fiche par les champs affichés ?"))return;
    try{const d=dpSave(doc,values);onVersion(d.at);message("Brouillon enregistré sur ce navigateur. Aucun fichier classé.")}
    catch{message("Sauvegarde impossible. Gardez cette fiche ouverte et vérifiez le stockage du navigateur.",true)}
  },children:draft?"Actualiser le brouillon":"Garder en attente"}),
  draft&&o.jsx("button",{type:"button",disabled:busy,className:"pilot-secondary",onClick:()=>{
   if(!window.confirm("Reprendre les valeurs du brouillon à la place des champs affichés ?"))return;
   restore(draft.values);onVersion(draft.at);message("Brouillon repris. Contrôlez les informations et le dossier.")
  },children:"Reprendre le brouillon"}),
  draft&&o.jsx("button",{type:"button",disabled:busy,className:"pilot-text-button",onClick:()=>{
   if(!window.confirm("Effacer seulement le brouillon de ce navigateur ? La facture restera dans DocPilot."))return;
   if(dpRemove(doc)){onVersion(0);message("Brouillon effacé.")}else message("Suppression impossible.",true)
  },children:"Effacer le brouillon"}),
  note&&o.jsx("span",{role:failed?"alert":"status",children:note})
 ]});
}
