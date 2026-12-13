"use strict";
const fs=require("node:fs"),assert=require("node:assert/strict"),vm=require("node:vm");
const js=fs.readFileSync(process.argv[2],"utf8");
function section(start, end, text=js) {
  const left=text.indexOf(start),right=text.indexOf(end,left+start.length);
  assert(left>=0&&right>left,start);
  return text.slice(left,right);
}
const noop=()=>{}, original={id:81,original_filename:"Essai.pdf",status:"TO_VALIDATE",
  proposed_path:"Factures/Essai/2026", proposed_filename:"Essai 81.pdf", legal_entity_id:1, creditor_id:2, invoice_date:"2026-12-14",
  currency:"CHF",amount_minor:1200,confidence:{archive_duplicate:{detail:JSON.stringify({matches:[],verification_complete:true,scan_complete:false})}}};
const filed={...original,status:"FILED",integrity_verified:true,final_path:original.proposed_path+"/"+original.proposed_filename};
const pending={...original,confidence:{archive_duplicate:{detail:JSON.stringify({matches:[],verification_complete:false,targeted_message:"Une copie possible reste à vérifier."})}}};
let commits=0,reads=0,opened=null,online=true,current=original,reply=filed,conflict=false;
const ctx=vm.createContext({
  docPilotContext:{message:err=>err.message,bind:err=>err}, docPilotWorkflowLog:noop, doc:original,
  setBusy:noop,setErrors:noop,setError:noop,setDone:noop,onOpen:id=>{opened=id},onChanged:async()=>{}, busy:null,
  F:{document:async()=>{reads++;return current},validate:async id=>{commits++;assert.equal(id,81);
    if(conflict)throw Object.assign(Error("conflit"),{status:409,detail:{code:"file_exists"}});return reply},
    correct:async(id,fields)=>({...original,proposed_path:fields.proposed_path||original.proposed_path})},
  dpConnection:async()=>({configured:true,interrupted:!online}),
  archiveDocumentInfo:()=>({document_type:"invoice"}),archiveMonetary:()=>true,
  dpDraft:()=>null,dpRemove:noop, dpSnapshot:d=>JSON.stringify([d.id,d.proposed_path,d.amount_minor]),
  docPilotFetch:async(url,options)=>{assert.match(url,/quick-filing$/);assert.equal(options.method,"POST");commits++;return {ok:true}},
  pilotApiJson:async()=>reply, simulation:false,ready:true, proposal:{expected:{}},path:original.proposed_path,
  setPickerOpen:noop,saveArchiveDocumentType:async()=>{},n:noop,i:noop,me:noop,qs:noop,Mt:noop,Ml:noop,we:noop,
  setPreparedDestination:noop,filingBlockers:[],Tn:false,l:original,filingVisiblePath:original.proposed_path,
  filingOverride:original.proposed_path,Ak:"invoice",As:"",h:"1",p:"2",w:original.invoice_date,T:"2026",c:"12",j:"",_:"CHF",y:false
});

vm.runInContext([
  section("const dpFilingFlow =", "// One view of the active operation."),
  section("function archiveDuplicateInfo(", "function archiveWaitingForDrive("),
  section("function dpOriginal(", "function dpHandled("),
  section("function filingArchiveCheckPending(", "function detailFilingSameProposal("),
  section("async function dpCheck(", "function DpLocalStatus("),
  section("function quickFilingReady(","function QuickFiling("),
  section(" async function confirm(doc){"," if(!pending.length&&!done)"),
  section(" async function confirm(){",' return o.jsxs("div",{className:"pilot-inline-destination"',js.slice(js.indexOf("function InlineDestination("))).replace("function confirm()","function inline()"),
  "const Ol="+section("Ol=async E=>{","if(!l)return o.jsxs",js.slice(js.indexOf("function kp("))).slice(3),
  "function startDetailFlow(){return dpFilingFlow.begin(l,{open:onOpen,inspect:()=>onOpen(l.id)})}",
  "this.detail=Ol;this.flow=dpFilingFlow;"
].join("\n"),ctx);
assert(js.includes("o.jsx(FilingProgressDialog,{})"));
assert(js.includes("flow?.preview(imported"));
assert(js.includes("data-dp-filing-view"));
assert.equal((js.match(/F\.validate\(/g)||[]).length,2,"No new automatic filing requests");
const flow=ctx.flow, state=flow.get, transitions=[];
const off=flow.subscribe(value=>{if(value)transitions.push([value.step,value.state])});
(async()=>{
  await ctx.confirm(original);
  assert.equal(commits,1);assert.equal(state().state,"done");assert.equal(state().path,filed.final_path);
  assert.deepEqual([...new Set(transitions.map(a=>a[0]))],[0,1,2,3,4]);
  flow.close();assert.equal(state(),null);
  await ctx.detail();assert.equal(commits,2);assert.equal(state().state,"done");
  await ctx.inline();assert.equal(commits,3);assert.equal(state().state,"done");
  online=false;
  await ctx.confirm(original);assert.equal(state().step,2);assert.equal(state().state,"blocked");
  flow.act();flow.act();assert.equal(opened,81);assert.equal(commits,3);
  online=true;current=pending;
  await ctx.confirm(original);assert.equal(state().step,3);assert.equal(state().state,"blocked");
  current={...original,status:"DUPLICATE",error_message:"Doublon du document #31"};
  await ctx.confirm(original);assert.equal(state().step,3);flow.act();assert.equal(opened,31);
  current={...original,amount_minor:4400};
  await ctx.confirm(original);assert.equal(state().step,1);assert.equal(commits,3);
  current=original;conflict=true;
  await ctx.confirm(original);assert.equal(state().step,4);assert.equal(state().state,"blocked");assert.match(state().reason,/nom/);
  conflict=false;reply={...filed,dry_run:true};
  await ctx.inline();assert.equal(state().state,"simulation");
  reply={...filed,integrity_verified:false};await ctx.confirm(original);
  assert.equal(state().state,"blocked","Never claim success without integrity confirmation");
  reply=filed;
  const call=ctx.confirm(original),before=commits;
  flow.minimize();assert.equal(state().minimized,true);
  await ctx.confirm(original);assert(!state().minimized);await call;assert.equal(commits,before+1);
  assert.equal(state().state,"done");
  const temp=flow.begin(original);
  temp.preview({...original,amount_minor:null},ctx.onOpen);
  assert.equal(state().step,1);assert.match(state().reason,/montant/);
  flow.close();temp.finish(filed);assert.equal(state(),null);
  const check=flow.begin({original_filename:"Temp.pdf"});
  check.preview(original,ctx.onOpen);assert.equal(state().state,"review");assert.equal(state().id,81);
  const writes=commits;
  flow.act();assert.equal(state(),null);assert.equal(writes,commits);
  const timed=flow.begin(original,{result:()=>ctx.onOpen(81)});
  timed.at(4);timed.fail(Error("Connexion interrompue"));assert.match(state().reason,/pas confirmé/);
  flow.act();assert.equal(writes,commits);
  off();
  console.log("PASS: import, three filing paths, five steps, blocked checks, network, conflict, duplicate, simulation and single submission.",reads,"reads");
})().catch(e=>{console.error(e);process.exitCode=1});
