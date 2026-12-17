function dpFindNorm(s){
 return dpText(s).replace(/(\d)[.](?=\d{3},\d{1,2}(?:\D|$))/g,"$1").replace(/œ/g,"oe").replace(/æ/g,"ae").replace(/(\d)[,](?=\d)/g,"$1.").replace(/(\d)[\s\u202f](?=\d{3}(?:\D|$))/g,"$1").replace(/\s+/g," ");
}
function dpFindDate(s){
 const t=String(s||"").slice(0,10).split("-");
 return t.length===3?t.reverse().join("."):"";
}
function dpFindMoney(doc){
 if(doc.amount_minor==null||!Number.isFinite(Number(doc.amount_minor)))return "";
 return (Number(doc.amount_minor)/100).toFixed(2).replace(/\B(?=(\d{3})+\.)/g,"'");
}
function dpFindStatus(doc){
 if(["FILED","STORED"].includes(doc.status))return "Classé";
 if(doc.status==="VALIDATED")return "Validé";
 if(doc.status==="ERROR")return "Erreur";
 if(doc.status==="DUPLICATE"||archiveDuplicateConfirmed(doc))return "Doublon";
 if(isTreated(doc))return "Traité";
 return doc.status==="TO_VALIDATE"?"À vérifier":"En cours";
}
function dpFindIndex(d){
 const date=dpFindDate(d.invoice_date),ref=dpFindNorm(d.invoice_number),supplier=dpFindNorm(d.legal_entity_name);
 const value=dpFindMoney(d),short=date.replace(/\.(\d{2})(\d{2})$/,".$2");
 const dates=[date,short,d.invoice_date].filter(Boolean).map(v=>String(v).replace(/[.-]/g,"/"));
 const text=[d.original_filename,d.proposed_filename,d.final_filename,d.final_path,d.proposed_path,
    d.creditor_name,supplier,ref,ref.replace(/[^a-z0-9]/g,""),d.invoice_date,date,short,...dates,
    d.currency,value,dpFindStatus(d),"#"+d.id].filter(Boolean).map(dpFindNorm).join(" ");
 return {d,text,ref,supplier,value:dpFindNorm(value)};
}
function dpFindRank(row,q){
 if(!q)return 1;
 if(!q.split(" ").every(w=>row.text.includes(w)))return 0;
 if(row.ref===q||"#"+row.d.id===q)return 10;
 if(row.supplier===q||row.value===q)return 9;
 if(row.ref.startsWith(q)||row.supplier.startsWith(q))return 6;
 if(row.supplier.includes(q)||row.text.includes(q))return 4;
 return 1;
}
function dpMatches(doc,query,company){
 if(company&&doc.creditor_name!==company)return false;
 const q=dpFindNorm(query);
 return !q||dpFindRank(dpFindIndex(doc),q)>0;
}
function DpFinder({docs,search,onSearch,companyFilter,setCompanyFilter,companyNames,go,openDoc}){
 const [open,setOpen]=N.useState(false),[index,setIndex]=N.useState(-1);
 const root=N.useRef(null),input=N.useRef(null);
 const normalized=dpFindNorm(search);
 const all=N.useMemo(()=>docs.filter(d=>!["DELETED","REJECTED"].includes(d.status)).map(dpFindIndex),[docs]);
 const hits=N.useMemo(()=>all.filter(r=>!companyFilter||r.d.creditor_name===companyFilter)
    .map(r=>({d:r.d,rank:dpFindRank(r,normalized)})).filter(r=>r.rank)
    .sort((a,b)=>b.rank-a.rank||String(b.d.received_at||"").localeCompare(String(a.d.received_at||""))||b.d.id-a.d.id)
    .map(r=>r.d),[all,companyFilter,normalized]);
 const rows=hits.slice(0,normalized?7:5);
 const active=rows[index];
 const close=()=>{setOpen(false);setIndex(-1)};
 N.useEffect(()=>{
   const away=e=>{if(!root.current?.contains(e.target))close()};
   document.addEventListener("pointerdown",away,true);
   document.addEventListener("focusin",away,true);
   return ()=>{document.removeEventListener("pointerdown",away,true);document.removeEventListener("focusin",away,true)};
 },[]);
 N.useEffect(()=>{setIndex(-1);root.current?.querySelector(".dp-results")?.scrollTo(0,0)},[normalized,companyFilter]);
 N.useEffect(()=>{if(open&&active)document.getElementById("dp-hit-"+active.id)?.scrollIntoView({block:"nearest"})},[index,open,active?.id]);
 function select(d){
   close();input.current?.blur();openDoc(d.id);
 }
 function seeAll(){
   close();input.current?.blur();go("documents",undefined,"all",true);
 }
 function keydown(e){
   if(e.nativeEvent.isComposing)return;
   if(e.key==="Escape"){
     e.preventDefault();e.stopPropagation();
     if(search){onSearch("");setIndex(-1)}
     else {close();input.current?.blur()}
   }else if(e.key==="ArrowDown"||e.key==="ArrowUp"){
     e.preventDefault();setOpen(true);
     if(rows.length)setIndex(e.key==="ArrowDown"?(index+1)%rows.length:index<=0?rows.length-1:index-1);
   }else if(e.key==="Enter"){
     e.preventDefault();
     if(open&&active)select(active);
     else if(normalized&&hits.length===1)select(hits[0]);
     else if(hits.length)seeAll();else setOpen(true);
   }
 }
 const h=N.createElement;
 function hit(d,i){
   const label=d.legal_entity_name||d.final_filename||d.proposed_filename||d.original_filename||"Document "+d.id;
   const status=dpFindStatus(d),value=dpFindMoney(d);
   const more=[d.invoice_number?"N° "+d.invoice_number:"",dpFindDate(d.invoice_date)||dpFindDate(d.received_at),d.creditor_name].filter(Boolean).join(" · ");
   return h("button",{key:d.id,id:"dp-hit-"+d.id,role:"option",type:"button",tabIndex:-1,
    className:"dp-hit","aria-selected":index===i,onClick:()=>select(d)},
    h("span",{className:"dp-sheet","aria-hidden":true},h(WineIcon,{name:"documents"})),
    h("span",{className:"dp-info"},h("strong",null,label),h("small",null,more||d.original_filename)),
    h("span",{className:"dp-price"},value&&h("strong",null,[d.currency,value].filter(Boolean).join(" ")),
     h("small",{"data-state":d.status},status)));
 }
 const count=hits.length+" résultat"+(hits.length>1?"s":"");
 return h("div",{id:"dp-finder",ref:root,role:"search"},
  h("div",{className:"dp-input"},h(WineIcon,{name:"search"}),
    h("input",{id:"wine-search",ref:input,type:"search",role:"combobox",autoComplete:"off",spellCheck:false,
      value:search,placeholder:"Rechercher un document…","aria-label":"Rechercher un document","aria-autocomplete":"list",
      "aria-expanded":open,"aria-controls":open?"dp-search-results":undefined,
      "aria-activedescendant":open&&active?"dp-hit-"+active.id:undefined,
      onFocus:()=>setOpen(true),onClick:()=>setOpen(true),onKeyDown:keydown,
      onChange:e=>{onSearch(e.target.value);setOpen(true);setIndex(-1)}}),
    companyFilter&&h("button",{type:"button",className:"dp-filter-tag",title:"Retirer le filtre "+companyFilter,onClick:()=>{setCompanyFilter("");input.current?.focus()}},companyFilter+"  ×"),
    search?h("button",{type:"button",className:"dp-clear","aria-label":"Effacer la recherche",onClick:()=>{onSearch("");input.current?.focus();setOpen(true)}},"×"):h("kbd",null,"Ctrl K")),
  open&&h("div",{className:"dp-flyout",onKeyDown:e=>{if(e.key==="Escape"){close();input.current?.blur()}}},
    h("div",{className:"dp-narrow"},h("b",{role:"status"},normalized?count:"Documents récents"),
      h("select",{"aria-label":"Filtrer par société",value:companyFilter,onChange:e=>{setCompanyFilter(e.target.value);input.current?.focus()}},
        h("option",{value:""},"Toutes les sociétés"),...companyNames.map(c=>h("option",{key:c,value:c},c)))),
    h("div",{id:"dp-search-results",role:"listbox","aria-label":"Documents trouvés",className:"dp-results"},...rows.map(hit)),
    !hits.length&&h("div",{className:"dp-nohits"},h("strong",null,"Aucun document trouvé"),
      h("span",null,companyFilter?"Essayez toutes les sociétés ou modifiez la recherche.":"Essayez un nom de fournisseur, un numéro ou un montant.")),
    hits.length>0&&h("button",{type:"button",className:"dp-all",onClick:seeAll},
       h("span",null,normalized?(hits.length===1?"Voir dans les documents":"Voir les "+count):"Tous les documents"),h("span",{"aria-hidden":true},"→")),
    h("div",{className:"dp-hints"},normalized?"↑ ↓  Parcourir     ·     Entrée  Ouvrir     ·     Échap  Effacer":"Fournisseur, numéro, date ou montant")
  ));
}
