// One view of the active operation. Only the controller advances the five steps.
function FilingProgressDialog() {
  const [flow, setFlow] = N.useState(dpFilingFlow.get());
  const dialog = N.useRef(null);
  const launcher = N.useRef(null);
  const primary = N.useRef(null);
  const files = N.useRef(null);
  const origin = N.useRef(null);
  const visible = !!flow && !flow.minimized;

  N.useEffect(() => {
    const unsubscribe = dpFilingFlow.subscribe(setFlow);
    setFlow(dpFilingFlow.get());
    return unsubscribe;
  }, []);

  N.useEffect(() => {
    if (!flow) {
      const target = origin.current;
      origin.current = null;
      if (target?.isConnected && document.activeElement === document.body) target.focus({preventScroll:true});
      return;
    }
    if (!visible) {
      launcher.current?.focus({preventScroll:true});
      return;
    }
    const panel = dialog.current;
    if (!origin.current?.isConnected) origin.current = document.activeElement;
    if (!panel.open) panel.showModal();
    return () => { if (panel.open) panel.close(); };
  }, [!!flow, visible]);

  // Keep the focus on the current choice, never move it on each progress tick.
  N.useEffect(() => {
    if (!visible || !dialog.current?.open) return;
    const target = primary.current;
    if (target) {
      target.focus({preventScroll:true});
      const bounds = target.getBoundingClientRect();
      if (bounds.top < 0 || bounds.bottom > window.innerHeight) target.scrollIntoView({block:"nearest"});
    }
  }, [visible, flow?.state]);

  // Long paths remain readable without pushing the reason and action off the screen.
  N.useEffect(() => {
    const area = files.current;
    if (!visible || !area) return;
    const resize = () => { area.tabIndex = area.scrollHeight > area.clientHeight + 1 ? 0 : -1; };
    resize();
    if (typeof ResizeObserver !== "undefined") {
      const observer = new ResizeObserver(resize);
      observer.observe(area);
      return () => observer.disconnect();
    }
  }, [visible, flow?.name, flow?.path]);

  if (!flow) return null;

  const steps = ["Document", "Informations", "Dossier", "Doublons", "Classement"];
  const titles = ["Lecture du document", "Vérification des informations", "Vérification du dossier",
    "Recherche de doublons", "Classement en cours"];
  const step = flow.step;
  const running = flow.state === "running";
  const done = flow.state === "done";
  const simulated = flow.state === "simulation";
  const blocked = flow.state === "blocked";
  const review = flow.state === "review";
  const title = running ? titles[step] : done ? "Document classé" : simulated ? "Simulation terminée" :
    review ? "À confirmer" : "Classement en attente";
  const reason = simulated ? "Aucun document n’a été classé." : blocked || review ? flow.reason : "";
  const hasAction = !running && typeof flow.action === "function" && !!flow.actionLabel;
  const icons = {
    brand:"M8 16V5a2 2 0 0 1 2-2h7l4 4v9a2 2 0 0 1-2 2h-9a2 2 0 0 1-2-2ZM16 3v5h5M4 7v12a2 2 0 0 0 2 2h10M12 11h5m-5 3h3",
    document:"M6 3h8l5 5v11a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2ZM14 3v6h5M8 12h7m-7 4h5",
    info:"M9 6h11M9 12h11M9 18h11M3 6l1 1 2-2M3 12l1 1 2-2M3 18l1 1 2-2",
    folder:"M3 8V6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8Zm0 2h18",
    search:"M16.5 10a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0ZM15 15l6 6M7.5 10l1.7 1.7 3.6-3.6",
    archive:"M3 4h18v5H3zM5 9v10a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V9M9 13h6",
    check:"M5 12l4 4L19 6", attention:"M12 5v9m0 4v.5", minimize:"M5 12h14",
    expand:"M5 10V5h5m4 0h5v5m0 4v5h-5m-4 0H5v-5", arrow:"M5 12h14m-6-6 6 6-6 6"
  };
  const glyph = (name,size=24) => o.jsx("svg", {width:size,height:size,viewBox:"0 0 24 24",fill:"none",
    stroke:"currentColor",strokeWidth:size<16?3:1.8,strokeLinecap:"round",strokeLinejoin:"round",
    "aria-hidden":true,focusable:"false",children:o.jsx("path",{d:icons[name]})});
  const stageIcons = ["document","info","folder","search","archive"];
  const current = () => {
    const live = dpFilingFlow.get();
    return live && live.id===flow.id && live.state===flow.state && live.minimized===flow.minimized;
  };
  function leave() {
    if (!current()) return;
    if (running) dpFilingFlow.minimize();
    else dpFilingFlow.close();
  }
  function act() {
    if (!current() || !hasAction) return;
    // Release the modal's inert background before the chosen action focuses a field.
    const panel = dialog.current;
    if (panel?.open) panel.close();
    try { dpFilingFlow.act(); }
    finally {
      const next = dpFilingFlow.get();
      if (next && !next.minimized && panel?.isConnected && !panel.open) panel.showModal();
    }
  }
  function containTab(event) {
    if (event.key !== "Tab") return;
    const controls = dialog.current.querySelectorAll('button:not(:disabled),[tabindex="0"]');
    const first = controls[0], last = controls[controls.length-1];
    if (first && (event.shiftKey ? document.activeElement === first : document.activeElement === last)) {
      event.preventDefault();
      (event.shiftKey ? last : first).focus();
    }
  }
  if (!visible) {
    return Ie.createPortal(o.jsxs("button",{type:"button",ref:launcher,className:"dp-flow39-launcher",
      "data-dp-filing-view":"restore","data-state":flow.state,"aria-haspopup":"dialog",
      onClick:()=>{if(current()) dpFilingFlow.restore()},children:[
        glyph(done?"check":blocked?"attention":stageIcons[step],20),
        o.jsx("span",{"aria-live":"polite",children:title}),glyph("expand",16)
      ]}),document.body);
  }
  function point(label,index) {
    const stage = index < step || done ? "past" : index > step ? "future" :
      blocked ? "blocked" : simulated ? "simulated" : review ? "review" : "current";
    const marker = done ? "check" : stage==="blocked" ? "attention" : null;
    const description = {past:done?"Terminé":"Étape précédente",future:"À venir",current:"En cours",blocked:"En attente",review:"À confirmer",simulated:"Simulation"}[stage];
    return o.jsxs("li",{"data-stage":stage,"aria-current":index===step&&!done&&!simulated?"step":undefined,children:[
      o.jsxs("span",{className:"dp-flow39-point",children:[
        glyph(stageIcons[index]),marker&&o.jsx("span",{className:"dp-flow39-marker",children:glyph(marker,13)})
      ]}),
      o.jsxs("span",{className:"dp-flow39-label",children:[label,
        o.jsx("span",{className:"dp-flow39-sr",children:", "+description})]})
    ]}, label);
  }
  function line(kind,label,value) {
    if (!value) return null;
    return o.jsxs("div",{className:"dp-flow39-row",children:[
      o.jsxs("dt",{children:[glyph(kind==="name"?"document":"folder",19),label]}),
      o.jsx("dd",{className:"dp-flow39-"+kind,children:o.jsx("bdi",{children:value})})
    ]});
  }
  return Ie.createPortal(o.jsxs("dialog",{ref:dialog,className:"dp-flow39","data-state":flow.state,
    "aria-modal":true,"aria-labelledby":"dp-flow39-title","aria-describedby":reason?"dp-flow39-reason":undefined,
    onCancel:event=>{event.preventDefault();leave()},onKeyDown:containTab,children:[
      o.jsxs("div",{className:"dp-flow39-head",children:[
        o.jsxs("span",{className:"dp-flow39-brand",children:[glyph("brand",24),"DocPilot"]}),
        running&&o.jsxs("button",{type:"button",ref:primary,"data-dp-filing-view":"minimize",onClick:leave,
          className:"dp-flow39-button",children:[glyph("minimize",17),"Réduire"]})
      ]}),
      o.jsxs("div",{className:"dp-flow39-body",children:[
        o.jsx("ol",{className:"dp-flow39-steps","aria-label":"Étapes du classement",children:steps.map(point)}),
        o.jsxs("div",{className:"dp-flow39-status",role:"status","aria-live":"polite","aria-atomic":true,children:[
          !done&&!simulated&&o.jsx("p",{className:"dp-flow39-step",children:"Étape "+(step+1)+" sur 5 · "+steps[step]}),
          o.jsx("h2",{id:"dp-flow39-title",children:title}),
          reason&&o.jsx("p",{id:"dp-flow39-reason",className:"dp-flow39-reason",children:reason})
        ]}),
        (flow.name||flow.path)&&o.jsxs("dl",{ref:files,className:"dp-flow39-files","aria-label":"Document et destination",children:[
          line("name","Document",flow.name),line("path","Destination",flow.path)
        ]}),
        running?o.jsx("p",{className:"dp-flow39-note",children:"Vous pouvez réduire cette fenêtre. DocPilot continue le traitement."}):
          o.jsxs("div",{className:"dp-flow39-actions",children:[
            hasAction&&o.jsxs("button",{type:"button",className:"dp-flow39-button dp-flow39-primary",
              "data-dp-filing-action":"",ref:primary,onClick:act,children:[flow.actionLabel,glyph("arrow",18)]}),
            o.jsx("button",{type:"button",ref:hasAction?null:primary,"data-dp-filing-view":"close",onClick:leave,
              className:"dp-flow39-button"+(hasAction?"":" dp-flow39-primary"),children:done||simulated?"Terminer":"Retour"})
          ]})
      ]})
    ]}),document.body);
}
