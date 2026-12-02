"""Guard deliberate Windows UI actions and restore the local editing screen after updating."""


ACTION_CHECK = r"""
const docPilotActionGate = (() => {
  const key = "docpilot.action-update.draft.v1";
  const screenNames = ["home","documents","import","scanner","pc","settings","history"];
  const defaults = {page:"home", section:"storage", filter:"all", id:null};
  const inputTypes = ["text","search","number","date","email","tel","url","time","month","week"];
  const bypass = "#docpilot-support-dialog,#docpilot-support-button,[data-docpilot-support],#docpilot-action-notice,.pilot-update,.pilot-update-modal,[aria-labelledby=update-title],.pilot-quit,[data-docpilot-quit]";
  const moduleSrc = [...document.scripts].find(script=>script.type==="module" && script.src)?.src;
  const moduleId = moduleSrc ? new URL(moduleSrc,location.href).pathname.split("/").at(-1) : null;
  let route = {...defaults};
  let pending = false, replaying = false, mandatory = null, poll = null, notice = null;
  let restartSeen = false, oldVersion = null, newVersion = null, reloadRequested = false, intervalBusy = false;
  let continuation = null;
  let saved, restoreUntil = 0;
  const dirty = new Set();
  const approvedPickers = new WeakMap();
  const watched = new WeakSet();
  const safeVersion = value => typeof value === "string" && /^v?\d+\.\d+\.\d+(?:-beta\.\d+)?$/.test(value);
  const visible = (node, yes) => { node.hidden = !yes; node.style.display = yes ? "" : "none"; };

  function readDraft() {
    try {
      const value = JSON.parse(localStorage.getItem(key) || "null");
      if (value?.when > Date.now()-86400000 && value.when < Date.now()+60000 && screenNames.includes(value.route?.page) &&
          (value.required || (moduleId && value.moduleId && moduleId !== value.moduleId))) return value;
    } catch {}
    return null;
  }
  saved = readDraft();
  if (saved) {
    route = {...defaults, ...saved.route};
    restoreUntil = Date.now()+30000;
  }
  const resume = {...route};
  function view(page, section, filter, id) {
    if (route.page !== page || route.section !== section || route.id !== id) dirty.clear();
    route = {page, section, filter, id:Number.isSafeInteger(id) && id>0 ? id : null,
      scanId:page==="scanner" ? route.scanId : null, scanDuplicate:page==="scanner" && route.scanDuplicate===true};
  }
  function scanView(id,duplicate) {
    if(route.page!=="scanner")return;
    route.scanId=Number.isSafeInteger(id) && id>0 ? id : null;
    route.scanDuplicate=duplicate===true;
  }
  function formFields(doc) {
    return [...doc.querySelectorAll("input,textarea,select")].filter(field=>
      field.isConnected && !field.closest(bypass) && !["file","hidden","button","submit","checkbox","radio"].includes(field.type)
    );
  }
  function fieldKey(field) {
    return [field.tagName, field.type, field.id, field.name, field.getAttribute("aria-label"), field.placeholder,
            field.labels?.[0]?.textContent?.trim().slice(0,100) || ""].map(v=>v || "").join("|");
  }
  function isSecret(field) {
    const hints = [field.type,field.name,field.id,field.autocomplete,field.placeholder,
      field.getAttribute("aria-label"),field.labels?.[0]?.textContent].join(" ");
    return field.type==="password" || /password|passphrase|mot de passe|secret|token|jeton|api.?key|clé api|one-time-code|cc-number/i.test(hints) ||
      field.ownerDocument !== document;
  }
  function trackInput(event) {
    if (replaying || !event.target?.matches?.("input,textarea,select") || event.target.closest(bypass)) return;
    const field = event.target;
    if (field.type === "password" || inputTypes.includes(field.type) || field.tagName === "TEXTAREA" ||
        (field.tagName === "SELECT" && field.closest(".pilot-detail"))) dirty.add(field);
    if (pending || mandatory) checkpoint(!!mandatory);
  }
  function checkpoint(required) {
    const fields = [];
    let protectedValue = false;
    for (const field of dirty) {
      if (!field.isConnected) continue;
      if (isSecret(field)) { if (field.value) protectedValue = true; continue; }
      const siblings = formFields(field.ownerDocument).filter(item=>fieldKey(item)===fieldKey(field));
      fields.push({key:fieldKey(field), ordinal:siblings.indexOf(field), value:field.value});
    }
    try {
      const state = {route, fields, moduleId, required, when:Date.now()};
      localStorage.setItem(key,JSON.stringify(state));
      return {safe:!protectedValue, privateField:protectedValue};
    } catch { return {safe:fields.length===0 && !protectedValue, privateField:protectedValue}; }
  }
  function clearCheckpoint() { try { localStorage.removeItem(key); } catch {} }
  function restore() {
    if (!saved || !document.querySelector("main") || Date.now()>restoreUntil) return;
    if (saved.route.page!==route.page || saved.route.id!==route.id || saved.route.section!==route.section) return;
    const fields = formFields(document);
    saved.fields = (Array.isArray(saved.fields)?saved.fields:[]).filter(item=>{
      const field=fields.filter(candidate=>fieldKey(candidate)===item.key && !isSecret(candidate))[item.ordinal];
      if (!field || typeof item.value!=="string" || field.disabled) return true;
      if (field.tagName==="SELECT" && ![...field.options].some(option=>option.value===item.value)) return true;
      const setter=Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field),"value")?.set;
      if (!setter) return true;
      replaying=true;
      try {
        setter.call(field,item.value);
        field.dispatchEvent(new Event(field.tagName==="SELECT"?"change":"input",{bubbles:true}));
        dirty.add(field);
      } finally {replaying=false;}
      return false;
    });
    if (!saved.fields.length) {saved=null;clearCheckpoint();}
  }
  if (saved) {
    let restoreTimer;
    const observer=new MutationObserver(()=>{clearTimeout(restoreTimer);restoreTimer=setTimeout(restore,70);});
    observer.observe(document.documentElement,{childList:true,subtree:true});
    window.setTimeout(()=>{observer.disconnect();clearTimeout(restoreTimer);restore();},30000);
  }

  function panel() {
    if (notice) return notice;
    const box=document.createElement("dialog");box.id="docpilot-action-notice";box.className="pilot-modal";
    box.setAttribute("aria-labelledby","docpilot-action-title");
    box.style.cssText="position:fixed;inset:0;margin:auto;max-width:min(31rem,calc(100vw - 2rem));max-height:85vh;overflow:auto";
    box.innerHTML='<h2 id="docpilot-action-title">Mise à jour de DocPilot</h2><p role="status" aria-live="polite"></p><progress max="100"></progress><div class="pilot-modal-actions" style="flex-wrap:wrap"><button type="button" data-continue class="pilot-primary"></button><button type="button" data-support class="pilot-secondary">Assistance</button><button type="button" data-close class="pilot-secondary">Fermer</button></div>';
    document.body.appendChild(box);
    const button=box.querySelector("[data-continue]");
    button.onclick=()=>{const run=continuation;continuation=null;box.close();if(run)run();};
    box.querySelector("[data-support]").onclick=()=>docPilotSupport.open();
    box.querySelector("[data-close]").onclick=()=>box.close();
    notice=box;
    return box;
  }
  function tell(message, label, next, progress, force=true) {
    const box=panel(), status=box.querySelector("[role=status]"), bar=box.querySelector("progress"), button=box.querySelector("[data-continue]");
    if (status.textContent!==message) status.textContent=message;
    visible(bar,progress!==undefined);if(Number.isFinite(progress))bar.value=Math.max(0,Math.min(100,progress));else bar.removeAttribute("value");
    visible(button,!!label);button.textContent=label||"";continuation=next;
    if(force && !box.open)box.showModal();
  }
  async function json(url, options={}) {
    const response=await fetch(url,{cache:"no-store",signal:AbortSignal.timeout(18000),...options});
    let data;
    try {data=await response.json();} catch {throw Error("Réponse indisponible");}
    if(!response.ok && response.status!==423) throw Error("Vérification indisponible");
    if(response.status===423 && !data.required) data={...data,required:true};
    return data;
  }
  function showMandatory(state, opening=true) {
    const tag=safeVersion(state.latest)?state.latest:newVersion;
    if(tag)newVersion=tag;
    const version=tag?" "+tag:"";
    const status = {waiting:"DocPilot attend la fin de l’opération en cours.",retry:"DocPilot prépare une nouvelle tentative.",installing:"Installation en cours.",starting:"Préparation en cours.",downloading:"Téléchargement en cours."}[state.status]||"DocPilot vérifie l’avancement.";
    tell("La mise à jour"+version+" est requise. "+status+" Votre écran sera rouvert après le redémarrage.", null,null,Number.isFinite(state.percent)?state.percent:null,opening);
  }
  function versionChanged(state) {
    return safeVersion(state.current) && ((oldVersion && state.current!==oldVersion) || (newVersion && state.current===newVersion && newVersion!==oldVersion));
  }
  async function progress() {
    if(intervalBusy || reloadRequested) return;
    intervalBusy=true;
    try {
      const state=await json("/api/v1/system/update");
      if(versionChanged(state)) {
        reloadRequested=true;clearInterval(poll);location.reload();return;
      }
      if(state.status==="error" || state.status==="retry" || (restartSeen && state.status==="current")) {
        const next=await json("/api/v1/system/action-update",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});
        if(versionChanged(next)) {reloadRequested=true;clearInterval(poll);location.reload();return;}
        showMandatory({...next,status:next.status || "retry"},false);
      } else showMandatory(state,false);
    } catch {restartSeen=true;if(notice?.open)tell("DocPilot redémarre. Votre écran sera rouvert dès que l’application répond.",null,null,null,false);}
    finally {intervalBusy=false;}
  }
  function blockFor(state) {
    if (!mandatory) {oldVersion=safeVersion(state.current)?state.current:null;checkpoint(true);}
    mandatory=state;showMandatory(state);
    if(!poll)poll=window.setInterval(progress,1500);
  }
  // Catch a release discovered by the local API between the gesture and the write.
  const networkFetch=window.fetch.bind(window);
  window.fetch=async function(input,options) {
    const response=await networkFetch(input,options);
    if(response.status===423) {
      try {
        const url=new URL(typeof input==="string"?input:input.url,location.href);
        if(url.origin===location.origin && url.pathname.startsWith("/api/v1/") &&
           url.pathname!=="/api/v1/system/action-update" && !url.pathname.startsWith("/api/v1/support/")) {
          const state=await response.clone().json();
          if(state.required===true)blockFor(state);
        }
      } catch {}
    }
    return response;
  };
  function mayRun(run, native, target) {
    if(target && !target.isConnected) return;
    const dispatch=()=>{replaying=true;try{run();}finally{replaying=false;}};
    if(native && navigator.userActivation && !navigator.userActivation.isActive) {
      tell("La version a été vérifiée. Utilisez le bouton pour ouvrir le sélecteur de fichiers.", "Choisir un document", dispatch);
    } else dispatch();
  }
  async function check(run, target, native=false, preserveConfirmed=false, passive=false) {
    if(mandatory) {showMandatory(mandatory);return;}
    if(pending) {
      if(pending.passive && !passive) Object.assign(pending,{run,target,native,passive:false});
      return;
    }
    const draft=checkpoint(false);
    if(!draft.safe && !preserveConfirmed) {
      tell(draft.privateField ? "Une saisie confidentielle est en cours. Conservez-la avant de poursuivre la vérification de version." :
        "Votre navigateur ne peut pas conserver la saisie en cours. Copiez-la avant de poursuivre.",
        "J’ai conservé ma saisie",()=>void check(run,target,native,true));
      return;
    }
    const gesture={run,target,native,passive};
    pending=gesture;
    try {
      const state=await json("/api/v1/system/action-update",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});
      if(state.required===true) {
        blockFor(state);
        return;
      }
      if(state.required!==false)throw Error("État de version inconnu");
      if(!saved)clearCheckpoint();
      mayRun(gesture.run,gesture.native,gesture.target);
    } catch {
      tell("DocPilot ne répond pas à la vérification de version. Votre action reste en attente.","Réessayer",()=>void check(gesture.run,gesture.target,gesture.native));
    } finally {pending=false;}
  }
  function stop(event) {event.preventDefault();event.stopImmediatePropagation();}
  function selectors(event) {
    const target=event.target;
    if(replaying || !target?.closest || target.closest(bypass))return null;
    return target;
  }
  function onClick(event) {
    const target=selectors(event);
    if(!target || event.button!==0)return;
    const control=target.closest('button, a[href], [role="button"], .browser-crumbs .crumb, .browser-list li, summary, label.pilot-file-picker,input[type="file"],input[type="checkbox"],input[type="radio"]');
    if(!control || control.disabled || control.closest(bypass))return;
    const picker=control.matches('input[type="file"]')?control:control.querySelector('input[type="file"]');
    stop(event);
    void check(()=>{
      if(picker){approvedPickers.set(picker,true);picker.click();}
      else control.click();
    },control,!!picker);
  }
  function onChange(event) {
    const target=selectors(event);
    if(!target || !target.matches('select,input[type="file"]'))return;
    if(target.type==="file" && approvedPickers.delete(target))return;
    event.stopImmediatePropagation();
    void check(()=>target.dispatchEvent(new Event("change",{bubbles:true})),target);
  }
  function onSubmit(event) {
    const target=selectors(event);
    if(!target || !target.matches("form"))return;
    const submitter=event.submitter;
    stop(event);void check(()=>target.requestSubmit(submitter?.isConnected?submitter:undefined),target);
  }
  function onCommand(event) {
    const target=selectors(event);
    const search=(event.ctrlKey||event.metaKey) && event.key.toLowerCase()==="k";
    const closeMenu=event.key==="Escape" && document.querySelector(".wine-layout.menu-open");
    if(!target || (!search && !closeMenu))return;
    const params={key:event.key,ctrlKey:event.ctrlKey,metaKey:event.metaKey,bubbles:true,cancelable:true};
    stop(event);void check(()=>target.dispatchEvent(new KeyboardEvent("keydown",params)),target);
  }
  function onDrop(event) {
    const target=selectors(event);
    if(!target || !event.dataTransfer)return;
    const input=event.dataTransfer, files=Array.from(input.files||[]), types=Array.from(input.types||[]);
    if(!files.length && !types.includes("Files") && !docPilotSupport.pdfLink(input))return;
    // OS drag data becomes protected as soon as the original event returns.
    const copy=new DataTransfer();
    for(const file of files)copy.items.add(file);
    for(const type of types)if(!files.length && ["text/uri-list","text/plain","text/x-moz-url","text/x-moz-url-data","downloadurl"].includes(type.toLowerCase())){
      try{copy.setData(type,input.getData(type));}catch{}
    }
    stop(event);
    void check(()=>{
      if(!files.length && types.includes("Files") && !docPilotSupport.pdfLink(copy)) {
        docPilotSupport.record("import.empty_drop");
        tell("Le navigateur n’a transmis aucun fichier. Choisissez le PDF depuis l’Explorateur Windows.");return;
      }
      target.dispatchEvent(new DragEvent("drop",{dataTransfer:copy,bubbles:true,cancelable:true}));
    },target);
  }
  function onFirstEdit(event) {
    const field=selectors(event);
    if(!field?.matches('input,textarea') || !(inputTypes.includes(field.type) || field.type==="password" || field.tagName==="TEXTAREA"))return;
    if (pending || replaying) return;
    void check(()=>{},field,false,false,true);
  }
  function attach(win) {
    if(watched.has(win))return;
    watched.add(win);
    for(const [kind,handler] of [["click",onClick],["submit",onSubmit],["change",onChange],["keydown",onCommand],["drop",onDrop],["input",trackInput],["focusin",onFirstEdit],["cancel",event=>approvedPickers.delete(event.target)]])win.addEventListener(kind,handler,true);
    win.document.addEventListener("load",event=>{
      const frame=event.target;
      if(!frame.matches?.('iframe[title="Connexion IA"]'))return;
      try{if(frame.contentDocument)attach(frame.contentWindow);}catch{}
    },true);
  }
  attach(window);
  return {resume,view,scanView};
})();
"""


