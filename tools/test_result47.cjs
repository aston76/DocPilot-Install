const s=require('fs').readFileSync(process.argv[2],"utf8"),assert=require('node:assert/strict');
const store=new Map(),localStorage={getItem:k=>store.get(k),setItem:(k,v)=>store.set(k,v),removeItem:k=>store.delete(k)};
let events=0,errors=0;
const window={dispatchEvent:()=>events++,alert:()=>errors++},o={jsx:(t,props)=>props},dpArchivedHere=d=>d.inFolder,filingSucceeded=d=>d.status==='FILED',archiveDuplicateInfo=d=>d.evidence||{},dpOriginal=d=>d.original,ci=d=>d.status==="TO_VALIDATE",dpMatches=()=>true,archiveDuplicateConfirmed=d=>d.status==="DUPLICATE";
const code=s.slice(s.indexOf('function treatedKey'),s.indexOf('function dpMoved'));
const stages=s.slice(s.indexOf('function activeStage'),s.indexOf('function clearStatus'));const filterCode=s.slice(s.indexOf('const filtered=docs.filter(doc=>{'),s.indexOf('const other=filtered.filter'));
const {button,list,attention}=eval(code+';({button:TreatedButton,attention:dpAttention,list:(docs,filter,review=false,search="",companyFilter="")=>{'+filterCode+';return {filtered,cards}}})');
const a={id:11,received_at:"2026-12-17",status:"TO_VALIDATE"},b={id:12,received_at:"2026-12-17",status:"FILED",integrity_verified:true,final_path:"Factures/demo.pdf"};
const docs=[a,b],snapshot=JSON.stringify(docs);
assert(attention(a,docs));button({doc:a}).onClick();
assert(!attention(a,docs));assert.deepEqual(list(docs,"attention").filtered,[]);assert.deepEqual(list(docs,"all").filtered,[b]);assert.deepEqual(list(docs,"treated").filtered,[a]);assert.equal(list(docs,"treated").cards.length,0);
assert(!list(docs,"all",true).filtered.includes(a));
assert.equal(button({doc:{...a}}).children,"Remettre dans la liste");
assert.equal(button({doc:{...a,received_at:"new"}}).children,"Marquer comme traité");
button({doc:a}).onClick();assert(attention(a,docs));assert.deepEqual(list(docs,"attention").cards,[a]);
button({doc:b}).onClick();assert.deepEqual(list(docs,"filed").filtered,[]);button({doc:b}).onClick();assert.deepEqual(list(docs,"filed").filtered,[b]);assert.equal(events,4);
assert.equal(button({doc:{...a,status:"STORING"}}),null);
const dup={...a,status:"DUPLICATE",original:99,evidence:{matches:["Factures/X/demo.pdf"],algorithm:"SHA-256"}};
assert.match(button({doc:dup}).children,/Déjà classé/);
const hit={...a,inFolder:true,evidence:dup.evidence};
assert.match(button({doc:hit}).children,/Retirer de la liste/);
assert.equal(list([hit],"all").cards.length,0);
assert.equal(list([hit],"attention").filtered.length,0);
assert.equal(list([a,b,{...a,status:"EXTRACTING"}],"working").filtered.length,1);
assert.equal(button({doc:a}).children,"Marquer comme traité");
localStorage.setItem=()=>{throw Error()};button({doc:a}).onClick();assert.equal(errors,1);assert.equal(JSON.stringify(docs),snapshot);
console.log("OK");


