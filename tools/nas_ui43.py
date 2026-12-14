"""Add the local NAS diagnostic to the beta 42 workspace banner."""
from __future__ import annotations

import json
from pathlib import Path


def patch_ui(src: str) -> str:
    directory = Path(__file__).resolve().parent

    def change(before: str, after: str) -> None:
        nonlocal src
        if src.count(before) != 1:
            raise RuntimeError(f"Unexpected NAS diagnostic hook: {before[:90]!r}")
        src = src.replace(before, after, 1)

    # Keep the original check, workspace polling, QuickConnect and manual selection.
    # The diagnostic sits next to the details element so it remains accessible
    # when the verified workspace is collapsed, or changes state during a check.
    change("function WorkspaceGate(){", """function WorkspaceGate({dashboard}={}){
 const [nasOpen,setNasOpen]=N.useState(false);""")
    # The dashboard polls workspace itself. Reuse that status and its setter.
    change("N.useEffect(()=>{let live=true,active=false;async function refresh(){if(active)return;active=true;try{const response=await docPilotFetch('/api/v1/workspace');",
           "N.useEffect(()=>{if(dashboard)return;let live=true,active=false;async function refresh(){if(active)return;active=true;try{const response=await docPilotFetch('/api/v1/workspace');")
    change("""try{await request('/api/v1/workspace/check',{method:'POST'})}catch(e){setError(docPilotContext.message(e,"archive",e.message))}""",
           """try{const checked=await request('/api/v1/workspace/check',{method:'POST'});dashboard?.(checked);return true}catch(e){setError(docPilotContext.message(e,"archive",e.message));return false}""")
    change('return o.jsxs(info?.ready?"details":"section",{className:"pilot-workspace-gate "',
           '''if(dashboard)return o.jsx(DocPilotNas43,{open:nasOpen,setOpen:setNasOpen,check,busy});
 return o.jsxs("div",{className:"dp-nas43",children:[
   o.jsxs(info?.ready?"details":"section",{className:"pilot-workspace-gate "''')
    change('o.jsx("button",{className:"pilot-secondary",disabled:busy,onClick:check,children:busy?"Vérification…":"Relancer la détection"})',
           '!nasOpen&&o.jsx("button",{className:"pilot-secondary",disabled:busy,onClick:check,children:busy?"Vérification…":"Relancer la détection"})')
    change('children:"Vérifier et utiliser par défaut"})]})]});',
           '''children:"Vérifier et utiliser par défaut"})]})]}),
   o.jsx(DocPilotNas43,{open:nasOpen,setOpen:setNasOpen,check,busy})
 ]});''')
    change(r'''children: storage?.root || "Ouvrir les dossiers \u2192" })
        ] })
      ] })''', r'''children: storage?.root || "Ouvrir les dossiers \u2192" })
        ] })
      ] }),
      o.jsx(WorkspaceGate,{dashboard:setStorage})''')
    css = json.dumps((directory / "nas_ui43.css").read_text(encoding="utf-8"), ensure_ascii=False)
    js = (directory / "nas_ui43.js").read_text(encoding="utf-8")
    return ("const dpNasStyle43=document.createElement('style');dpNasStyle43.textContent=" + css
            + ";document.head.appendChild(dpNasStyle43);\n" + js + "\n" + src)
