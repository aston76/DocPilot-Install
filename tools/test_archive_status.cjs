"use strict";
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const source = fs.readFileSync(process.argv[2], "utf8");
function section(start, end) {
  const i = source.indexOf(start), j = source.indexOf(end, i + start.length);
  assert(i >= 0 && j > i, "Missing section " + start);
  return source.slice(i, j);
}
const jsx = (type, props) => ({type, props});
const context = vm.createContext({
  o: {jsx, jsxs:jsx},
  docPilotContext: {
    action: (category, state, scope) => jsx("help", {category, scope}),
    bind: () => {}, from: () => null, message: error => error.message,
  },
  docPilotSupport: {archive: () => {}}, observe: (channel, message) => observations.push(message),
});
vm.runInContext([
  section("function archiveDuplicateInfo(", "function quickFilingReady("),
  section("function filingArchiveCheckPending(", "function detailFilingSameProposal("),
  section("function DpStatusBar(", "function dpDraftKey("),
  section("function DpLocalStatus(", "function DpDraftButtons("),
  section("function archive(state) {", "function workflow(event, data)"),
].join("\n"), context);

const observations = [];
const pending = {
  scan_errors:17, scan_online_pending:17, phase:"partial", running:false, last_scan:"first",
  scan_error_examples:Array.from({length:17}, (_,i)=>"Fictif-" + i + ".pdf en attente"),
  scan_message:"17 fichiers en attente. DocPilot réessaiera automatiquement. Vérifiez Synology Drive Client.",
};
const mixed = {...pending, scan_online_pending:16, scan_error_examples:["Test.pdf [WinError 5] Accès refusé"]};
const manual = {...pending, scan_online_manual:1, scan_message:"1 fichier volumineux. Reconnectez le réseau de l’entreprise."};
const done = {scan_errors:0, scan_online_pending:0, scan_online_recovered:17,
  verification_complete:true, last_scan:"last", scan_message:"Archive vérifiée. 17 fichiers récupérés automatiquement."};
const details = state => context.ArchiveVerificationErrors({state});
const text = node => JSON.stringify(node);
const wait = details(pending);
assert.doesNotMatch(text(wait), /"alert"|épinglez/i);
const disclosure = wait.props.children.find(child=>child.type==="details");
assert(!disclosure.props.open, "File names remain collapsed");
assert.match(text(disclosure), /17 sur 17/);
assert.match(text(disclosure), /archive\.log/);
assert.match(text(disclosure), /"help"/);
assert.match(text(details(mixed)), /1 erreur de lecture/);
assert.match(text(details(mixed)), /droits de lecture/);
assert.match(text(details({...pending, scan_online_pending:undefined})), /"alert"/);
assert.equal(details(done), null);
assert.equal(details({...pending,running:true}), null);
assert.match(context.archiveProgressText(done), /17 fichiers récupérés/);
context.archive(pending);
assert.equal(observations.at(-1), null, "Drive waiting alone must not trigger a support incident");
context.archive(manual);
assert.equal(observations.at(-1).code, "archive_incomplete");
assert.match(text(details(manual)), /votre intervention/);
assert.doesNotMatch(context.archiveProgressText(manual), /automatique/);
context.archive(mixed);
assert.equal(observations.at(-1).code, "archive_incomplete");
assert(!text(observations).includes("Test.pdf"));

const notice = evidence => context.ArchiveDuplicateNotice({doc:{
  id:1, status:"TO_VALIDATE",
  confidence:{archive_duplicate:{detail:JSON.stringify({scan_complete:false,matches:[],...evidence})}}
}, onArchiveChecked:()=>{}});
const verified = notice({verification_complete:true});
assert.equal(verified.props.role, "status");
assert.doesNotMatch(verified.props.className, /archive-duplicate/);
assert.match(text(verified), /ne bloque pas/);
const possible = notice({verification_complete:false,targeted_message:"Copie possible en attente."});
assert.equal(possible.props.role, "alert");
assert.match(text(possible), /Copie possible en attente/);
assert.doesNotMatch(text(possible), /ne bloque pas/);
const duplicate = notice({verification_complete:true,matches:["Test.pdf"]});
assert.equal(duplicate.props.role, "alert");
assert.match(text(duplicate), /Classement bloqué/);

context.dpMoved = ()=>null;
function heading(archive, interrupted=false){
  const status = {archive, remote:{configured:true,interrupted}};
  context.N = {useState: v=>[v === null ? status : v, ()=>{}], useRef: v=>({current:v}), useEffect:()=>{}};
  return context.DpLocalStatus({docs:[]}).props.heading;
}
assert.match(heading(pending), /attente de Synology Drive/);
assert.match(heading(manual), /Détails et contrôles/);
assert.match(heading(mixed), /incomplet/);
assert.match(heading(pending,true), /hors connexion/);
assert.match(heading(done), /vérifiée/);

