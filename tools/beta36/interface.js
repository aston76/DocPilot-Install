// The API uses legal_entity for the invoice issuer and creditor for the receiving company.
function dpText(input){
 return String(input??"").normalize("NFD").replace(/[\u0300-\u036f]/g,"").replace(/[’']/g,"").toLowerCase().trim();
}
function dpMatches(doc,query,company){
 if(company&&doc.creditor_name!==company)return false;
 const value=dpText(query);
 if(!value)return true;
 const amount=doc.amount_minor==null?"":(doc.amount_minor/100).toFixed(2);
 const text=dpText([doc.original_filename,doc.proposed_filename,doc.final_filename,doc.final_path,
  doc.creditor_name,doc.legal_entity_name,doc.invoice_number,doc.invoice_date,doc.currency,amount,amount.replace(".",","),"#"+doc.id].join(" "));
 return value.split(/\s+/).every(part=>text.includes(part));
}
function dpDirectoryFilter(items,query){
 const normalized=dpText(query);
 return items.filter(record=>!normalized||dpText([record.name,...(record.identifier_details||[]).map(i=>i.label)].join(" ")).includes(normalized));
}
function DpDirectorySearch({query,setQuery,items,label}){
 const count=dpDirectoryFilter(items,query).length;
 return o.jsxs("div",{className:"dp-directory",children:[
  o.jsx("input",{type:"search",value:query,onChange:event=>setQuery(event.target.value),placeholder:label,"aria-label":label}),
  o.jsx("small",{role:"status",children:count+" / "+items.length}),
  o.jsx("button",{type:"button",className:"pilot-secondary",onClick:event=>{
   const name=event.currentTarget.closest(".dp-directory").parentElement.querySelector(".form-grid input");
   if(name){name.focus();name.scrollIntoView({block:"center"})}
  },children:"Ajouter une fiche"})
 ]});
}
function DpAiReminder({navigate}){
 const [expired,setExpired]=N.useState(false);
 N.useEffect(()=>{
  let live=true;
  async function read(){
   try{
    const state=await V("/api/v1/chatgpt/status");
    if(live)setExpired(!!state.enabled&&state.requires_reconnect===true);
   }catch{}
  }
  read();window.addEventListener("focus",read);
  return()=>{live=false;window.removeEventListener("focus",read)};
 },[]);
 if(!expired)return null;
 return o.jsxs("div",{className:"dp-ai-notice",children:[
  o.jsx("span",{children:"Connexion ChatGPT expirée. La lecture par IA est indisponible."}),
  o.jsx("button",{type:"button",className:"pilot-secondary",onClick:()=>navigate("settings","ia"),children:"Reconnecter ChatGPT"})
 ]});
}
function DpStatusBar({heading,blocked,total,confirmed,offline,complete,error,status,busy,load,rescan,button,onOpen,drafts,moved,pending}){
 const [open,setOpen]=N.useState(false),[stamp,setStamp]=N.useState("");
 const checks=pending.length+moved.length;
 const refresh=async()=>{await load();setStamp(new Date().toLocaleTimeString("fr-CH"))};
 return o.jsxs("section",{className:"dp-local"+(blocked?" dp-attention":""),children:[
  o.jsxs("div",{className:"dp-status-line",children:[
   o.jsxs("div",{className:"dp-status-text",children:[
    o.jsx("strong",{role:"status",children:heading}),
    o.jsx("span",{children:[total?total+(total===1?" fichier non vérifié":" fichiers non vérifiés"):"",checks?checks+(checks===1?" emplacement à contrôler":" emplacements à contrôler"):"",offline?"Préparation locale possible":""].filter(Boolean).join(" · ")})
   ]}),
   o.jsx("button",{type:"button",className:"pilot-secondary","aria-expanded":open,onClick:()=>setOpen(!open),children:open?"Masquer les contrôles":"Détails et contrôles"})
  ]}),
  error&&o.jsx("small",{role:"alert",children:error}),
  drafts.length>0&&o.jsxs("div",{className:"dp-queue",children:[
   o.jsx("strong",{children:"Brouillons sur ce navigateur"}),
   ...drafts.map(d=>button("Reprendre · "+(d.proposed_filename||d.original_filename),()=>onOpen(d.id),"draft"+d.id))
  ]}),
  open&&o.jsxs("div",{className:"dp-controls",children:[
   o.jsx("span",{children:(offline?"Le classement attend la reconnexion de Synology Drive. ":!complete?"Vérifiez les doublons sur chaque fiche. ":"")+
     (confirmed?confirmed+" synchronisation(s) confirmée(s) par le client.":"Réception sur le NAS non confirmée.")}),
   ...moved.map(d=>button("Emplacement à vérifier · #"+d.id,()=>onOpen(d.id),"path"+d.id)),
   ...pending.map(d=>button("Copie signalée par l’index partagé · #"+d.id,()=>onOpen(d.id),"peer"+d.id)),
   o.jsxs("div",{className:"dp-buttons",children:[
    button("Vérifier la connexion",refresh,"refresh"),
    o.jsx("button",{type:"button",className:"pilot-secondary",disabled:busy||!!status?.archive?.running||!status?.remote?.configured,onClick:rescan,
      children:busy||status?.archive?.running?"Vérification…":"Relancer le contrôle de l’archive"}),
    stamp&&!error&&o.jsx("small",{role:"status",children:"Dernier contrôle à "+stamp})
   ]})
  ]})
 ]});
}
