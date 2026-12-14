// No report in local storage, logs, support messages or URLs. Only the displayed
// text is copied, and only when the user explicitly clicks the copy button.
function DocPilotNas43({open,setOpen,check,busy}) {
  const [result,setResult]=N.useState(null),[loading,setLoading]=N.useState("");
  const [error,setError]=N.useState(""),[feedback,setFeedback]=N.useState("");
  const sequence=N.useRef(0),details=N.useRef(null),text=N.useRef(null),trigger=N.useRef(null);
  N.useEffect(()=>()=>{sequence.current++},[]);

  async function diagnose(recheck) {
    if(busy||loading)return;
    const ticket=++sequence.current;
    setOpen(true);setResult(null);setError("");setFeedback("");
    setLoading(recheck?"Recherche du dossier de travail…":"Vérification de l’accès au NAS…");
    try {
      if(recheck){
        const ok=await check();
        if(ticket!==sequence.current)return;
        if(!ok){
          setError("La détection a échoué. Vérifiez votre connexion, puis réessayez.");
          return;
        }
        setLoading("Vérification de l’accès au NAS…");
      }
      // A disconnected SMB drive may need longer than the default 15 s GET.
      const response=await docPilotFetch("/api/v1/workspace/diagnostic",{
        cache:"no-store",signal:AbortSignal.timeout(35000)
      });
      if(response.status===409){
        if(ticket===sequence.current)setError("Un diagnostic est déjà en cours. Patientez, puis réessayez.");
        return;
      }
      if(!response.ok)throw Error();
      const data=await response.json();
      if(typeof data?.ready!=="boolean"||![data.title,data.message,data.report].every(v=>typeof v==="string"&&v.trim()))throw Error();
      if(ticket===sequence.current)setResult(data);
    }catch{
      if(ticket===sequence.current)setError("Diagnostic indisponible. Relancez la détection pour vérifier le dossier.");
    }finally{
      if(ticket===sequence.current)setLoading("");
    }
  }
  function close(){
    ++sequence.current;
    setOpen(false);setResult(null);setLoading("");setError("");setFeedback("");
    trigger.current?.focus({preventScroll:true});
  }
  async function copy(){
    if(!result)return;
    const ticket=sequence.current;
    try{
      await navigator.clipboard.writeText(result.report);
      if(ticket===sequence.current)setFeedback("Rapport copié.");
    }catch{
      if(ticket!==sequence.current||!text.current||!details.current)return;
      // Some embedded browsers deny clipboard access. Keep a visible, selected
      // plain-text fallback rather than reporting a copy that did not succeed.
      details.current.open=true;
      text.current.focus();
      const range=document.createRange();
      range.selectNodeContents(text.current);
      const selection=window.getSelection();
      selection?.removeAllRanges();selection?.addRange(range);
      setFeedback(selection?.toString()?"Appuyez sur Ctrl+C pour copier le texte sélectionné.":"Sélectionnez le rapport, puis appuyez sur Ctrl+C.");
    }
  }
  return o.jsxs(o.Fragment,{children:[
    o.jsx("button",{type:"button",className:"pilot-secondary dp-nas43-trigger",ref:trigger,
      "aria-expanded":open,"aria-controls":"dp-nas43-panel",disabled:busy&&!open,
      onClick:()=>open?close():diagnose(false),children:"Diagnostic NAS"}),
    o.jsxs("section",{id:"dp-nas43-panel",hidden:!open,"aria-label":"Diagnostic NAS",
      "data-ready":result?String(result.ready):undefined,children:[
      o.jsxs("div",{role:"status","aria-live":"polite","aria-atomic":true,children:[
        loading&&o.jsx("p",{children:loading}),
        error&&o.jsx("p",{children:error}),
        result&&o.jsx("h3",{children:result.title}),
        result&&o.jsx("p",{children:result.message})
      ]}),
      !loading&&o.jsxs("div",{className:"dp-nas43-actions",children:[
        o.jsx("button",{type:"button",disabled:busy,className:"pilot-secondary",onClick:()=>diagnose(true),children:"Relancer la détection"}),
        result&&o.jsx("button",{type:"button",className:"pilot-secondary",onClick:copy,children:"Copier le rapport"}),
        o.jsx("button",{type:"button",className:"pilot-secondary",onClick:close,children:"Fermer"})
      ]}),
      result&&o.jsxs("details",{ref:details,children:[
        o.jsx("summary",{children:"Voir le rapport"}),
        o.jsx("pre",{tabIndex:0,ref:text,children:result.report})
      ]}),
      result&&o.jsx("p",{role:"status",className:"dp-nas43-feedback",children:feedback||"Le rapport reste sur ce poste. Aucun envoi automatique."})
    ]})
  ]});
}
