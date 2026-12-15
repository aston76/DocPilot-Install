// Run the shipped client code against a fictitious invoice. No network or disk writes.
"use strict";
const fs=require("node:fs"),vm=require("node:vm"),assert=require("node:assert/strict");
const js=fs.readFileSync(process.argv[2],"utf8");
function section(start,end){
  const a=js.indexOf(start),b=js.indexOf(end,a+start.length);
  assert(a>=0 && b>a,start);
  return js.slice(a,b);
}
const invoice={id:44,status:"TO_VALIDATE",original_filename:"Facture fictive.pdf",
  proposed_path:"Factures/Essai",proposed_filename:"Essai.pdf",amount_minor:1200,
  confidence:{archive_duplicate:{detail:JSON.stringify({matches:[],verification_complete:true})}}};
const filed={...invoice,status:"FILED",integrity_verified:true,final_path:"Factures/Essai/Essai.pdf"};
const fallback={configured:true,interrupted:true,local_fallback:true};
let status=fallback,current=invoice;
const ctx=vm.createContext({
  docPilotFetch:async path=>{
    assert.equal(path,"/api/v1/local-filing/status?document_id=44");
    return {ok:true,json:async()=>status};
  },
  F:{document:async()=>current},
  archiveDocumentInfo:()=>({document_type:"invoice"})
});
vm.runInContext([
  section("const dpFilingFlow =", "// One view of the active operation."),
  section("function archiveDuplicateInfo(", "function archiveWaitingForDrive("),
  section("function filingArchiveCheckPending(", "function detailFilingSameProposal("),
  section("function dpDraftKey(", "function DpLocalStatus("),
  section("async function pilotApiJson(", "function InlineDestination("),
  "this.flow=dpFilingFlow;"
].join("\n"),ctx);
const local="Classé localement — synchronisation à vérifier";
const check=async result=>{
  const flow=ctx.flow.begin(invoice);
  await ctx.dpCheck(invoice,true,flow);
  flow.finish(result);
  return ctx.flow.get();
};
(async()=>{
  const response=route=>({json:async()=>({...filed}),headers:{get:key=>key==="X-DocPilot-Route"?route:null}});
  assert.equal((await check(filed)).reason,local);
  assert.equal((await check(await ctx.pilotApiJson(response("direct")))).reason,"Document classé");
  assert.equal((await check({...filed,dry_run:true})).state,"simulation");
  assert.equal((await check({...filed,integrity_verified:false})).state,"blocked");
  assert.equal((await check({...filed,final_path:String.raw`\\ViniServeur\Commun\Essai.pdf`})).reason,"Document classé");
  current={...invoice,confidence:{archive_duplicate:{detail:JSON.stringify({matches:["Essai.pdf"],verification_complete:true})}}};
  await assert.rejects(ctx.dpCheck(invoice,true),/doublon/);
  current=invoice;
  for(status of [{...fallback,local_fallback:"true"},{...fallback,configured:false},{configured:true,interrupted:true}])
    await assert.rejects(ctx.dpCheck(invoice,true),/hors connexion/);
  status={configured:true,interrupted:false};
  assert.equal((await check(await ctx.dpRouteJson44(response("local")))).reason,local);
  assert.equal((await check(filed)).reason,"Document classé");
  assert.equal((await check({...filed,final_path:String.raw`C:\Users\Test\SynologyDrive\Essai.pdf`})).reason,local);
  console.log("PASS: local filing, reconnect, duplicate, integrity, simulation and missing approval.");
})().catch(error=>{console.error(error);process.exitCode=1});
