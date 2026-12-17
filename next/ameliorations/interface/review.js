// The server issues a short-lived review ticket for a specific document.
// Never include it in a URL, draft, analytics event or type confirmation.
function dpReview48(doc) {
  const confidence=doc?.confidence||{};
  const note=confidence.naming_review||{};
  const text=typeof note.detail==="string"?note.detail.trim():"";
  const fields={
    verify_invoice_number:["number","le numéro de facture"],
    verify_amount:["amount","le montant"],
    verify_currency:["currency","la devise"],
    verify_supplier:["supplier","le fournisseur"],
    verify_recipient:["company","le destinataire"]
  };
  const code=note.method;
  if(code==="outgoing_invoice"||/^Vente\b/i.test(confidence.invoice_roles?.detail||""))
    return {code:"outgoing_invoice",field:"outgoing",message:"Facture émise par votre société. Classement en achats bloqué."};
  if(Object.hasOwn(fields,code)){
    const [field,label]=fields[code];
    const raw=confidence.manual_review?.detail;
    const ticket=typeof raw==="string"&&/^[a-f0-9]{48}$/.test(raw)?raw:"";
    return {field,label,ticket,code,message:text||"Vérifiez "+label+" sur le document."};
  }
  // Older servers returned a message only. A field discrepancy must not
  // be turned into a type approval by an older client.
  if(text&&code!=="verify_document_type"&&/numéro.{0,24}facture|montant|devise|fournisseur|destinataire/i.test(text)&&!/\btype\b/i.test(text))
    return {field:"unknown",message:text};
  if(text||code==="verify_document_type")
    return {field:"kind",message:text||"Vérifiez le type du document."};
  return {field:"",message:""};
}

function dpReviewPut48(values,ticket){
  const options=bt(values,"PUT");
  if(typeof ticket==="string"&&/^[a-f0-9]{48}$/.test(ticket))options.headers["X-DocPilot-Review"]=ticket;
  return options;
}

function dpVerifyCurrent48(before,after){
  const a=dpReview48(before),b=dpReview48(after);
  if(a.ticket&&a.ticket!==b.ticket&&dpSnapshot(before)===dpSnapshot(after))
    throw Object.assign(Error("La vérification a expiré."),{status:409});
  if(a.field!==b.field||a.message!==b.message||a.ticket!==b.ticket)
    throw Error("Le contrôle a changé. Rouvrez la fiche pour vérifier les informations.");
}