// Exercise both the automatic action gate and the user-opened update dialog.
const updateCtx=vm.createContext({
  o:{jsx,jsxs:jsx}, document:{body:{}}, Ie:{createPortal:node=>node},
  docPilotContext:context.docPilotContext,
});
vm.runInContext([
  section("function updateProgressText(", "function showMandatory("),
  section("function AppUpdateButton(", "async function pilotApiJson("),
].join("\n"), updateCtx);
const updateText=(phase, message)=>updateCtx.updateProgressText({status:"installing",phase,message},true);
assert.match(updateText("waiting"), /traitement/);
assert.match(updateText("verifying"), /Vérification des fichiers/);
assert.match(updateText("installing"), /Installation automatique/);
assert.match(updateText("retry"), /réessayer automatiquement/);
assert.match(updateText("reconnecting"), /Reconnexion/);
assert.match(updateText("downloading","DocPilot télécharge le paquet complet…"), /paquet complet/);
assert.match(updateCtx.updateProgressText({status:"error",message:"Préparation impossible. Vérifiez l’espace libre."}), /espace libre/);
assert.doesNotMatch(updateText("complete","Cliquer sur OK"), /OK/);
function renderUpdate(state, automatic=false) {
  let step=0;
  const inputs=[{current:"v0.1.0-beta.38",latest:"v0.1.0-beta.39",...state},true,""];
  updateCtx.N={useState:()=>[inputs[step++],()=>{}], useRef:v=>({current:v}), useEffect:()=>{}};
  updateCtx.docPilotActionGate={updateProgressText:updateCtx.updateProgressText,updating:()=>automatic};
  return text(updateCtx.AppUpdateButton());
}
const verifying=renderUpdate({status:"installing",phase:"verifying",percent:60});
assert.match(verifying, /Vérification des fichiers/);
assert.match(verifying, /60 %/);
assert.doesNotMatch(verifying, /Installer la mise à jour/);
assert.doesNotMatch(renderUpdate({status:"installing"},true), /"dialog"/);
assert.doesNotMatch(renderUpdate({status:"complete",message:"Appuyez sur OK"}), /OK/);
assert.match(renderUpdate({status:"current",verification_status:"error",check_error:"HTTP 500"}), /updater\.log/);
assert.match(renderUpdate({status:"available",available:true}), /Installer la mise à jour/);
assert.doesNotMatch(renderUpdate({status:"available",available:true,latest:"v0.1.0-beta.37"}), /Installer la mise à jour|Une nouvelle version est disponible/);

const hydration={running:true, processed_files:8, total_files:25, percent:null, scan_message:"Récupération des fichiers en ligne…"};
context.N={useState:v=>[v===null?hydration:v,()=>{}],useRef:v=>({current:v}),useEffect:()=>{}};
const activeScan=text(context.ArchiveScanControl({onChanged:()=>{}}));
assert.match(activeScan, /Récupération des fichiers/);
assert.doesNotMatch(activeScan, /null %/);
assert.match(text(context.DocumentArchiveScan({docId:1,onChecked:()=>{}})), /Récupération des fichiers/);


// Click the recovery actions in the actual bundle. No callback may file a document.
function button(node, title) {
  if (Array.isArray(node)) return node.map(child=>button(child,title)).find(Boolean);
  if (!node || typeof node!=="object") return;
  if (node.type==="button" && node.props.children===title) return node.props;
  return button(node.props?.children,title);
}
function click(node,title,event) {
  const item=button(node,title);
  assert(item,title);
  assert(!item.disabled,title+" must be enabled");
  return item.onClick(event);
}
vm.runInContext([
  section("function quickFilingReady(", "async function docPilotFetch("),
  section("function inlineFilingMissingFields(", "function docPilotFolderPath("),
  section("function dpOriginal(", "function dpHandled("),
  section("async function recheckFilingArchive(", 'return o.jsxs("div",{className:"pilot-detail",children:[o.jsxs("div",{className:"pilot-detail-head"'),
].join("\n"),context);
const invoice={
  id:57,status:"TO_VALIDATE",legal_entity_id:1,creditor_id:2,invoice_date:"2026-12-14",
  amount_minor:4400,currency:"CHF",proposed_filename:"Fictive.pdf",proposed_path:"Factures/Test",
  confidence:{archive_duplicate:{detail:JSON.stringify({verification_complete:true,scan_complete:false,matches:[]})}},
};
Object.assign(context,{
  archiveMonetary:()=>true, archiveDocumentInfo:()=>({document_type:"invoice"}),
  dpDraft:()=>null, Mc:String, Ic:String, DocDiagnostics(){}, InlineDestination(){}, ProgramTrashButton(){},
  N:{useState:v=>[v,()=>{}],useRef:v=>({current:v}),useEffect:()=>{}},
});
function guide(props) {
  const result=context.FilingNextStep({doc:invoice,remote:{configured:true},reasons:["À compléter."],...props});
  return result.type(result.props);
}
for (const field of ["supplier","company","date","amount","currency"]) {
  assert.equal(source.split('"data-filing-field":"'+field+'"').length,2);
  const section={open:false};
  let focused=false;
  const input={closest:()=>section,focus:()=>{focused=true}};
  const root={querySelector:selector=>selector==='[data-filing-field="'+field+'"]'?input:null};
  click(guide({field}),"Compléter",{currentTarget:{closest:()=>root}});
  assert(focused&&section.open,"Open the form and focus "+field);
}
let opened,chosen=0;
const missing={...invoice,invoice_date:null};
const queue=context.QuickFiling({docs:[missing],onOpen:id=>{opened=id}});
assert.match(text(queue), /À compléter · date de facture/);
assert(!button(queue,"Valider et classer"));
click(queue,"Ouvrir / corriger");
assert.equal(opened,57);
click(context.FilingGuidance({reason:"Aucun dossier proposé.",onFolder:()=>chosen++}),"Choisir le dossier");
assert.equal(chosen,1);
const original=context.ArchiveDuplicateNotice({doc:{...invoice,status:"DUPLICATE",error_message:"Doublon du document #39"},onOpenOriginal:id=>{opened=id}});
click(original,"Ouvrir l’original");
assert.equal(opened,39);
assert.match(text(duplicate), /Voir l’emplacement/);
assert.doesNotMatch(text(duplicate), /SHA-256/);
const locked=guide({remote:{interrupted:true},busy:true,onCheck:()=>assert.fail("busy control")});
assert(button(locked,"Vérifier à nouveau").disabled);
assert.match(text(locked), /hors connexion/);

