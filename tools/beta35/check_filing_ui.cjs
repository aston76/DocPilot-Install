'use strict';
const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const src=fs.readFileSync(process.argv[2],'utf8');
const storage=new Map(),ctx=vm.createContext({
 localStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
 o:{jsx:(_,props)=>props,jsxs:(_,props)=>props},F:{},DuplicateImportNotice(){},DocumentArchiveScan(){}
});
function fn(name){
 const p=src.indexOf('function '+name+'(');
 assert(p>=0,name);
 const start=src.slice(p-6,p)==='async '?p-6:p;
 const line=src.slice(start,src.indexOf('\n',p)).trimEnd();
 return line.endsWith('}')?line:src.slice(start,src.indexOf('\n}',p)+2);
}
const names=['filingSucceeded','archiveDuplicateInfo','archiveSemanticDuplicateReason','archiveDocumentInfo','archiveDuplicateConfirmed',
 'archiveDuplicateFound','archiveMonetary','filingArchiveCheckPending','filingArchiveCheckMessage','detailFilingBlockers',
 'quickFilingReady','inlineFilingMissingFields','showFilingArchiveScanNotice','ArchiveDuplicateNotice'];
vm.runInContext(names.map(fn).join('\n')+'\n'+src.slice(src.indexOf('function dpDraftKey('),src.indexOf('function detailFilingDraft('))+
 '\nconst ci=e=>["TO_VALIDATE","ERROR","DUPLICATE"].includes(e.status)||archiveDuplicateFound(e);',ctx);
const invoice={id:1,received_at:'2026-04-01',status:'TO_VALIDATE',original_filename:'invoice.pdf',invoice_date:'2026-04-01',
 legal_entity_id:2,creditor_id:3,currency:'CHF',amount_minor:100,proposed_filename:'test.pdf',proposed_path:'Test'};
const withEvidence=(doc,e)=>({...doc,confidence:{archive_duplicate:{detail:JSON.stringify(e)}}});
const doc=withEvidence(invoice,{matches:[],verification_complete:true,scan_complete:false});
const filed=withEvidence({...doc,status:'FILED',integrity_verified:true,final_path:'Test\\test.pdf'},{matches:['Test/test.pdf']});
const copy=withEvidence({...doc,id:2,status:'DUPLICATE',error_message:'Doublon du document #1'},{matches:['Test/test.pdf']});
const notice=doc=>ctx.ArchiveDuplicateNotice({doc,onArchiveChecked:()=>{}});
assert.equal(notice(filed),null);
assert.equal(ctx.dpAttention(filed,[filed]),false);
assert.equal(ctx.dpAttention(copy,[filed,copy]),false);
assert.equal(ctx.dpAttention(copy,[copy]),true);
assert.equal(ctx.dpAttention(copy,[{...filed,integrity_verified:false}]),true);
assert.equal(ctx.archiveDuplicateConfirmed(copy),true);
assert.equal(ctx.dpMoved(withEvidence(filed,{matches:['Test/moved.pdf']})),'Test/moved.pdf');
assert.equal(ctx.dpMoved(withEvidence(filed,{matches:['Test/a.pdf','Test/b.pdf']})),'');
assert.equal(ctx.quickFilingReady(doc),true);
for(const e of [null,{}, {matches:[],verification_complete:false},{verification_complete:true}]){
 const bad=withEvidence(invoice,e);
 assert.equal(ctx.quickFilingReady(bad),false);
 assert.match(ctx.inlineFilingMissingFields(bad,'invoice')[0],/reprendre/);
}
assert.throws(()=>ctx.dpSave(copy,{}));
ctx.dpSave(doc,{amount:'20.35'});
assert.equal(ctx.dpDraft(doc).values.amount,'20.35');
assert.equal(ctx.dpDraft({...doc,received_at:'different'}),null);
assert(!ctx.quickFilingReady(doc));
async function test(){
 let remote={configured:true,interrupted:true};
 ctx.docPilotFetch=async()=>({ok:true,json:async()=>remote});
 ctx.F.document=async()=>doc;
 await assert.rejects(ctx.dpCheck(doc,true),/brouillon/);
 await assert.rejects(ctx.dpCheck(doc),/hors connexion/);
 ctx.dpRemove(doc);
 remote={configured:true,interrupted:false};
 assert.equal(await ctx.dpCheck(doc,true),doc);
 ctx.F.document=async()=>({...doc,amount_minor:200});
 await assert.rejects(ctx.dpCheck(doc),/changé/);
 ctx.F.document=async()=>withEvidence(invoice,{matches:['Test/copy.pdf'],verification_complete:true});
 await assert.rejects(ctx.dpCheck(doc),/doublon/);
 ctx.F.document=async()=>withEvidence(invoice,{matches:[],verification_complete:false});
 await assert.rejects(ctx.dpCheck(doc),/incomplet/);
 console.log('Filing guards, pending drafts, duplicate resolution and path alerts passed.');
}
test().catch(e=>{console.error(e);process.exitCode=1});
