// The server owns the automatic name. Only an explicit choice changes the saved preference.
function dpName40Review(doc) {
  const message=doc?.confidence?.naming_review?.detail;
  return typeof message==="string"?message.trim():"";
}

function dpName40Extension(value) {
  return String(value||"").match(/\.[a-z0-9]{1,12}$/i)?.[0]||"";
}

function dpName40Plan(doc,kind,mode="keep",value="") {
  const source=doc.original_filename||"";
  const originalExt=dpName40Extension(source);
  const preserve=doc.converted_from_original&&!archiveMonetary(kind);
  const extension=preserve?originalExt:".pdf";
  const base=name=>{
    const ext=dpName40Extension(name);
    return ext&&[extension,originalExt,".pdf"].some(item=>item&&ext.toLowerCase()===item.toLowerCase())?
      name.slice(0,-ext.length):name;
  };
  const withExtension=name=>name&&extension?base(name)+extension:"";
  const automatic=withExtension(doc.automatic_filename);
  const original=withExtension(source);
  const saved=withExtension(doc.proposed_filename);
  const text=typeof value==="string"?value.trim():"";
  const stem=base(text).normalize("NFC").trim();
  const manual=mode==="custom"||mode==="original";
  const name=mode==="original"?original:mode==="custom"?(stem?stem+extension:""):
    mode==="auto"?automatic:saved||automatic;
  let error="";
  if (!extension) error="Le format du fichier reste à vérifier.";
  else if (manual) {
    const part=base(name);
    if (!part||/^[. ]+$/.test(part)) error="Saisissez un nom pour ce fichier.";
    else if (/[\\/:*?"<>|\x00-\x1f]/.test(part)||/[. ]$/.test(part)||/^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)/i.test(part))
      error="Ce nom ne convient pas à Windows. Choisissez un autre nom.";
    else if (Array.from(part).length>120) error="Raccourcissez le nom à 120 caractères.";
  }
  const payload=mode==="keep"||error?{}:{proposed_filename:mode==="auto"?null:name};
  return {name,stem:base(name),automatic,original,extension,payload,error};
}

function DocPilotName40({doc,kind,plan,mode,value,review,confirmed,busy,analyzing,
  onKind,onConfirm,onAnalyze,onChoose,onRename}) {
  const editing=mode==="custom";
  const editor=N.useRef(null);
  N.useEffect(()=>{
    if (editing && editor.current) {
      editor.current.focus();
      editor.current.select();
    }
  },[editing]);
  const choice=mode==="keep"?(doc.filename_is_custom?
    (plan.name===plan.original?"original":"saved"):"auto"):mode;
  const button=(label,action,selected,disabled=false)=>o.jsx("button",{
    "data-filing-field":action===onRename&&!editing?"filename":undefined,type:"button",disabled:busy||disabled,onClick:action,"aria-pressed":selected,children:label});
  const suggestions=(Array.isArray(doc.naming_choices)?doc.naming_choices:[])
    .filter(item=>item&&typeof item.filename==="string"&&item.filename.trim())
    .map(item=>({...item,stem:dpName40Plan(doc,kind,"custom",item.filename).stem}));
  return o.jsxs("section",{className:"dp-name40","aria-label":"Nom et type du document",children:[
    o.jsxs("div",{className:"dp-name40-heading",children:[
      o.jsx("strong",{children:"Nom au classement"}),
      button("Renommer",onRename,editing)
    ]}),
    o.jsx("div",{className:"dp-name40-preview","data-filing-field":"name",tabIndex:-1,
      children:plan.name||(!editing?"Nom à confirmer après vérification":"Saisissez un nom")}),
    doc.original_filename&&plan.name!==doc.original_filename&&o.jsx("small",{children:"Nom d’origine · "+doc.original_filename}),
    kind!==archiveDocumentInfo(doc).document_type&&o.jsx("small",{children:"DocPilot vérifiera le nom et le dossier après le changement de type."}),
    editing&&o.jsxs("div",{className:"dp-name40-edit",children:[
      o.jsx("input",{id:"pilot-custom-filename","data-filing-field":"filename","aria-label":"Nom du fichier",
        "aria-invalid":!!plan.error,ref:editor,value,disabled:busy,autoComplete:"off",
        onChange:event=>onChoose("custom",event.target.value),
        onBlur:()=>{if(value!==plan.stem&&!plan.error)onChoose("custom",plan.stem)}}),
      o.jsx("span",{children:plan.extension})
    ]}),
    plan.error&&o.jsx("p",{className:"dp-name40-note",role:"alert",children:plan.error}),
    o.jsxs("div",{className:"dp-name40-choices",children:[
      button("Nom automatique",()=>onChoose("auto",""),choice==="auto"),
      button("Garder le nom d’origine",()=>onChoose("original",""),choice==="original",!plan.original)
    ]}),
    suggestions.length>0&&o.jsxs("details",{children:[
      o.jsx("summary",{children:"Autres noms proposés"}),
      ...suggestions.map((option,index)=>o.jsx("button",{type:"button",disabled:busy,
        onClick:()=>onChoose("custom",option.stem),children:option.stem+plan.extension},option.id||index))
    ]}),
    o.jsxs("div",{className:"dp-name40-type",children:[
      o.jsx("label",{htmlFor:"dp-name40-kind",children:"Type de document"}),
      o.jsx("select",{id:"dp-name40-kind","data-filing-field":"kind",value:kind,disabled:busy,
        onChange:event=>onKind(event.target.value),
        children:archiveDocumentTypes.map(([key,label])=>o.jsx("option",{value:key,children:label},key))}),
      review&&!confirmed&&o.jsxs("div",{className:"dp-name40-note",role:"status",children:[
        o.jsx("p",{children:review}),
        o.jsx("p",{children:"Corrigez le type ci-dessus ou confirmez votre choix."}),
        button("Confirmer ce type",onConfirm)
      ]}),
      review&&confirmed&&o.jsx("small",{role:"status",children:"Type confirmé pour ce classement."}),
      button(analyzing?"Analyse en cours…":"Réanalyser le contenu",onAnalyze)
    ]})
  ]});
}
