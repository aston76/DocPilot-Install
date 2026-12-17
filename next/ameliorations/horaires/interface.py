from pathlib import Path
import json,hashlib
here=Path(__file__).resolve().parent
source=(here.parent/'interface/interface.mjs').read_bytes()
assert hashlib.sha256(source).hexdigest()=='ee9aef41410c9bba8546c76d90152548e6feb9dd5efcd2cb4dfe78e6b740bf5f'
s=source.decode('utf8')
key='nav("pc", "Rechercher sur ce PC", "pc")'
assert s.count(key)==1
s=s.replace(key,key+''',
          o.jsxs("button",{type:"button",id:"dp-open-outlook",className:"wine-nav-link",onClick:()=>{setOpen(false);dpOutlookPicker(docs,onOutlookDoc)},children:[
            o.jsx("svg",{width:23,height:23,viewBox:"0 0 24 24",fill:"none",stroke:"currentColor",strokeWidth:1.7,strokeLinejoin:"round","aria-hidden":"true",children:o.jsx("path",{d:"M2 5h20v14H2z M2 5l10 8L22 5"})}),
            o.jsx("span",{children:"Dossiers Outlook"})]})''')
for key,new in [('function WineShell({ companyFilter,','function WineShell({ onOutlookDoc,companyFilter,'),('o.jsxs(WineShell,{companyFilter,','o.jsxs(WineShell,{onOutlookDoc:id=>{d(id);t("documents")},companyFilter,')]:
    assert s.count(key)==1
    s=s.replace(key,new)
key='className: "wine-dashboard", children: ['
assert s.count(key)==1
s=s.replace(key,key+'o.jsx(DpOutlookHome,{docs,onOpen}),')
# Local expansion, filtering and checkboxes only edit the in-memory draft.
# The update check still runs at open, refresh and save.
key='const bypass = "[data-dp-filing-view],'
assert s.count(key)==1
s=s.replace(key,'const bypass = "#dp-outlook .ol-form,#dp-outlook .ol-tabs,#dp-outlook .ol-log,#dp-outlook .ol-find,#dp-outlook .ol-tree,#dp-outlook [data-only],#dp-outlook [data-close],[data-dp-filing-view],')
s+='\n'+(here/'picker.js').read_text(encoding='utf8')+'\n'+(here/'planning.js').read_text(encoding='utf8')+'\n'
s+='const dpOutlookCss=document.createElement("style");dpOutlookCss.textContent='+json.dumps((here/'picker.css').read_text(encoding='utf8'))+';document.head.appendChild(dpOutlookCss);\n'
(here/'interface.mjs').write_bytes(s.encode('utf8'))
print(hashlib.sha256(s.encode('utf8')).hexdigest())
