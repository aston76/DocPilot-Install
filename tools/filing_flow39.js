// This store follows existing requests. It never writes or submits an invoice.
const dpFilingFlow = (() => {
  const listeners = new Set();
  let snapshot = null, sequence = 0;
  function publish(value) {
    snapshot = value && Object.freeze(value);
    for (const listener of listeners) listener(snapshot);
  }
  const restore = () => { if (snapshot) publish({...snapshot,minimized:false}); };
  const minimize = () => { if (snapshot) publish({...snapshot,minimized:true}); };
  function close() {
    if (snapshot?.state === "running") return minimize();
    publish(null);
  }
  function act() {
    if (!snapshot || snapshot.state === "running" || !snapshot.action) return;
    const action = snapshot.action;
    close();
    action();
  }
  function begin(doc, actions={}, path=doc.proposed_path||"") {
    // A minimized operation remains in flight. A second click cannot repeat its write.
    if(snapshot?.state==="running"){restore();return null;}
    const run=++sequence;
    const title = d => d.final_filename || d.proposed_filename || d.original_filename;
    publish({id:doc.id || 0, name:title(doc)||"Document", path, step:0, state:"running",
      minimized:false, reason:"", actionLabel:"", action:null});
    const active = () => run===sequence && snapshot?.state==="running";
    function at(step, document, destination) {
      if(!active())return;
      publish({...snapshot, step, id:document?.id || snapshot.id,
        name:document && title(document) || snapshot.name,
        path:destination ?? snapshot.path});
    }
    function stop(step,reason,label,callback,state="blocked") {
      if(!active())return;
      publish({...snapshot,step,state,reason,action:callback||null,actionLabel:callback?label:""});
    }
    function duplicate(d) {
      const original=dpOriginal(d);
      if (original && actions.open) return stop(3,"Ce document a déjà été importé.","Ouvrir l’original",()=>actions.open(original));
      stop(3,"Il existe déjà une copie de ce document.","Vérifier la copie",actions.inspect);
    }
    function check(d) {
      if (archiveDuplicateConfirmed(d)) { duplicate(d); return false; }
      if (filingArchiveCheckPending(d)) {
        const raw=filingArchiveCheckMessage(d);
        const [message]=filingAdvice(raw);
        stop(3, /copie possible|contrôle des doublons/i.test(raw) ? "Une copie possible reste à vérifier." : message,
          actions.check?"Vérifier à nouveau":"Ouvrir la fiche",actions.check||actions.inspect);
        return false;
      }
      return true;
    }
    function fail(error) {
      if(!active())return;
      const code=error?.detail?.code, raw=String(error?.detail?.message||error?.message||error||"");
      if (code==="archive_duplicate"||/doublon|copie identique/i.test(raw)) {
        if (code==="archive_verification_incomplete" || /vérification|à reprendre|pas pu/i.test(raw))
          return stop(3,"Le contrôle des doublons est incomplet.",actions.check?"Vérifier à nouveau":"Vérifier la fiche",actions.check||actions.inspect);
        return stop(3,"Un doublon a été détecté.","Vérifier la copie",actions.inspect);
      }
      if (code==="file_exists" || /nom existe déjà|nom est déjà utilisé/i.test(raw))
        return stop(4,"Ce nom est déjà utilisé.","Choisir un autre nom",actions.filename||actions.inspect);
      // Once a request has been submitted, losing its response is not proof of failure.
      if(snapshot.step===4 && (!error?.status || error.status>=500 || /délai|connexion interrompue/i.test(raw)))
        return stop(4,"Le classement n’est pas confirmé. Vérifiez le document avant de réessayer.","Vérifier le résultat",actions.result||actions.inspect);
      if (code==="archive_verification_incomplete" || /copie possible|index partagé|archive.*incompl/i.test(raw))
        return stop(3,"Une copie possible reste à vérifier.",actions.check?"Vérifier à nouveau":"Ouvrir la fiche",actions.check||actions.inspect);
      if (/^Un brouillon|fiche a changé|informations|proposition a changé/i.test(raw))
        return stop(1,"La fiche doit être vérifiée avant le classement.","Ouvrir la fiche",actions.inspect);
      const [message, kind]=filingAdvice(raw);
      if(kind==="folder" || /dossier|chemin|destination/i.test(raw))
        return stop(2,"Le dossier de classement est à vérifier.",actions.folder?"Choisir le dossier":"Ouvrir la fiche",actions.folder||actions.inspect);
      if (kind==="check") return stop(2,message,actions.check?"Vérifier à nouveau":"Ouvrir la fiche",actions.check||actions.inspect);
      stop(snapshot.step,"Cette étape n’a pas abouti. Vérifiez la fiche.","Ouvrir la fiche",actions.inspect);
    }
    function finish(result) {
      if(!active())return;
      if(!result || (snapshot.id && result.id!==snapshot.id)) {
        fail(Error("Résultat inconnu"));
        return;
      }
      if(result.status==="DUPLICATE")return duplicate(result);
      if(result.status==="ERROR" || result.status==="REJECTED"){
        fail({message:result.error_message,status:422});
        return;
      }
      at(4,result,result.final_path || result.proposed_path || snapshot.path);
      if(result.dry_run && ["FILED","STORED","VALIDATED","SIMULATED"].includes(result.status))
        return stop(4,"Simulation terminée. Aucun fichier n’a été classé.","",null,"simulation");
      if(filingSucceeded(result) && result.final_path)
        return stop(4,"Le fichier a été classé et vérifié.","",null,"done");
      stop(4,"Le classement n’est pas encore confirmé.","Vérifier le résultat",actions.result||actions.inspect);
    }
    function preview(d,open) {
      if (!active()) return;
      at(0,d,d.proposed_path||"");
      actions.open=open;
      actions.inspect=()=>open(d.id);
      if(d.status==="DUPLICATE")return duplicate(d);
      if(["FILED","STORED","VALIDATED","SIMULATED"].includes(d.status))return finish(d);
      if (d.status!=="TO_VALIDATE") {
        if(d.status==="ERROR")return stop(0,"DocPilot n’a pas pu lire ce document.","Ouvrir la fiche",actions.inspect);
        return stop(0,"L’analyse du document continue.","Suivre le document",actions.inspect,"review");
      }
      if (archiveDuplicateConfirmed(d)) return duplicate(d);
      const kind=archiveDocumentInfo(d).document_type||"invoice";
      const need=!d.legal_entity_id?"le fournisseur":!d.creditor_id?"la société":
        !archiveMonetary(kind)?null:!d.invoice_date?"la date de la facture":d.amount_minor==null?"le montant":!d.currency?"la devise":null;
      if(need)return stop(1,"Il manque "+need+".","Compléter la fiche",actions.inspect);
      if(!d.proposed_path || !d.proposed_filename)return stop(2,"La destination reste à confirmer.","Choisir le dossier",actions.inspect);
      if(!check(d))return;
      stop(4,"Vérifiez la proposition avant de classer.","Vérifier la fiche",actions.inspect,"review");
    }
    return {at,stop,fail,finish,check,preview,duplicate};
  }
  return {get:()=>snapshot,subscribe(fn){listeners.add(fn);fn(snapshot);return ()=>listeners.delete(fn);},
    minimize,restore,close,act,begin};
})();
