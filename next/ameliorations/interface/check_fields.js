 const foundReview48=dpReview48(l);
 const review40=foundReview48.field==="kind"?foundReview48.message:"";
 const fieldReview48=!!foundReview48.field&&!review40;
 const approvalKey40=kind=>JSON.stringify([l.id,review40,kind]);
 const confirmed40=!!review40&&typeApproval40===approvalKey40(Ak);
 const fieldKey48=JSON.stringify([l.id,foundReview48.code,foundReview48.ticket,Ak,As,h,L,p,I,w,T,c,j,_]);
 const approved48=!!foundReview48.ticket&&fieldApproval48===fieldKey48;
 const ticket48=approved48?foundReview48.ticket:undefined;
 const outgoing48=foundReview48.field==="outgoing";
 const correctable48=dpSemantic48(l);
 const typeChange48=fieldReview48&&!outgoing48&&!archiveDuplicateConfirmed(l)&&
   (Ak!==archiveDocumentInfo(l).document_type||As!==(archiveDocumentInfo(l).document_subtype||""));
 const invalidAmount48=archiveMonetary(Ak)&&dpAmountIssue48(c);
 async function applyType48(){
   if(!typeChange48||simpleBusy||filingArchiveCheckPending(l)||draft&&!resumed)return;
   qs(true);Mt(null);setTypeApproval40("");setFieldApproval48("");
   try{
     await dpCheck(l);
     await saveArchiveDocumentType(l.id,Ak,As,false);
     const updated=await F.document(l.id);
     if(updated.id!==l.id||archiveDocumentInfo(updated).document_type!==Ak)
       throw Error("Le type a changé. Rouvrez la fiche pour vérifier les informations.");
     i(updated);we(false);me(updated.proposed_path||"");setPreparedDestination(null);n();
   }catch(error){Mt(docPilotContext.message(error,"document",error.message||String(error)))}
   finally{qs(false)}
 }
 const identityChanged48=String(l.legal_entity_id||"")!==h||String(l.creditor_id||"")!==p||
   j.trim()!==(l.invoice_number||"").trim();
 function invalidate48(event){
   setFieldApproval48("");
   if(dpProblem48(Il))Mt(null);
   const field=event.target.dataset?.filingField;
   if(["supplier","company","kind","subtype","year"].includes(field)||
     (field==="date"&&event.target.value.slice(0,4)!==w.slice(0,4))){
     we(false);me("");setPreparedDestination(null);
   }
 }
