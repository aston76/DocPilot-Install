const dpRecentFiles=new Map();
function dpIndexPaths(rows){
 dpRecentFiles.clear();
 for(const row of rows)if(filingSucceeded(row)&&row.final_path)dpRecentFiles.set(row.id,row);
 return rows;
}
function dpQuickPath(doc){
 if(!doc)return "";
 const evidence=archiveDuplicateInfo(doc);
 if(evidence.algorithm==="SHA-256"&&Array.isArray(evidence.matches)&&evidence.matches.length)
  return evidence.matches.join(" · ");
 const source=doc.status==="DUPLICATE"&&dpRecentFiles.get(dpOriginal(doc));
 if(!source||doc.creditor_id&&doc.creditor_id!==source.creditor_id)return "";
 return dpMoved(source)||source.final_path;
}
function dpExactCopy(doc){
 if(!doc||doc.final_path||!treatedKey(doc))return false;
 if(doc.status==="DUPLICATE")return !!dpOriginal(doc);
 const info=archiveDuplicateInfo(doc);
 return doc.status==="TO_VALIDATE"&&info.algorithm==="SHA-256"&&
  Array.isArray(info.matches)&&info.matches.length>0&&!info.peer_pending?.length;
}
async function dpCancelCopy(doc){
 if(!dpExactCopy(doc))throw Error("Copie non confirmée.");
 if(doc.status==="DUPLICATE"){
  setTreated(doc,true);
  return;
 }
 const fresh=await F.document(doc.id);
 if(fresh.status!=="TO_VALIDATE"||!dpExactCopy(fresh)||dpSnapshot(fresh)!==dpSnapshot(doc)||
    dpQuickPath(fresh)!==dpQuickPath(doc))throw Error("La copie a changé. Actualisez la liste.");
 await F.reject(doc.id);
 window.dispatchEvent(new Event("docpilot-copy-dismissed"));
}
function CancelCopy({doc,disabled,back,posting}){
 const [waiting,wait]=N.useState(false),[error,report]=N.useState("");
 const lock=N.useRef(false);
 async function cancel(e){
  e.stopPropagation();
  if(lock.current||disabled||posting?.current)return;
  lock.current=true;
  if(posting)posting.current=true;
  wait(true);report("");
  let ok=false;
  try{await dpCancelCopy(doc);ok=true}
  catch(err){report(err.message||"Annulation impossible. Réessayez.")}
  finally{if(posting)posting.current=false;lock.current=false;wait(false)}
  if(ok&&back)back();
 }
 return o.jsxs(o.Fragment,{children:[o.jsx("button",{type:"button",disabled:disabled||waiting,
  className:posting?"dp-flow39-button dp-flow39-primary":"pilot-secondary",
  style:{whiteSpace:"normal",height:"auto",padding:"9px 12px",fontWeight:600},
  title:"Retirer cette copie de la file. Le fichier déjà classé reste intact.",
  onClick:cancel,children:waiting?"Annulation…":"Annuler le classement"}),
  error&&o.jsx("small",{role:"alert",children:error})]});
}
