const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const {webcrypto} = require("node:crypto");

const bundle = fs.readFileSync(process.argv[2],"utf8");
const left = bundle.indexOf("const docPilotContext = (() => {");
const right = bundle.indexOf("function createDocPilotHelp(",left);
assert(left >= 0 && right > left);
const code = bundle.slice(left,right);
const tick = () => new Promise(resolve=>setImmediate(resolve));
const raw = new Map(), committed = new Map(), opened = [], attempts = [];
let up = true, dropAnswer = false;
const localStorage = {
  get length(){return raw.size;},key:i=>[...raw.keys()][i], getItem:key=>raw.get(key),
  removeItem:key=>raw.delete(key), setItem:(key,value)=>raw.set(key,value)
};
function load() {
  const signal = {}, refs = [];
  const env = {
    crypto:webcrypto,Headers,AbortSignal,localStorage,sessionStorage:{getItem:()=>null},
    o:{Fragment:Symbol(),jsx:(type,props)=>({type,props})},
    N:{useRef:()=>({current:null}),useEffect:fn=>fn()},
    createDocPilotHelp:()=> (...args)=>opened.push(args),
    fetch:async (path,options={})=>{
      if (!up) throw new Error("no network");
      if (path.includes("/status?event_id=")) {
        const result=committed.get(path.split("=").pop()); return Response.json(result||{},{status:result?200:404});
      }
      assert.equal(path,"/api/v1/support/events");
      const key=options.headers["Idempotency-Key"];
      attempts.push({key,fields:JSON.parse(options.body)});
      if (!committed.has(key)) committed.set(key,{reference:"DP-"+String(committed.size+1).padStart(12,"0"),event_id:key,delivered:false});
      if (dropAnswer) {dropAnswer=false;throw new Error("reply lost after commit");}
      return Response.json(committed.get(key));
    },
    addEventListener:(key,fn)=>{signal[key]=fn;}, setTimeout(){},setInterval(){}
  };
  env.window=env;
  vm.runInNewContext(code+"\nthis.api=docPilotContext;",env);
  return {api:env.api,signal};
}
(async()=>{
  const {api}=load();
  const a="ec9c93f6-05ba-4a63-8c2c-57c6edf30001", b="ec9c93f6-05ba-4a63-8c2c-57c6edf30002";
  const response=(id,ref)=>new Response("{}",{headers:{"X-DocPilot-Support-Reference":ref,"X-DocPilot-Support-Event":id}});
  const errorA=api.bind(Error("same private message"),response(a,"DP-111111111111"));
  const errorB=api.bind(Error("same private message"),response(b,"DP-222222222222"));
  const select=value=> {
    const el=api.action("application",value,"document");
    const button=el.type(el.props);
    assert.equal(button.props.type,"button");
    button.props.onClick({stopPropagation(){}});
  };
  const msgA=api.message(errorA,"document",errorA.message);
  const msgB=api.message(errorB,"document",errorB.message);
  select(msgB);select(msgA);select(msgA);
  assert.deepEqual(opened.map(([item])=>item.id),[b,a,a]);
  assert.equal(attempts.length,0);
  const fields={event:"import.pdf_link",source:"drop",stage:"import",code:"pdf_link"};
  up=false;
  const queued=api.record(fields);
  await tick();
  assert.equal(raw.size,1);
  const restarted=load().api;
  up=true;dropAnswer=true;
  await restarted.flush(); await restarted.flush();
  assert.equal(committed.size,1);
  assert(attempts.every(v=>v.key===queued.id));
  assert.equal(raw.size,0);
  const orphan=restarted.record({event:"ui.error",source:"browser",stage:"interface",code:"network_error"},queued.id,true);
  await tick();
  assert.equal(orphan.receipt.reference,committed.get(queued.id).reference);
  assert.equal(attempts.length,2);
  const unresolved = api.message(null,"document","FACTURE-PRIVEE.pdf");
  select(unresolved);select(unresolved);
  await tick();
  assert.equal(opened.at(-1)[0].id,opened.at(-2)[0].id);
  assert(!JSON.stringify(attempts).includes("PRIVEE"));
  assert(!JSON.stringify(attempts).includes("private"));
  assert.equal(raw.size,0);
  console.log("Exact receipts across concurrent errors; re-click, offline restart, recovery after ambiguous commit and private text verified.");
})().catch(e=>{console.error(e);process.exitCode=1;});