function dpAmountIssue48(value){
  const input=value.trim().replaceAll("’","'").replace(/[\u202f\xa0]/g," ");
  if(!input)return false;
  return !/^[+-]?(?:[0-9]+|[0-9]{1,3}(?:[' ][0-9]{3})+)(?:[.,][0-9]{1,2})?$/.test(input)||
    input.split(/[,.]/,1)[0].replace(/^[+-]/,"").replace(/[' ]/g,"").replace(/^0+/,"").length>15;
}

function dpSuggestion48(doc,review,current){
  const hint=doc?.confidence?.review_suggestion;
  if(!hint||hint.method!==review.code||typeof hint.detail!=="string")return "";
  const value=hint.detail.trim();
  if(!value||value.length>48||/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/.test(value))return "";
  if(review.code==="verify_amount"){
    if(!/^[+-]?[0-9]{1,15}(?:[.][0-9]{1,2})?$/.test(value))return "";
    const normalized=s=>s.replace(/[ ’'\u202f\xa0]/g,"").replace(",",".").replace(/\.00$/,"").replace(/(\.\d)0$/,"$1");
    return normalized(value)===normalized(current)?"":value;
  }
  if(review.code==="verify_currency"&&!/^[A-Z]{3}$/.test(value))return "";
  return ["verify_currency","verify_invoice_number"].includes(review.code)&&value!==current.trim()?value:"";
}

// Known, actionable server responses. Unknown errors retain the original
// support reference and details, and uncertain writes retain result checking.
function dpProblem48(raw){
  const text=String(raw||"");
  if(/vérification expirée/i.test(text))return ["Vérification expirée. Vérifiez à nouveau la valeur affichée.","retry"];
  if(/synology|hors connexion|réseau|connexion au dossier|synchronisation/i.test(text))
    return ["Le dossier partagé ne répond pas. Vérifiez Synology Drive, puis réessayez.","check"];
  if(/contrôle des doublons|vérification des doublons|comparaison.*incompl/i.test(text))
    return ["La recherche de doublons reste à terminer. Réessayez avant de classer.","check"];
  if(/doublon|copie identique|existe déjà|expiré|a changé|rouvrez|réessayer|délai/i.test(text))return null;
  if(/dossier du fournisseur|sous-dossier|dossier proposé|destination|chemin de classement/i.test(text))
    return ["Le dossier ne correspond pas au document. Vérifiez le fournisseur et l’année.","folder"];
  if(/société ne correspond|archive non configurée|société destinataire/i.test(text))
    return ["La société choisie ne correspond pas à l’archive. Vérifiez le destinataire.","company"];
  if(/type (du|de) document/i.test(text))return ["Le type du document est à vérifier.","kind"];
  if(/numéro de facture/i.test(text))return ["Vérifiez le numéro de facture indiqué sur le PDF.","number"];
  if(/montant|décimales?/i.test(text))return ["Vérifiez le montant à payer et la devise sur le PDF.","amount"];
  if(/devise/i.test(text))return ["Vérifiez la devise du total à payer.","currency"];
  if(/date de facture/i.test(text))return ["Vérifiez la date inscrite sur la facture.","date"];
  if(/fournisseur|émetteur/i.test(text))return ["Vérifiez le nom de l’émetteur sur le document.","supplier"];
  return null;
}

// The values in a suspected duplicate may be incorrect. A metadata edit
// can never authorize a second write of the file.
function dpSemantic48(doc){
  const archive=archiveDuplicateInfo(doc);
  return ["TO_VALIDATE","ERROR","VALIDATED"].includes(doc.status)&&!doc.final_path&&
    !!archiveSemanticDuplicateReason(doc)&&!filingArchiveCheckPending(doc)&&
    !archive.matches.length&&!archive.peer_pending?.length;
}

async function dpEditCheck48(doc){
  const [remote,current]=await Promise.all([dpConnection(doc.id),F.document(doc.id)]);
  if(!remote.configured||remote.interrupted)throw Error("Dossier de travail indisponible.");
  if(!dpSemantic48(current)||dpSnapshot(doc)!==dpSnapshot(current))
    throw Error("La fiche a changé. Rouvrez-la avant de corriger les informations.");
  dpVerifyCurrent48(doc,current);
}

function dpRouteChanged48(doc,supplier,company,kind,subtype,date,year) {
  const archive=archiveDocumentInfo(doc);
  return String(doc.legal_entity_id||"")!==supplier||String(doc.creditor_id||"")!==company||
    (archive.document_type||"invoice")!==kind||(archive.document_subtype||"")!==subtype||
    String(doc.year||"")!==year||(doc.invoice_date||"").slice(0,4)!==date.slice(0,4);
}

function dpPlace48(path){
  const parts=path.split(/[\\/]/).filter(Boolean);
  if(parts.length<=3)return parts.join(" · ");
  return [parts[0],"…",...parts.slice(-2)].join(" · ");
}

function DpQuickFolder48({doc,onChanged,simulation,onOpen}){
  const [visited,setVisited]=N.useState(false);
  // Do not discard the draft path when the disclosure is closed.
  return o.jsxs("details",{
    onToggle:event=>{if(event.target===event.currentTarget&&event.currentTarget.open)setVisited(true)},
    children:[o.jsx("summary",{children:doc.proposed_path?"Modifier le dossier":"Choisir le dossier"}),
      visited&&o.jsx(InlineDestination,{doc,onChanged,simulation,onOpen})]
  });
}

// No overlapping requests. A foregrounded tab catches up immediately.
// Work functions own error display and handle their own failures.
function dpPoll48(work,delay,background=()=>false){
  let stopped=false,running=false,timer;
  async function run(){
    if(stopped||running)return;
    clearTimeout(timer);
    if(document.hidden&&!background())return;
    running=true;
    try{await work()}finally{
      running=false;
      if(!stopped)timer=setTimeout(run,delay());
    }
  }
  document.addEventListener("visibilitychange",run);
  run();
  return ()=>{stopped=true;clearTimeout(timer);document.removeEventListener("visibilitychange",run)};
}