def patch_action_update_ui(bundle):
    def once(old, new):
        nonlocal bundle
        if bundle.count(old) != 1:
            raise ValueError(f"Missing or ambiguous action-gate anchor: {old[:60]}")
        bundle = bundle.replace(old, new, 1)

    anchor = 'function Dp(){const[e,t]=N.useState("home"),[n,r]=N.useState("all"),[l,i]=N.useState([]),[s,a]=N.useState(null),[u,d]=N.useState(null)'
    once(anchor, anchor.replace('"home"', "docPilotActionGate.resume.page").replace('"all"', "docPilotActionGate.resume.filter")
         .replace("[u,d]=N.useState(null)", "[u,d]=N.useState(docPilotActionGate.resume.id)"))
    once('[Z,me]=N.useState("storage"),te=N.useCallback', '[Z,me]=N.useState(docPilotActionGate.resume.section),te=N.useCallback')
    once("const navigate=(page,section,filter)=>", "docPilotActionGate.view(e,Z,n,u);\nconst navigate=(page,section,filter)=>")
    once('const [documentId, setDocumentId] = N.useState(null);',
         'const [documentId, setDocumentId] = N.useState(docPilotActionGate.resume.page==="scanner"?docPilotActionGate.resume.scanId||null:null);')
    once('const [duplicate, setDuplicate] = N.useState(false);',
         'const [duplicate, setDuplicate] = N.useState(docPilotActionGate.resume.page==="scanner" && docPilotActionGate.resume.scanDuplicate===true);')
    anchor = 'const busy = state?.running || sending || probing || commandBusy;'
    once(anchor, 'docPilotActionGate.scanView(documentId,duplicate);\n  ' + anchor)
    once('const panel=document.createElement("div");\n panel.style.cssText="position:fixed;inset:0;z-index:99999;',
         'const panel=document.createElement("div");panel.dataset.docpilotQuit="true";\n panel.style.cssText="position:fixed;inset:0;z-index:99999;')
    # Install listeners before the existing bundle's capture-phase drop handler.
    return ACTION_CHECK + "\n" + bundle
