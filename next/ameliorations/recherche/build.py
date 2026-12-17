from pathlib import Path
import hashlib,json
here=Path(__file__).resolve().parent
source=(here.parent/'horaires/interface.mjs').read_bytes()
assert hashlib.sha256(source).hexdigest()=='06e646d840baa3b1d88e5df4d7b62b329783097a65a7d98154ea9f7832ace313'
s=source.decode()
def sub(a,b):
    global s
    assert s.count(a)==1,a[:60]
    s=s.replace(a,b)
def between(start,stop,new):
    i=s.index(start)
    j=s.index(stop,i)
    sub(s[i:j],new)
between('function dpMatches(doc,query,company){','function dpDirectoryFilter(', (here/'search.js').read_text('utf8')+'\n')
between('o.jsxs("form", { className: "wine-search",','o.jsxs("button", { className: "wine-notifications"', '''o.jsx(DpFinder,{docs,search,onSearch,companyFilter,setCompanyFilter,companyNames,go,openDoc:onOutlookDoc}),
        ''')
sub('o.jsx("input",{className:"pilot-search",value:search,onChange:event=>onSearch(event.target.value),placeholder:"Rechercher…","aria-label":"Rechercher un document"})',
    '''search.trim()&&o.jsx("button",{className:"dp-query-summary",onClick:()=>onSearch(""),title:"Effacer la recherche",children:filtered.length+" résultat"+(filtered.length>1?"s":"")+" pour « "+search+" »  ×"})''')
sub('[C.original_filename,C.proposed_filename,C.creditor_name,C.legal_entity_name].join(" ").toLowerCase().includes(I.toLowerCase())','dpMatches(C,I,"")')
sub('const bypass = "#dp-outlook','const bypass = "#dp-finder .dp-input,#dp-finder .dp-narrow,#dp-finder .dp-clear,#dp-outlook')
sub('document.getElementById("wine-search")?.focus();','const field=document.getElementById("wine-search");field?.focus();field?.select();')
between('o.jsxs("section", { className: "wine-hero",','o.jsxs("section", { className: "wine-stats",','''o.jsx("h1",{className:"dp-board-title",children:"Tableau de bord"}),
    ''')
sub('  if(isTreated(doc))return false;\n  if((review||filter===','  if(isTreated(doc)&&!(!review&&filter==="all"&&search.trim()))return false;\n  if((review||filter===')
sub('className: "wine-dashboard", children: [o.jsx(DpOutlookHome,','className: "wine-dashboard", children: [o.jsx("h1",{className:"dp-board-title",children:"Tableau de bord"}),o.jsx(DpOutlookHome,')
sub('o.jsx(DpAiReminder,{navigate}),\n    /* @__PURE__ */ o.jsx("h1",{className:"dp-board-title",children:"Tableau de bord"}),','o.jsx(DpAiReminder,{navigate}),')
s+='\n{const el=document.createElement("style");el.textContent='+json.dumps((here/'search.css').read_text('utf8'))+';document.head.appendChild(el);}\n'
(here/'interface.mjs').write_bytes(s.encode())
print(hashlib.sha256(s.encode()).hexdigest())
