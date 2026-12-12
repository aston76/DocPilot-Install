'use strict';
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
let src=fs.readFileSync(0,'utf8').replaceAll('\r\n','\n');
function edit(a,b){
 assert.equal(src.split(a).length,2,'Unexpected count for '+a);
 src=src.replace(a,()=>b);
}
function span(a,b,fn){
 const from=src.indexOf(a), to=src.indexOf(b,from+1);
 assert(from>=0&&to>from,a);
 src=src.slice(0,from)+fn(src.slice(from,to))+src.slice(to);
}
function read(name){return fs.readFileSync(path.join(__dirname,name),'utf8').replaceAll('\r\n','\n')}
const style='const dpStyle=document.createElement("style");dpStyle.textContent='+JSON.stringify(read('interface.css'))+';document.head.appendChild(dpStyle);\n';
edit('function dpDraftKey(',style+read('interface.js')+'\nfunction dpDraftKey(');
span(' return o.jsxs("section",{className:"dp-local",','function DpDraftButtons(',()=>
 ' const rescan=async()=>{setBusy(true);try{await V("/api/v1/archive/sha256/scan",{method:"POST"});await load()}catch{setError("Échec du contrôle. Vérifiez le dossier puis réessayez.")}finally{setBusy(false)}};\n'+
 ' return o.jsx(DpStatusBar,{heading,blocked,total,confirmed,offline,complete,error,status,busy,load,rescan,button,onOpen,drafts,moved,pending});\n}\n');
edit('const navigate=(page,section,filter)=>{t(page);d(null);',
 'const [companyFilter,setCompanyFilter]=N.useState("");const navigate=(page,section,filter,preserve=false)=>{if(!preserve){setCompanyFilter("");ee("")}t(page);d(null);');
edit('o.jsxs(WineShell,{page:e,','o.jsxs(WineShell,{companyFilter,setCompanyFilter,page:e,');
edit('export function WineShell({ page,','export function WineShell({ companyFilter,setCompanyFilter,page,');
edit('const go = (p, s, f) => {\n    navigate(p, s, f);','const go = (p, s, f, preserve=false) => {\n    navigate(p, s, f, preserve);');
src=src.replaceAll('go("documents", void 0, "all");','go("documents", void 0, "all", true);');
edit('value: companyNames.includes(search) ? search : "", onChange: (e) => {\n          onSearch(e.target.value);','value: companyFilter, onChange: (e) => {\n          setCompanyFilter(e.target.value);onSearch("");');
edit('function SimpleWorkspace({page,docs,','function SimpleWorkspace({companyFilter,setCompanyFilter,navigate,page,docs,');
edit('o.jsx(SimpleWorkspace,{page:', 'o.jsx(SimpleWorkspace,{companyFilter,setCompanyFilter,navigate,page:');
edit('children:[o.jsx(WorkspaceGate,{}),o.jsx(DpLocalStatus,{docs,onOpen}),','children:[o.jsx(WorkspaceGate,{}),o.jsx(DpLocalStatus,{docs,onOpen}),o.jsx(DpAiReminder,{navigate}),companyFilter&&o.jsx("button",{type:"button",className:"pilot-secondary",onClick:()=>setCompanyFilter(""),children:"Toutes les sociétés · retirer le filtre "+companyFilter+" ×"}),');
edit('className: "wine-dashboard", children: [o.jsx(DpLocalStatus,{docs,onOpen}),','className: "wine-dashboard", children: [o.jsx(DpLocalStatus,{docs,onOpen}),o.jsx(DpAiReminder,{navigate}),');
edit('return [doc.original_filename,doc.proposed_filename,doc.final_filename,doc.final_path,doc.creditor_name,doc.legal_entity_name].join(" ").toLowerCase().includes(search.toLowerCase());','return dpMatches(doc,search,companyFilter);');
edit('children: "\\u2318 K"','children: "Ctrl K"');
edit('id: "wine-search", value: search,','id: "wine-search",type:"search",onKeyDown:event=>{if(event.key==="Escape")onSearch("")}, value: search,');
edit('storage?.ready ? "Dossier v\\xE9rifi\\xE9"', 'storage?.ready ? "Dossier accessible"');
edit('Dossier vérifié · ','Dossier accessible sur ce poste · ');
edit('Vérifier les doublons sur le serveur','Vérifier les doublons dans l’archive');
edit('Pour utiliser ce dossier, montez ce partage sur le Mac et sélectionnez-le dans « Ce poste ».','Connectez ce partage dans l’Explorateur Windows, puis sélectionnez-le dans « Ce poste ».');
edit('Ex. Mac du bureau','Ex. PC du bureau');
edit('/Volumes/NAS/Factures','Z:\\\\Factures');

