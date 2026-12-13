// A move is proposed only for one existing, verified archive entry.
// The server checks the original, destination and token again when committing.
function dpRelocation41Problem(data) {
  const paths=data?.current_paths;
  if (Array.isArray(paths)&&paths.length>1) return "Plusieurs copies existent. Vérifiez leur emplacement avant de continuer.";
  if (data?.allowed!==true) return data?.reason||"DocPilot ne peut pas déplacer ce fichier.";
  if (!Array.isArray(paths)||paths.length!==1||typeof paths[0]!=="string"||!paths[0].trim())
    return "DocPilot ne trouve pas la copie à déplacer.";
  if (typeof data.token!=="string"||!data.token.trim()||!Array.isArray(data.folders))
    return "L’emplacement doit être vérifié à nouveau.";
  return "";
}

function dpRelocation41Input(source,folder,filename,folders) {
  if (!folder||!folders.includes(folder)||/[\\:]/.test(folder)||folder.split("/").some(s=>!s||s==="."||s===".."))
    return "Choisissez un dossier de la liste.";
  if (!filename||filename!==filename.trim()||/[\\/:*?"<>|\x00-\x1f]/.test(filename)||
      /[. ]$/.test(filename)||/^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)/i.test(filename))
    return "Vérifiez le nom du fichier.";
  const ext=source.match(/\.[a-z0-9]{1,12}$/i)?.[0];
  if (!ext||filename.length<=ext.length||!filename.toLowerCase().endsWith(ext.toLowerCase()))
    return ext?"Conservez l’extension "+ext+" du fichier.":"Le format du fichier est à vérifier.";
  if (dpSamePath(source,folder+"/"+filename)) return "Choisissez un autre dossier ou modifiez le nom.";
  return "";
}

// Filter only the server's allow-list. A search never triggers a NAS read.
function dpRelocation41Text(value) {
  return value.toLowerCase().normalize("NFD").replace(/\p{M}/gu,"")
    .replace(/œ/g,"oe").replace(/æ/g,"ae").replace(/ß/g,"ss")
    .replace(/[^\p{L}\p{N}]+/gu," ").trim();
}

