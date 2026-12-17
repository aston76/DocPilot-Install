 const simplePlace=dpPlace48(filingVisiblePath);
 const fieldActions48={
   supplier:"Modifier le fournisseur",company:"Modifier le destinataire",number:"Modifier le numéro",
   date:"Modifier la date",amount:"Modifier le montant",currency:"Modifier la devise",
   kind:"Modifier le type",folder:"Modifier le dossier",filename:"Renommer"
 };
 const latestProblem48=simpleReady&&dpProblem48(Il||(!fieldReview48&&filingDraft===persistedDraft?l.error_message:""));
 function guide48(){
   const issue=(text,field,...buttons)=>({text,field,buttons});
   const action=(label,perform,local=false)=>o.jsx("button",{type:"button","data-dp-filing-view":local?"true":undefined,className:"pilot-secondary",disabled:simpleBusy,onClick:perform,children:label},label);
   const change=(field,label=fieldActions48[field])=>action(label,()=>focusDetail(field),true);
   const retry=()=>action("Réessayer",recheckFilingArchive);
   if(outgoing48)return issue(foundReview48.message+" Gardez le PDF en marquant la fiche comme traitée.","",
     o.jsx(TreatedButton,{doc:l,disabled:simpleBusy,back:t},"treated"));
   if(draft&&!resumed)return issue("Un brouillon existe. Reprenez-le ou effacez-le pour continuer.");
   if(!remoteState||remoteState.interrupted||!remoteState.configured){
     const text=!remoteState?"Vérification de la connexion au dossier…":
       remoteState.interrupted?"Synology Drive est hors connexion. Reconnectez-le, puis réessayez.":
       "Dossier de travail introuvable. Vérifiez le stockage dans les réglages.";
     return issue(text,"",retry());
   }
   if(filingArchiveCheckPending(l)){
     const blocked=dpProblem48(filingArchiveCheckMessage(l));
     return issue(blocked?.[1]==="check"?blocked[0]:"La recherche de doublons reste à terminer. Réessayez avant de classer.","",retry());
   }
   if(typeChange48)return issue("Appliquez le nouveau type avant de vérifier les informations.");
   if(latestProblem48&&latestProblem48[1]!=="retry"){
     const [message,field]=latestProblem48;
     if(field==="check")return issue(message,"",retry());
     if(field==="folder")return issue(message,field,change(field),change("supplier"));
     return issue(message,field,change(field));
   }
   const current={amount:c,currency:_,number:j,supplier:h,company:p};
   const initial={amount:ga(l.amount_minor),currency:l.currency||"",number:l.invoice_number||"",
     supplier:String(l.legal_entity_id||""),company:String(l.creditor_id||"")};
   const field=foundReview48.field;
   const suggestion=dpSuggestion48(l,foundReview48,current[field]||"");
   const useValue=()=>action("Utiliser "+suggestion,()=>{
     setFieldApproval48("");Mt(null);
     ({amount:m,currency:P,number:S})[field](suggestion);
     window.requestAnimationFrame(()=>focusDetail(field));
   },true);
   const missing=infoMissing40||(!fieldUsable48&&field==="number"?"number":null);
   if(missing){
     const [reason,label]={
       supplier:["Le fournisseur manque. Choisissez l’émetteur du document.","Choisir le fournisseur"],
       company:["La société qui reçoit le document manque.","Choisir le destinataire"],
       date:["La date de la facture manque.","Saisir la date"],
       amount:invalidAmount48?["Saisissez un montant avec deux décimales au maximum, par exemple 1’161.00.","Corriger le montant"]:["Le montant à payer manque.","Saisir le montant"],
       currency:["La devise du total à payer manque.","Choisir la devise"],
       number:["Le numéro de facture manque. Vérifiez le PDF.","Saisir le numéro"]
     }[missing];
     return issue(reason,missing,change(missing,label),suggestion&&field===missing&&useValue());
   }
   if(selectionError48){
     const target=selectionError48.includes("fournisseur")?"supplier":"company";
     return issue(selectionError48,target,change(target));
   }
   if(correctable48&&!identityChanged48)
     return issue("Même fournisseur, même destinataire et même numéro. Vérifiez la facture pour éviter une seconde copie.","number",
       change("number"),change("supplier"));
   if(fieldReview48&&!approved48){
     const edited=current[field]!==initial[field];
     const message=latestProblem48?.[0]||(edited?"Comparez "+foundReview48.label+" au PDF avant de confirmer.":foundReview48.message);
     return issue(message,field,suggestion?useValue():fieldActions48[field]&&change(field),
       foundReview48.ticket?action("J’ai vérifié "+foundReview48.label,()=>{Mt(null);setFieldApproval48(fieldKey48)},true):
         action("Réanalyser",analyze40));
   }
   if(review40&&!confirmed40)return issue(review40,"kind",change("kind"),
     action("Confirmer « "+simpleTitle+" »",()=>setTypeApproval40(approvalKey40(Ak)),true));
   if(name40.error)return issue(name40.error,"filename",action("Renommer",rename40));
   if(correctable48)return issue("Enregistrez les corrections pour vérifier le doublon.");
   if(filingBlockers.length)return issue(filingBlockers[0]);
   return null;
 }
 const guidance48=simpleReady?guide48():null;
 const simpleIssue=guidance48?.text;
 const activeField48=simpleBusy?"":guidance48?.field;
 const marker48=field=>activeField48===field?{"aria-invalid":"true","aria-describedby":"filing-detail-blockers"}:{};