// Keep the existing internal identifiers and stored templates. Only the visible labels change.
edit('nav("settings", "Soci\\xE9t\\xE9s", "settings", "entities"),','nav("settings", "Sociétés", "settings", "creditors"),');
edit('nav("settings", "Fournisseurs", "settings", "creditors"),','nav("settings", "Fournisseurs", "settings", "entities"),');
edit('entities:"Sociétés",creditors:"Fournisseurs"','entities:"Fournisseurs",creditors:"Sociétés"');
edit('["entities","Sociétés"],["creditors","Fournisseurs"]','["creditors","Sociétés"],["entities","Fournisseurs"]');
src=src.replaceAll('docs.map((d) => d.legal_entity_name','docs.map((d) => d.creditor_name')
 .replaceAll('docs.filter((d) => (d.legal_entity_name','docs.filter((d) => (d.creditor_name');
edit('!company || d.legal_entity_name === company','!company || d.creditor_name === company');
edit('children: d.creditor_name ||','children: d.__issuer ||');
edit('children: d.legal_entity_name ||','children: d.creditor_name ||');
edit('children: d.__issuer ||','children: d.legal_entity_name ||');
edit('Société : "+(doc.legal_entity_name','Fournisseur : "+(doc.legal_entity_name');
edit('Choisissez la société créancière.','Choisissez la société destinataire.');
edit('Créancier inconnu','Société non définie');
edit('Créancier à définir','Société à définir');
edit('children:["Créancier",','children:["Société destinataire",');
edit('Choisir le créancier','Choisir la société');
span('!p&&o.jsx("small",{children:"Choisir ', '})]}),o.jsxs("label"', ()=>'!p&&o.jsx("small",{children:"Sélectionnez la société qui reçoit la facture."');
edit('R\\xE9cup\\xE9rer les soci\\xE9t\\xE9s des dossiers','Récupérer les fournisseurs des dossiers');
edit('entity_created: "Soci\\xE9t\\xE9 cr\\xE9\\xE9e", creditor_created: "Fournisseur cr\\xE9\\xE9"', 'entity_created: "Fournisseur créé", creditor_created: "Société créée"');
for(const [oldName,newName] of [['Fournisseur créée','Fournisseur créé'],['Créancier créé','Société créée'],['Fournisseur désactivée','Fournisseur désactivé'],['Créancier désactivé','Société désactivée'],['Fournisseur réactivée','Fournisseur réactivé'],['Créancier réactivé','Société réactivée']])edit(oldName,newName);
span('}const ya=[',',_p={',part=>part.replaceAll('Créancier','Société').replaceAll('créancier','société'));
edit('_p={creditor:"Fournisseur"','_p={creditor:"Société"');
const hook='const [query,setQuery]=N.useState("");';
edit('function Np(){','function Np(){'+hook);
edit('function Cp(){','function Cp(){'+hook);
const directory=label=>'o.jsx(DpDirectorySearch,{query,setQuery,items:e,label:"'+label+'"}),';
edit('o.jsx("div",{className:"page-header",children:o.jsx("h2",{children:"Fournisseurs"})}),',directory("Rechercher une société"));
edit('o.jsx("div",{className:"page-header",children:o.jsx("h2",{children:"Sociétés"})}),','');
edit('o.jsx("p",{className:"hint",children:e.length+" société(s) enregistrée(s) · entrées désactivées incluses"}),',directory("Rechercher un fournisseur"));
span('function Np(){','function Cp(){',part=>part.replace('Fournisseur créé :','Société créée ·')
 .replace('e.map(x=>{var T;', 'dpDirectoryFilter(e,query).map(x=>{var T;')
 .replace("Aucun fournisseur — ajoutez les fournisseurs pour activer la reconnaissance automatique.","Aucune société enregistrée.")
 .replace('Nouveau fournisseur','Nouvelle société').replace('DFF-Douanes TVA','Nom de la société')
 .replace("aucun fournisseur n'est codé en dur.","vérifiez les sociétés proposées dans la fiche de classement."));
span('function Cp(){','function Ep(){',part=>part.replace('e.map(g=>{var w;', 'dpDirectoryFilter(e,query).map(g=>{var w;')
 .replace('Nouvelle société','Nouveau fournisseur').replace('Nom du société','Nom du fournisseur').replace('la société est détectée','le fournisseur est détecté'));
assert.equal(src.split('dpDirectoryFilter(e,query).map').length,3);
edit('placeholder: "Rechercher un document, un fournisseur\\u2026"', 'placeholder: "Document, fournisseur, montant…"');
edit('wine-eyebrow", children: "VOTRE ESPACE DOCUMENTAIRE"','wine-eyebrow", children: "TABLEAU DE BORD"');
edit('wineIdentity() ? " " + wineIdentity() : "",\n        ","','wineIdentity() ? " " + wineIdentity() : ""');
edit('children: "Vos factures, au bon endroit."','children: "Importez une facture ou reprenez une vérification."');
process.stdout.write(src);