async function recoverFiling(){
  let online=false, checks=0,read=0, refreshed=null;
  Object.assign(context,{
    l:invoice, filingRechecking:false,Tn:false,setFilingRechecking:()=>{},Mt:message=>assert.equal(message,null),
    setRemoteState:()=>{},dpConnection:async id=>{checks++;assert.equal(id,57);return {configured:true,interrupted:!online}},
    F:{document:async id=>{read++;assert.equal(id,57);return invoice}},
    dpSnapshot:d=>String(d.id),docPilotWorkflowLog:()=>{},i:update=>{refreshed=update(invoice)},
  });
  await click(guide({remote:{interrupted:true},onCheck:context.recheckFilingArchive}),"Vérifier à nouveau");
  assert.equal(checks,1);
  assert.equal(read,0,"No document request while disconnected");
  online=true;
  const waiting={...invoice,confidence:{archive_duplicate:{detail:JSON.stringify({
    matches:[],verification_complete:false,targeted_message:"Une copie possible reste à vérifier. Fichier · Privé.pdf"
  })}}};
  const retry=guide({doc:waiting,onCheck:context.recheckFilingArchive});
  assert.match(retry.props.children[0].props.children,/existe déjà/);
  assert.doesNotMatch(retry.props.children[0].props.children,/Privé/);
  await click(retry,"Vérifier à nouveau");
  assert.equal(checks,2);assert.equal(read,1);
  assert.equal(refreshed.confidence.archive_duplicate,invoice.confidence.archive_duplicate);

  let effect,timer;
  const requests=[];
  context.V=async(url,options)=>{
    requests.push([url,options?.method||"GET"]);
    return options?{...pending,running:true}:pending;
  };
  context.N={useState:v=>[v===null?pending:v,()=>{}],useRef:v=>({current:v}),useEffect:fn=>{effect=fn}};
  context.window={setTimeout:fn=>{timer=fn;return 1},clearTimeout:()=>{timer=null}};
  const panel=context.DocumentArchiveScan({docId:57,onChecked:()=>{}});
  const cleanup=effect();
  await new Promise(resolve=>setImmediate(resolve));
  click(panel,"Reprendre le contrôle");
  click(panel,"Reprendre le contrôle");
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(requests,[["/api/v1/documents/57/archive-verification","GET"],["/api/v1/documents/57/archive-verification","POST"]]);
  cleanup();
  assert.equal(timer,null);
}

async function watch() {
  let effect, timer, checked = 0, id = 0;
  const requests = [], results = [pending, pending, {...pending,last_scan:"second"}, {...pending,running:true}, done];
  context.N = {
    useState: v=>[v,()=>{}], useRef: v=>({current:v}), useEffect: fn=>{effect=fn},
  };
  context.V = async (url,options)=>{
    requests.push([url, options?.method||"GET"]);
    return results.shift();
  };
  context.window = {
    setTimeout:(fn,delay)=>{timer={fn,delay,id:++id};return id},
    clearTimeout:key=>{if(timer?.id===key)timer=null},
  };
  context.DocumentArchiveScan({docId:23, onChecked:()=>{checked++}});
  const dispose = effect();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(timer.delay, 30000);
  await timer.fn();
  assert.equal(checked, 0, "No repeated invoice check when the result has not changed");
  await timer.fn();
  assert.equal(checked, 1, "Refresh the invoice when the background scan changes");
  await timer.fn();
  assert.equal(timer.delay, 2500);
  await timer.fn();
  assert.equal(timer, null);
  assert.equal(checked, 2);
  assert.equal(requests.length, 5);
  assert(requests.every(([url, method])=>method==="GET" && url==="/api/v1/documents/23/archive-verification"));
  dispose();
}
recoverFiling().then(watch).then(()=>console.log("Archive UI passed: 17 Drive items, mixed failures, duplicate blocks, dashboard and automatic refresh."))
  .catch(error=>{console.error(error);process.exitCode=1;});