function DocPilotRelocation41({flow,primary,dialog,posting,leave}) {
  const [data,setData]=N.useState(null),[pending,setPending]=N.useState(true);
  const [folder,setFolder]=N.useState(""),[filename,setFilename]=N.useState("");
  const [hint,setHint]=N.useState(""),[retry,setRetry]=N.useState(0);
  const [preview,setPreview]=N.useState(null),[busy,setBusy]=N.useState(false);
  const [failure,setFailure]=N.useState(""),[uncertain,setUncertain]=N.useState(false);
  const [armed,setArmed]=N.useState(false);
  const previous=N.useRef(null),choice=N.useRef(null),folderControl=N.useRef(null);
  const url="/api/v1/documents/"+flow.id+"/relocation";
  const live=()=>dpFilingFlow.get()===flow;
  const paths=Array.isArray(data?.current_paths)?data.current_paths.filter(p=>typeof p==="string"):[];
  const options=N.useMemo(()=>Array.isArray(data?.folders)?data.folders
    .filter(p=>typeof p==="string"&&p).map(path=>({path,text:dpRelocation41Text(path)})):[],[data]);
  const matches=value=>{
    const terms=dpRelocation41Text(value).split(" ");
    return options.filter(option=>terms.every(term=>option.text.includes(term))).map(option=>option.path);
  };
  const folders=N.useMemo(()=>matches(hint),[options,hint]);
  const message=failure||(data?dpRelocation41Problem(data):"");
  const allowed=data&&!message&&!uncertain;
  const original=data?.original_id||flow.relocate.originalId;
  const target=folder&&filename?folder+"/"+filename:"";
  const inputIssue=allowed?dpRelocation41Input(paths[0],folder,filename,folders):"";
  const button=(key,label,action,disabled=false,main=false)=>o.jsx("button",{
    type:"button",disabled:busy||disabled,className:"dp-flow39-button"+(main?" dp-flow39-primary":""),
    "data-dp-relocate":key,"data-dp-filing-view":key==="keep"?"close":undefined,
    ref:key==="keep"?primary:null,onClick:action,children:label
  },key);

  N.useEffect(()=>{
    let synced=true;
    const valid=()=>synced&&live();
    const timer=window.setTimeout(async()=>{
      try{
        const response=await docPilotFetch(url,{cache:"no-store"});
        const value=await pilotApiJson(response);
        if(!valid())return;
        if(!response.ok||!value){
          setFailure(typeof value?.detail==="string"?value.detail:"Impossible de vérifier l’emplacement. Vérifiez la connexion.");
          return;
        }
        const draft=previous.current;
        const preserve=draft&&draft.path===value.current_paths?.[0]&&draft.original===value.original_id;
        const selected=preserve?draft.folder:value.folder;
        setFilename(preserve?draft.filename:typeof value.filename==="string"?value.filename:"");
        setFolder(Array.isArray(value.folders)&&value.folders.includes(selected)?selected:"");
        if(!preserve)setHint("");
        previous.current=null;
        setData(value);setFailure("");setUncertain(false);
      }catch{
        if(valid())setFailure("DocPilot ne peut pas vérifier l’emplacement. Vérifiez la connexion.");
      }finally{if(valid())setPending(false)}
    },0);
    return ()=>{window.clearTimeout(timer);synced=false};
  },[flow.id,retry]);

  N.useEffect(()=>{
    if(!preview){setArmed(false);return}
    // A double click on the preview button must never accept the move.
    const timer=window.setTimeout(()=>setArmed(true),500);
    if(choice.current){
      choice.current.focus({preventScroll:true});
      choice.current.scrollIntoView({block:"nearest"});
    }
    return ()=>window.clearTimeout(timer);
  },[preview]);

  function search(value){
    if(value===hint||posting.current)return;
    if(folder&&!matches(value).includes(folder))setFolder("");
    setPreview(null);setHint(value);
  }
  function refresh(){
    if(posting.current||pending)return;
    previous.current=allowed?{path:paths[0],original:data.original_id,folder,filename}:null;
    if(!uncertain)setData(null);
    setPreview(null);setPending(true);setFailure("");setRetry(count=>count+1);
  }
  function open(id){
    if(posting.current||!live())return;
    if(dialog.current?.open)dialog.current.close();
    dpFilingFlow.close();
    flow.relocate.open(id);
  }
  function prepare(){
    if(!live()||posting.current||pending||!allowed||inputIssue)return;
    setArmed(false);setPreview(Object.freeze({from:paths[0],to:target,token:data.token,folder,filename}));
  }
  async function confirm(){
    if(!live()||posting.current||pending||!allowed||inputIssue||!preview||!armed||
       folderControl.current?.value!==folder||
       preview.token!==data.token||preview.folder!==folder||preview.filename!==filename||
       preview.from!==paths[0]||preview.to!==target)return;
    posting.current=true;setBusy(true);setFailure("");
    try{
      const response=await docPilotFetch(url,{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({confirmed:true,token:preview.token,folder:preview.folder,filename:preview.filename})});
      const value=await pilotApiJson(response);
      if(!live())return;
      if(!response.ok&&response.status<500){
        setFailure(typeof value?.detail==="string"?value.detail:"Le déplacement a été refusé. Vérifiez le dossier et le nom.");
        return;
      }
      if(!response.ok||value?.verified!==true||value.from_path!==preview.from||value.to_path!==preview.to||
          (data.original_id!=null&&value.original_id!==data.original_id))throw Error("unverified");
      dpFilingFlow.relocated(flow,value);
    }catch{
      if(live()){
        setUncertain(true);
        setFailure("Le déplacement n’est pas confirmé. Vérifiez les deux dossiers avant de continuer.");
      }
    }finally{
      posting.current=false;
      if(live()){setPreview(null);setBusy(false)}
    }
  }
  const canOpen=typeof flow.relocate.open==="function";
  const explain=busy?"Déplacement en cours. Laissez DocPilot ouvert.":
    pending?"Vérification de la copie…":message;
  return o.jsxs("section",{className:"dp-relocate41","aria-label":"Reclassement du document",children:[
    paths.length>0&&o.jsxs("div",{className:"dp-relocate41-paths",children:[
      o.jsxs("div",{children:[
        o.jsx("small",{children:uncertain?"Emplacement initial":paths.length>1?"Emplacements actuels":"Emplacement actuel"}),
        ...paths.map((path,i)=>o.jsx("bdi",{className:"dp-relocate41-current",children:path},i))
      ]}),
      (allowed||uncertain)&&o.jsx("span",{className:"dp-relocate41-arrow","aria-hidden":true,children:"→"}),
      (allowed||uncertain)&&o.jsxs("div",{children:[
        o.jsx("small",{children:uncertain?"Destination demandée":"Nouvel emplacement"}),
        o.jsx("bdi",{className:"dp-relocate41-target",children:target||"À préciser"})
      ]})
    ]}),
    explain&&o.jsx("p",{role:message?"alert":"status",className:"dp-relocate41-reason",children:explain}),
    allowed&&o.jsxs("div",{className:"dp-relocate41-inputs",children:[
      o.jsxs("div",{className:"dp-relocate41-search",children:[
        o.jsx("label",{htmlFor:"dp-relocate41-filter",children:"Rechercher"}),
        o.jsx("button",{type:"button",disabled:busy||pending,onClick:refresh,"data-dp-relocate":"refresh",
          "aria-label":"Actualiser les dossiers",children:"Actualiser"}),
        o.jsx("input",{id:"dp-relocate41-filter",value:hint,
        type:"search",autoComplete:"off",disabled:busy,placeholder:"Fournisseur ou année",onChange:e=>search(e.target.value)})]}),
      o.jsxs("label",{children:["Dossier de destination",o.jsxs("select",{id:"dp-relocate41-folder",ref:folderControl,value:folder,
        disabled:busy||pending,onChange:e=>{setPreview(null);setFolder(e.target.value)},children:[
          o.jsx("option",{value:"",children:pending?"Recherche…":folders.length?"Choisir un dossier":"Aucun dossier trouvé"},""),
          ...folders.map(path=>o.jsx("option",{value:path,children:path},path))
        ]})]}),
      o.jsxs("label",{children:["Nom du fichier",o.jsx("input",{id:"dp-relocate41-name",value:filename,
        autoComplete:"off",disabled:busy,onChange:e=>{setPreview(null);setFilename(e.target.value)}})]})
    ]}),
    allowed&&!pending&&!busy&&o.jsx("p",{role:"status",tabIndex:preview?-1:undefined,ref:choice,
      className:preview?"dp-relocate41-question":"dp-relocate41-hint",
      children:preview?"Déplacer cette copie vers le nouvel emplacement ?":!folders.length?"Aucun dossier trouvé. Modifiez la recherche ou actualisez les dossiers.":inputIssue||"Le fichier sera déplacé sans remplacer un autre document."}),
    o.jsxs("div",{className:"dp-flow39-actions",children:[
      allowed&&(preview?button("confirm",busy?"Déplacement…":"Confirmer le déplacement",confirm,!armed||pending||!!inputIssue,true):
        button("preview","Déplacer",prepare,pending||!!inputIssue,true)),
      !!message&&button("refresh","Vérifier l’emplacement",refresh,pending,true),
      button("keep",uncertain?"Retour":"Garder ici",leave),
      canOpen&&Number.isSafeInteger(original)&&original>0&&original!==flow.id&&
        button("original","Ouvrir l’original",()=>open(original)),
      canOpen&&flow.relocate.duplicate&&button("document","Voir la fiche",()=>open(flow.id))
    ]})
  ]});
}
