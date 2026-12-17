from pathlib import Path
s=Path('roles49/roles.mjs').read_text(encoding='utf8')
def sub(a,b):
 global s
 assert s.count(a)==1,a
 s=s.replace(a,b)
sub('function dpOriginal(doc){',Path('doublons/quick.js').read_text(encoding='utf8')+'\nfunction dpOriginal(doc){')
sub('i(await F.documents())','i(dpIndexPaths(await F.documents()))')
sub('const C=window.setInterval(te,3000);return()=>window.clearInterval(C)','window.addEventListener("docpilot-copy-dismissed",te);const C=window.setInterval(te,3000);return()=>{window.clearInterval(C);window.removeEventListener("docpilot-copy-dismissed",te)}')
sub('{duplicate:!classified,originalId:original,open:actions.open}', '{duplicate:!classified,originalId:original,open:actions.open,copy:classified?null:d}')
sub('  const url="/api/v1/documents/"+flow.id+"/relocation";','''  const copy=flow.relocate.copy;
  const early=dpQuickPath(copy);
  const cancelable=dpExactCopy(copy)&&!isTreated(copy)&&!uncertain;
  const url="/api/v1/documents/"+flow.id+"/relocation";''')
sub('    paths.length>0&&o.jsxs("div",{className:"dp-relocate41-paths"', '''    pending&&early&&o.jsxs("div",{className:"dp-relocate41-paths",role:"status",children:[
      o.jsxs("div",{children:[o.jsx("small",{children:"Dernier emplacement connu · vérification en cours"}),
      o.jsx("bdi",{className:"dp-relocate41-current",style:{overflowWrap:"anywhere"},children:early})]})]}),
    paths.length>0&&o.jsxs("div",{className:"dp-relocate41-paths"''')
sub('      button("keep",uncertain?"Retour":"Garder ici",leave),','''      cancelable&&o.jsx(CancelCopy,{doc:copy,disabled:busy,posting,back:()=>{if(live())leave()}}),
      button("keep",uncertain||cancelable?"Retour":"Garder ici",leave),''')
sub(' const done=isTreated(doc),ok=!done&&!!archivedLocation(doc);',''' const done=isTreated(doc),ok=!done&&!!archivedLocation(doc);
 if(!done&&dpExactCopy(doc))return o.jsx(CancelCopy,{doc,disabled,back});''')
sub('    onOpenOriginal&&o.jsx("button",{type:"button",className:"pilot-secondary",onClick:()=>onOpenOriginal(dpOriginal(doc))', '''    dpQuickPath(doc)&&o.jsx("div",{style:{overflowWrap:"anywhere"},children:"Dernier emplacement connu · "+dpQuickPath(doc)}),
    onOpenOriginal&&o.jsx("button",{type:"button",className:"pilot-secondary",onClick:()=>onOpenOriginal(dpOriginal(doc))''')
Path('doublons/quick.mjs').write_text(s,encoding='utf8')
