async function dpOlRequest(data){
 const res=await fetch("/api/v1/outlook/sources",{method:"POST",cache:"no-store",
    headers:{"Content-Type":"application/json","X-DocPilot-Outlook":"picker"},body:JSON.stringify(data)});
 const json=await res.json();
 if(!res.ok)throw Object.assign(new Error(typeof json.detail==="string"?json.detail:"Vérifiez les réglages Outlook."),{code:res.status});
 return json;
}
function dpOlChanged(){window.dispatchEvent(new Event("dp-outlook-change"))}
function DpOutlookHome({docs,onOpen}){
 const [s,set]=N.useState(null),[busy,wait]=N.useState(false),[error,warn]=N.useState("");
 N.useEffect(()=>{
   let seq=0;
   async function check(){
     const id=++seq;
     try{const r=await dpOlRequest({action:"schedule"});if(seq===id)set(r)}
     catch{if(seq===id)set({offline:true})}
   }
   check();
   const timer=setInterval(check,15000);
   window.addEventListener("dp-outlook-change",check);
   return ()=>{seq++;clearInterval(timer);window.removeEventListener("dp-outlook-change",check)};
 },[]);
 const show=t=>dpOutlookPicker(docs,onOpen,t);
 const active=s?.enabled&&s.ready, offline=s?.offline||s&&!s.ready;
 async function toggle(){
   if(!s||busy)return;
   warn("");
   if(s.offline){dpOlChanged();return}
   if(!s.folders&&!s.enabled){show("folders");return}
   const enabled=!s.enabled;
   if(enabled&&!confirm("Activer le scan Outlook dans "+s.folders+" dossier(s) à "+s.plan.times.join(", ")+" ?\n"+s.plan.days.map(n=>["","Lun","Mar","Mer","Jeu","Ven","Sam","Dim"][n]).join(" · ")+"\n\nSeuls les nouveaux mails à partir de maintenant seront vérifiés. Les PDF pourront être analysés par l’IA connectée et classés sur le NAS selon vos réglages. Les mails resteront intacts."))return;
   wait(true);
   try{set(await dpOlRequest({action:"setSchedule",version:s.version,enabled,plan:s.plan,confirm:enabled}))}
   catch(e){warn(e.code?e.message:"Changement non confirmé. Vérifiez l’état avant de réessayer.")}
   finally{wait(false);dpOlChanged()}
 }
 const text=!s?"Vérification…":offline?"Indisponible":active?"Activé":"Désactivé";
 const note=error||(offline?"Relancez DocPilot et vérifiez le journal.":!s?"":s.warning?"Dernière relève incomplète. Consultez le journal.":s.running?"Relève en cours…":active?"Prochaine relève le "+s.next:!s.folders?"Sélectionnez un dossier pour commencer.":s.plan.times.join("   ·   "));
 return o.jsxs("div",{id:"dp-ol-home",children:[
  o.jsx("i",{className:active?"ol-on":s?"ol-off":"","aria-hidden":true}),
  o.jsxs("div",{"aria-live":"polite",children:[o.jsx("strong",{children:"Scan Outlook · "+text}),o.jsx("small",{className:error||s?.warning?"ol-warn":"",children:note})]}),
  o.jsx("button",{onClick:()=>show("history"),children:"Journal"}),
  o.jsx("button",{onClick:()=>show("schedule"),children:"Horaires"}),
  o.jsx("button",{className:"ol-main",disabled:busy||!s||(!s.ready&&!s.enabled&&!s.offline),onClick:toggle,children:busy?"En cours…":s?.offline?"Réessayer":s?.enabled?"Désactiver":s&&!s.folders?"Choisir un dossier":"Activer"})
 ]});
}
function dpOutlookPlanning({dialog,$,el,request,docs,onOutlookDoc,dirty,locked,reload,loaded,lock}){
 const timing=$('[data-pane=schedule]'),log=$('[data-pane=history]');
 const days=["Lun","Mar","Mer","Jeu","Ven","Sam","Dim"];
 const presets={3:["08:00","12:00","16:00"],4:["08:00","11:00","14:00","17:00"]};
 let current,changed=false,refresh=false,seq=0,tab="",events=[],more=false,errors=false;
 function notice(t,bad=false){const p=$("[data-feedback]");p.textContent=t;p.className=bad?"ol-error":""}
 function plan(){
   return {days:[...timing.querySelectorAll("[data-day][aria-pressed=true]")].map(b=>Number(b.dataset.day)),
     times:[...timing.querySelectorAll("input")].map(n=>n.value).sort()};
 }
 function slots(times){
   const area=$(".ol-times");area.replaceChildren();
   times.forEach((v,i)=>{
     const box=el("div"),input=el("input"),remove=el("button","","×");
     input.type="time";input.value=v;input.setAttribute("aria-label","Relève "+(i+1));
     input.oninput=()=>{changed=true;notice("")};
     remove.disabled=times.length<=1;
     remove.setAttribute("aria-label","Retirer la relève "+(i+1));
     remove.onclick=()=>{changed=true;slots([...area.querySelectorAll("input")].filter(n=>n!==input).map(n=>n.value))};
     box.append(input,remove);area.append(box);
   });
   $("[data-add]").disabled=times.length>=12;
 }
 function render(s){
   current=s;changed=false;
   timing.innerHTML=`<div class="ol-form">
    <strong>Jours de relève</strong><div class="ol-days"></div>
    <strong>Heures de passage</strong>
    <div class="ol-presets"><button data-preset="3">3 fois par jour</button><button data-preset="4">4 fois par jour</button></div>
    <div class="ol-times"></div><button class="ol-text" data-add>+ Ajouter une heure</button>
    <p>Heure de ce PC. Laissez DocPilot et Outlook classique ouverts. Si vous manquez un passage, les nouveaux mails seront repris au prochain horaire prévu.</p>
    <p data-feedback role="status"></p></div>
    <footer><div><strong></strong><small></small></div><button data-plan>Enregistrer</button></footer>`;
   timing.querySelector("footer strong").textContent=s.enabled?"Scan activé":"Scan désactivé";
   timing.querySelector("footer small").textContent=s.enabled?"Prochaine relève le "+s.next:"Activation depuis l’accueil";
   days.forEach((v,i)=>{
     const b=el("button","",v);b.dataset.day=i+1;b.setAttribute("aria-pressed",s.plan.days.includes(i+1));
     b.onclick=()=>{changed=true;b.setAttribute("aria-pressed",b.getAttribute("aria-pressed")!=="true");notice("")};
     $(".ol-days").append(b);
   });
   slots(s.plan.times);
   for(const b of timing.querySelectorAll("[data-preset]"))b.onclick=()=>{changed=true;slots(presets[b.dataset.preset]);notice("")};
   $("[data-add]").onclick=()=>{changed=true;slots([...plan().times,""]);$(".ol-times div:last-child input").focus()};
   $("[data-plan]").onclick=async()=>{
     const p=plan();
     if(!p.days.length)return notice("Choisissez au moins un jour.",true);
     if(p.times.some(v=>!v))return notice("Complétez ou retirez l’heure vide.",true);
     if(new Set(p.times).size!==p.times.length)return notice("Deux passages ont la même heure. Modifiez ou retirez l’un des deux.",true);
     lock(true);timing.inert=true;
     try{
       const r=await request({action:"setSchedule",version:current.version,plan:p,enabled:current.enabled,confirm:false});
       refresh=true;render(r);notice("Horaires enregistrés. "+(r.enabled?"Le scan reste activé.":"Le scan reste désactivé."));dpOlChanged();
     }catch(e){notice(e.code?e.message:"Horaires non confirmés. Rouvrez cet onglet pour vérifier.",true)}
     finally{lock(false);timing.inert=false}
   };
 }
 function journal(){
   log.innerHTML=`<div class="ol-tools"><button data-problems>Problèmes</button><button data-again>Actualiser</button></div><div class="ol-log"></div>`;
   const filter=$("[data-problems]"),list=$(".ol-log");
   filter.setAttribute("aria-pressed",errors);
   filter.onclick=()=>{errors=!errors;journal()};
   $("[data-again]").onclick=()=>history(0);
   function item(title,detail,bad,doc,at){
     if(errors&&!bad)return;
     const row=el("div",bad?"ol-issue":"");
     if(at)row.append(el("small","",new Date(at).toLocaleString("fr-CH")));
     row.append(el("strong","",title));
     if(detail)row.append(el("p","",detail));
     if(doc){
       const b=el("button","ol-text","Ouvrir le document");
       b.onclick=()=>{dialog.close();onOutlookDoc(doc.id)};
       row.append(b);
     }
     list.append(row);
   }
   const hints={number:"Vérifiez le numéro sur la facture.",supplier:"Sélectionnez le fournisseur qui a émis la facture.",company:"Confirmez la société destinataire.",date:"Vérifiez la date de facture.",amount:"Confirmez le total à payer.",currency:"Choisissez la devise du total.",type:"Vérifiez le type de document.",folder:"Vérifiez le dossier proposé.",duplicate:"Doublon possible. Comparez avec l’original avant de classer.",outgoing:"Facture de vente. Ne la classez pas dans les achats.",check:"Ouvrez le PDF et relancez l’analyse si nécessaire."};
   const live=docs.filter(d=>dpAttention(d,docs));
   if(live.length){
     list.append(el("b","","À vérifier maintenant · Tous les documents"));
     for(const d of live){
       const review=dpReview48(d);
       const reason=d.status==="ERROR"?"Échec du traitement. Vérifiez que le PDF s’ouvre puis relancez l’analyse.":d.status==="DUPLICATE"?hints.duplicate:review.message||(!d.legal_entity_id?hints.supplier:!d.creditor_id?hints.company:!d.amount_minor?hints.amount:!d.invoice_date?hints.date:!d.invoice_number?hints.number:"Confirmez les informations avant de classer.");
       item(d.original_filename||d.creditor_name||"Document n° "+d.id,reason,true,d);
     }
   }
   list.append(el("b","","Historique Outlook"));
   let shown=0;
   for(const {at,kind,info:a} of events){
     const labels={historyTest:"Test des anciens mails · "+a.count+" PDF examinés · "+a.known+" dans l’index · aucun classement",start:"Relève lancée",finish:"Relève terminée",folder:"Lecture du dossier n° "+a.folder,selection:"Dossiers enregistrés · "+a.count,changeRequested:"Modification demandée",schedule:"Scan "+(a.enabled?"activé":"désactivé")+" · "+(a.plan?.days||[]).map(n=>days[n-1]).join(", ")+" · "+a.plan?.times.join(", "),summary:"PDF importés · "+a.count+"  /  Déjà connus · "+a.known+"  /  Incidents · "+a.failed,known:"Déjà dans l’archive · Copie ignorée",received:"PDF détecté",file:["FILED","STORED"].includes(a.status)?"Facture classée":a.status==="DUPLICATE"?"Doublon détecté":"PDF importé",failed:"Relève incomplète",invalid:"PDF illisible",large:"PDF trop volumineux",pending:"Import précédent à vérifier",readError:"Lecture du PDF impossible",uploadError:"Import non confirmé",outlookClosed:"Outlook inaccessible",unavailable:"Outlook ne répond pas",folderError:"Dossier n° "+a.folder+" non traité",stopped:"Relève interrompue",clockError:"Planification indisponible"};
     const tips={invalid:"Demandez une copie PDF valide.",large:"Demandez un PDF de 25 Mo maximum.",readError:"Vérifiez que la pièce jointe s’ouvre dans Outlook.",uploadError:"Vérifiez sa présence dans DocPilot avant de l’importer manuellement.",pending:"Vérifiez si le PDF est déjà dans DocPilot. Importez-le manuellement uniquement s’il manque.",outlookClosed:"Ouvrez Outlook classique avant le prochain passage.",unavailable:"Vérifiez les fenêtres ouvertes dans Outlook puis actualisez.",folderError:"Vérifiez la sélection dans Dossiers et les incidents de ce passage.",clockError:"Vérifiez vos horaires et relancez DocPilot.",failed:"Consultez les incidents de cette relève ci-dessous.",stopped:"Vérifiez l’heure et les réglages du scan."};
     const detail=tips[kind]||(a.issues||[]).map(k=>hints[k]).filter(Boolean).join(" ");
     const bad=!!detail||!!a.failed;
     if(!errors||bad)shown++;
     item((labels[kind]||"Relève Outlook")+(a.file?" · "+a.file:""),detail,bad,a.doc&&docs.find(d=>d.id===a.doc),at);
   }
   if(!shown)list.append(el("p","",errors?"Aucun incident dans les événements affichés.":"Aucune relève enregistrée."));
   if(more){const b=el("button","","Voir les événements précédents");b.onclick=()=>history(events.at(-1).id);list.append(b)}
 }
 async function history(before){
   const id=++seq,top=before?$(".ol-log").scrollTop:0;
   try{
     const r=await request({action:"history",before});
     if(seq!==id)return;
     events=before?[...events,...r.events]:r.events;more=r.more;journal();$(".ol-log").scrollTop=top;
   }catch{if(seq===id)log.textContent="Journal inaccessible. Rouvrez cet onglet pour réessayer."}
 }
 async function go(name){
   if(locked()||tab===name)return;
   if(name==="schedule"&&dirty()){alert("Enregistrez ou annulez votre choix de dossiers avant de régler les horaires.");return}
   if(changed&&!confirm("Quitter sans enregistrer ces horaires ?"))return;
   changed=false;tab=name;
   const id=++seq;
   for(const b of dialog.querySelectorAll("[data-tab]"))b.setAttribute("aria-pressed",b.dataset.tab===name);
   for(const p of dialog.querySelectorAll("[data-pane]"))p.hidden=p.dataset.pane!==name;
   $("header p").textContent={folders:"Ouvrez une boîte et cochez les dossiers où arrivent vos factures.",schedule:"Choisissez les jours et les heures du scan automatique.",history:"Consultez les factures à vérifier et le détail des passages."}[name];
   if(name==="folders"){if(!loaded()||refresh)reload();refresh=false;return}
   if(name==="history"){log.textContent="Chargement du journal…";return history(0)}
   timing.textContent="Chargement des horaires…";
   try{const r=await request({action:"schedule"});if(seq===id)render(r)}
   catch{if(seq===id)timing.textContent="Horaires indisponibles. Rouvrez cet onglet pour réessayer."}
 }
 for(const b of dialog.querySelectorAll("[data-tab]"))b.onclick=()=>go(b.dataset.tab);
 return go;
}
