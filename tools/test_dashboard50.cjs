// Run the unmodified release module in an isolated DOM. All HTTP is simulated.
// node --experimental-vm-modules tools/test_dashboard50.cjs verify.mjs
const {JSDOM,VirtualConsole}=require('jsdom');
const assert=require('node:assert/strict'),vm=require('node:vm');
const bundle=require('node:fs').readFileSync(process.argv[2],'utf8');
const html='<div id="root"></div><script type="module" src="/assets/index-CEFd-v_U.support-beta50.js"></script>';
const pause=(ms=60)=>new Promise(ok=>setTimeout(ok,ms));
const file=(id,status='FILED')=>({id,status,original_filename:'fictif-'+id+'.pdf',received_at:'2026-12-01T10:00:00Z',amount_minor:12000,currency:'CHF',creditor_name:'Test',legal_entity_name:'Démo',integrity_verified:status==='FILED',final_path:status==='FILED'?'archives/test'+id+'.pdf':null,confidence:{},invoice_date:'2026-12-01'});
async function run(){
const virtualConsole=new VirtualConsole(),errors=[];
virtualConsole.on('jsdomError',e=>{errors.push(e);console.error(e.message.slice(0,220))});
const dom=new JSDOM(html,{url:'http://127.0.0.1:8765/',runScripts:'outside-only',pretendToBeVisual:true,virtualConsole});
const w=dom.window,d=w.document,calls=[],reports=[],timers=new Map();
let allowDelete=false;
let documents=[file(1)],getDocs=async()=>Response.json(documents);
const setInt=w.setInterval.bind(w),clearInt=w.clearInterval.bind(w);
w.setInterval=(fn,delay,...args)=>{const id=setInt(()=>{},100000);timers.set(id,{fn,delay});return id};
w.clearInterval=id=>{timers.delete(id);clearInt(id)};
Object.assign(w,{Headers,Response,Request,AbortSignal,AbortController,TextEncoder,TextDecoder,structuredClone,
 matchMedia:()=>({matches:false,addEventListener(){},removeEventListener(){}}),
 fetch:async(path,opts={})=>{
 const url=new URL(path,w.location.href),p=url.pathname.replace(/^\/api\/v1\//,'');
 const verb=opts.method||'GET';
 calls.push([verb,p]);
 if(p==='documents')return getDocs();
 if(p==='support/events'){const id=new Headers(opts.headers).get('idempotency-key');reports.push({id,...JSON.parse(opts.body)});return Response.json({reference:'DP-123456789ABC',event_id:id});}
 if(p==='support/status')return new Response(null,{status:404});
 if(verb==='DELETE'&&allowDelete)return new Response(null,{status:204});
 if(verb==='DELETE' || p==='documents/upload')throw new w.TypeError('Connexion interrompue');
 return Response.json(({audit:[],workspace:{ready:true,root:'fictif'},'archive/sha256':{verification_complete:true,scan_errors:0},'local-filing/status':{configured:true,interrupted:false},'sync/status':{client:{label:'Test'},files:[]},'system/update':{current:'v0.1.0-beta.50',latest:'v0.1.0-beta.50',available:false,status:'current'},'system/action-update':{required:false,status:'current',allowed:true}})[p]||{});
 }});
// jsdom ne fournit pas les fenêtres modales natives.
w.HTMLDialogElement.prototype.showModal??=function(){this.open=true};
w.HTMLDialogElement.prototype.close??=function(){this.open=false;this.dispatchEvent(new w.Event('close'))};
w.HTMLElement.prototype.scrollIntoView=()=>{};
const $=s=>d.querySelector(s),all=s=>[...d.querySelectorAll(s)],text=s=>all(s).map(n=>n.textContent);
async function waitFor(predicate){
 const deadline=Date.now()+8000;
 while(!predicate()){
  if(errors.length)throw errors[0];
  if(Date.now()>=deadline)throw Error('DOM timeout: '+String(predicate)+' '+JSON.stringify(calls.slice(-10))+' '+d.body.textContent.slice(-450));
  await pause(25);
 }
}
const click=async (el,ready)=>{assert.ok(el,'élément absent');el.click();if(ready)await waitFor(ready);else await pause(180)};
try{
 const module=new vm.SourceTextModule(bundle,{context:dom.getInternalVMContext()});
 await module.link(()=>{throw Error('import imprévu')});await module.evaluate();
 const getPoll=()=>[...timers.values()].find(t=>t.delay===3000&&String(t.fn).includes('refreshDocumentList')).fn;
 const recent=()=>text('.wine-recent tbody tr td:first-child button');
 const alert=()=>text('.pilot-alert.error');
 const poll=async()=>{await getPoll()();await pause()};
 await waitFor(()=>recent().join().includes('fictif-1.pdf'));
 console.log('Témoin de démarrage',recent(),alert());
 assert.ok(recent().join().includes('fictif-1.pdf'));
 const real=[file(1)];
 documents=[{...file(3,'VALIDATED'),dry_run:true,integrity_verified:false,final_path:'archives/test3.pdf'}];
 await poll();
 await waitFor(()=>text('.wine-recent .wine-status').join().includes('Simulation'));
 console.log('Simulation seule',text('.wine-stat')[2],text('.wine-recent .wine-status'));
 assert.match(text('.wine-stat')[2],/^0Classés0 %/);
 await click(all('.wine-stat')[2],()=>$('.pilot-filters .active')?.textContent==='Classés');
 console.log('Simulation dans Classés',text('.pilot-document'));
 assert.equal(text('.pilot-document').length,0);
 await click(all('.pilot-filters button').find(el=>el.textContent==='À traiter'));
 assert.match(text('.pilot-document').join(),/Simulation · non classé/);
 documents=real;await poll();await click($('.wine-brand'),()=>$('.wine-dashboard'));
 // An explicit refresh after a successful removal supersedes a slow poll.
 // No stale success or rejection may replace a newer result.
 await click($('.wine-stat'),()=>$('.pilot-program-trash'));
 allowDelete=true;
 for(const fails of [false,true]){
  const before=calls.filter(c=>c[1]==='documents').length;
  let pending;
  getDocs=()=>new Promise((resolve,reject)=>pending={resolve,reject});
  const old=getPoll()();await waitFor(()=>pending);
  await poll();
  assert.equal(calls.filter(c=>c[1]==='documents').length,before+1,'parallel timer GET');
  const updated=[file(fails?3:2)];
  getDocs=()=>Response.json(updated);
  await click($('.pilot-program-trash'),()=>$('.pilot-danger'));await click($('.pilot-danger'),()=>!$('.pilot-modal'));
  await waitFor(()=>text('.pilot-document').join().includes(updated[0].original_filename));
  assert.match(text('.pilot-document').join(),new RegExp(updated[0].original_filename));
  if(fails)pending.reject(new w.TypeError('Hors ligne'));
  else pending.resolve(Response.json([file(1)]));
  await old;await pause();
  assert.match(text('.pilot-document').join(),new RegExp(updated[0].original_filename));
  assert.equal(alert().length,0);assert.deepEqual(reports,[]);
 }
 allowDelete=false;calls.length=0;
 getDocs=()=>Response.json(documents);await poll();
 assert.equal(alert().length,0);
 await click(all('.pilot-document button').find(el=>el.textContent.includes('Retirer de la liste')||el.textContent==='Marquer comme traité'));
 await waitFor(()=>text('.pilot-document').length===0);
 console.log('Masqué',text('.pilot-document'),text('.pilot-filters button'));
 await click($('.wine-brand'),()=>$('.wine-dashboard'));console.log('Tableau après traitement',text('.wine-stat'),text('.wine-empty'));assert.match(text('.wine-stat')[2],/^0Classés/);assert.doesNotMatch(text('.wine-empty').join(),/première facture/);
 assert.match(text('.wine-stat')[0],/^0Documents/);
 await click($('.wine-empty button'));assert.match(text('.pilot-filters .active').join(),/Traités/);
 assert.equal(text('.pilot-document').length,1);await click($('.wine-brand'),()=>$('.wine-dashboard'));
 await click(all('.wine-stat')[2],()=>$('.pilot-filters .active')?.textContent==='Classés');console.log('Clic Classés',text('.pilot-filters .active'),text('.pilot-document'),text('.pilot-simple-empty'));assert.equal(text('.pilot-document').length,0);assert.deepEqual(text('.pilot-filters .active'),['Classés']);
 await click(all('.pilot-filters button').find(el=>el.textContent.includes('Traités')));
 await click(all('.pilot-document button').find(el=>el.textContent==='Remettre dans la liste'));
 await click(all('.pilot-filters button')[0]);const previous=reports.length;
 await click($('.pilot-program-trash'),()=>$('.pilot-danger'));await click($('.pilot-danger'),()=>!$('.pilot-modal'));
 await waitFor(()=>reports.length>previous);
 console.log('Retrait interrompu',alert(),reports.slice(previous),calls.filter(c=>c[0]==='DELETE'));
 assert.deepEqual(reports.slice(previous).map(r=>[r.event,r.stage,r.code]),[['ui.error','interface','network_error']]);
 assert.equal(calls.filter(c=>c[0]==='DELETE').length,1);
 assert.equal(calls.filter(c=>c[1]==='documents/upload').length,0);
 const start=reports.length;
 assert.equal($('.pilot-modal'),null);
 const picker=$('input[type="file"]');assert.ok(picker);
 Object.defineProperty(picker,'files',{value:[new w.File(['%PDF-test'],'demo.pdf',{type:'application/pdf'})]});
 picker.dispatchEvent(new w.Event('change',{bubbles:true}));await waitFor(()=>reports.length>start&&alert().join().includes('demo.pdf'));
 console.log("Échec d'un seul envoi",alert(),reports.slice(start).map(r=>[r.event,r.stage,r.code]),calls.filter(c=>c[1]==='documents/upload'));
 assert.deepEqual(reports.slice(start).map(r=>[r.event,r.stage]),[['import.error','import']]);
 assert.equal(calls.filter(c=>c[1]==='documents/upload').length,1);
 const beforeRecovery=alert();assert.match(beforeRecovery.join(),/demo.pdf/);
 await poll();assert.deepEqual(alert(),beforeRecovery);
 assert.equal(calls.filter(c=>c[1]==='documents/upload').length,1);
 console.log('Témoin de reprise, alerte import conservée et aucun renvoi automatique.');
 console.log('Erreurs du banc',errors.length);
 assert.equal(errors.length,0);
} finally {w.close()}
}
run().catch(e=>{console.error(String(e.stack).slice(0,1200));process.exitCode=1});
