"""Apply the duplicate and verified move dialogue to the beta 40 web bundle."""
from __future__ import annotations

import json
from pathlib import Path


def patch_ui(src: str) -> str:
    tools = Path(__file__).resolve().parent

    def change(before: str, after: str) -> None:
        nonlocal src
        if src.count(before) != 1:
            raise RuntimeError(f"Unexpected relocation hook: {before[:80]!r}")
        src = src.replace(before, after, 1)

    # Use the existing filing controller. Only exact matches may ask the server
    # for a move. A potential business duplicate still requires manual review.
    change('if(snapshot?.state==="running"){restore();return null;}',
           'if(snapshot?.relocate)return null;\n    if(snapshot?.state==="running"){restore();return null;}')
    change('function stop(step,reason,label,callback,state="blocked")',
           'function stop(step,reason,label,callback,state="blocked",relocate=null)')
    change('publish({...snapshot,step,state,reason,action:callback',
           'publish({...snapshot,step,state,reason,relocate,action:callback')
    change('''    function duplicate(d) {
      const original=dpOriginal(d);
      if (original && actions.open) return stop(3,"Ce document a déjà été importé.","Ouvrir l’original",()=>actions.open(original));
      stop(3,"Il existe déjà une copie de ce document.","Vérifier la copie",actions.inspect);
    }''', '''    function duplicate(d,classified=false,confirmed=false) {
      if(!active())return;
      if(!Number.isSafeInteger(d.id)||d.id<=0||snapshot.id!==d.id||
         !(classified||confirmed||d.status==="DUPLICATE"||archiveDuplicateInfo(d).matches?.length))
        return stop(3,"Une copie possible reste à vérifier.","Vérifier la fiche",actions.inspect);
      const original=dpOriginal(d),linked=original&&actions.open;
      stop(classified?2:3,"",linked?"Ouvrir l’original":"Vérifier la copie",
        linked?()=>actions.open(original):actions.inspect,classified?"review":"blocked",
        {duplicate:!classified,originalId:original,open:actions.open});
    }''')
    change('return stop(3,"Un doublon a été détecté."',
           'if(code==="archive_duplicate"&&snapshot.id)return duplicate({...doc,id:snapshot.id},false,true);\n'
           '        return stop(3,"Un doublon a été détecté."')
    change('  return {get:()=>snapshot,subscribe(fn)', '''  function relocated(previous,result) {
    if(snapshot!==previous||!previous.relocate||result?.verified!==true)return;
    const original=result.original_id,open=previous.relocate.open;
    const linked=open&&Number.isSafeInteger(original)&&original>0&&original!==previous.id;
    publish({...previous,step:4,state:"done",name:result.to_path.split("/").pop(),path:result.to_path,
      reason:"",moved:true,originalId:original,relocate:null,
      actionLabel:linked?"Ouvrir l’original":"",action:linked?()=>open(original):null});
  }
  return {get:()=>snapshot,relocated,subscribe(fn)''')

    # Reuse native modal focus handling, escape, the five stages and the success
    # view. Escape is unavailable while waiting for the result of a write.
    change('  const dialog = N.useRef(null);', '  const dialog = N.useRef(null);\n  const posting = N.useRef(false);')
    change('  function leave() {\n    if (!current()) return;',
           '  function leave() {\n    if (!current() || posting.current) return;')
    change('const title = running ? titles[step] :',
           '''const title = flow.relocate ? flow.relocate.duplicate ? "Doublon détecté" : "Reclasser le document" :
    flow.moved ? "Document déplacé" : running ? titles[step] :''')
    change('button:not(:disabled),[tabindex="0"]',
           'button:not(:disabled),input:not(:disabled),select:not(:disabled),[tabindex="0"]')
    change('className:"dp-flow39","data-state":flow.state,',
           'className:"dp-flow39","data-state":flow.state,"data-relocate":flow.relocate?"true":undefined,')
    change('(flow.name||flow.path)&&o.jsxs("dl",',
           'flow.relocate?o.jsx(DocPilotRelocation41,{flow,primary,dialog,posting,leave},flow.id):\n'
           '        (flow.name||flow.path)&&o.jsxs("dl",')
    change('running?o.jsx("p",{className:"dp-flow39-note"',
           'flow.relocate?null:running?o.jsx("p",{className:"dp-flow39-note"')

    # Offer the same read-only preview from a classified original and from its
    # duplicate form, including scanner imports.
    change('o.jsx("button",{className:"pilot-back",onClick:t,children:"← Documents"}),',
           '''o.jsx("button",{className:"pilot-back",onClick:t,children:"← Documents"}),
    (filingSucceeded(l)||l.status==="DUPLICATE"||archiveDuplicateInfo(l).matches?.length>0)&&
      o.jsx("button",{type:"button",className:"pilot-secondary","data-dp-relocate":"open",
        disabled:Tn||R||filingRechecking,onClick:()=>dpFilingFlow.begin(l,{open:onOpenOriginal})?.duplicate(l,filingSucceeded(l)),
        children:"Reclasser"}),''')
    change('o.jsx(kp,{id,onBack:onNew,onChanged:te,onDelete:v})',
           'o.jsx(kp,{id,onBack:onNew,onChanged:te,onDelete:v,onOpenOriginal:id=>{d(id);t("documents")}})')
    # Refresh the list and the open document without resetting an unrelated
    # draft or triggering a second archive operation.
    change('N.useEffect(()=>{te(),F.settings().then(a)',
           '''N.useEffect(()=>dpFilingFlow.subscribe(state=>{if(state?.moved)void te()}),[te]);
 N.useEffect(()=>{te(),F.settings().then(a)''')
    change('const persistedDraft=l?detailPersistedDraft(l):"";', '''N.useEffect(()=>{
  let active=true;
  const off=dpFilingFlow.subscribe(state=>{
    if(!state?.moved||(state.id!==e&&state.originalId!==e))return;
    F.document(e).then(fresh=>{
      if(active&&fresh.id===e)i(current=>current?.id===e?fresh:current);
    }).catch(()=>{if(active)Mt("Document déplacé. Rouvrez la fiche pour actualiser son emplacement.")});
  });
  return ()=>{active=false;off()};
 },[e]);
 const persistedDraft=l?detailPersistedDraft(l):"";''')

    css = json.dumps((tools / "relocate_ui41.css").read_text(encoding="utf-8"), ensure_ascii=False)
    script = (tools / "relocate_ui41.js").read_text(encoding="utf-8")
    return ("const dpMoveStyle41=document.createElement('style');dpMoveStyle41.textContent=" + css +
            ";document.head.appendChild(dpMoveStyle41);\n" + script + "\n" + src)
