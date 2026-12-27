// Pass the real JS asset as a file argument or on stdin. No browser or network.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync(process.argv[2] || 0, "utf8").replaceAll("\r\n", "\n");
const start = source.indexOf("const docPilotActionGate = (() => {");
const end = source.indexOf("\n})();", start);
assert(start >= 0 && end > start);
const script = source.slice(start, end + "\n})();".length);
const current = "v0.1.0-beta.50";
const next = "v0.1.0-beta.51";

class Element {
  constructor() {
    this.style = {};
    this.children = {};
    this.isConnected = true;
    this.actions = 0;
  }
  setAttribute() {}
  close() { this.open = false; }
  showModal() { this.open = true; }
  matches() { return false; }
  closest(selector) { return selector.startsWith("button,") ? this : null; }
  querySelector(selector) {
    if (selector.startsWith("input[")) return null;
    return (this.children[selector] ||= new Element());
  }
  click() { this.actions++; }
}

const events = {}, store = new Map();
let notice, poll, actionChecks = 0, reloads = 0;
let gateState = {current, latest:next, required:true, status:"starting"};
let update = {current, latest:current, status:"current"};
const sandbox = {
  URL, Date, AbortSignal, navigator:{}, location:{reload(){reloads++;}, origin:"http://localhost:8765", href:"http://localhost:8765/"},
  document:{
    scripts:[], addEventListener(){}, querySelectorAll(){return [];},
    createElement(){return new Element();}, body:{appendChild(el){notice=el;}}
  },
  localStorage:{getItem:key=>store.get(key),setItem:(key,v)=>store.set(key,v),removeItem:key=>store.delete(key)},
  addEventListener:(kind,fn)=>{events[kind]=fn;},
  setInterval(fn){poll=fn;return 1;}, clearInterval(){poll=null;},
  async fetch(url, options) {
    const isGate = url === "/api/v1/system/action-update";
    if (isGate) { actionChecks++; assert.equal(options.method,"POST"); }
    else assert.equal(url, "/api/v1/system/update");
    const data = {...(isGate ? gateState : update)};
    const status = data.required ? 423 : 200;
    return {ok:status===200, status, json:async()=>data};
  }
};
sandbox.window = sandbox;
vm.runInNewContext(script+"\nthis.gate=docPilotActionGate;",sandbox);
const button = new Element();
async function click() {
  events.click({target:button,button:0,preventDefault(){},stopImmediatePropagation(){}});
  await new Promise(resolve=>setImmediate(resolve));
}

(async function test(){
  await click();
  assert(sandbox.gate.updating() && notice.open && poll && store.size);
  assert.equal(button.actions,0);
  await poll();
  assert.equal(actionChecks,2);
  assert(sandbox.gate.updating(), "Ordinary current status must not bypass a 423.");
  gateState={current,latest:current,required:false,status:"current"};
  await poll();
  assert(!sandbox.gate.updating() && !poll && !store.size);
  assert.match(notice.querySelector("[role=status]").textContent,/reprendre votre action/);
  assert.equal(notice.querySelector(".pilot-modal-actions").hidden,false);
  assert.equal(button.actions,0,"A blocked write must never be replayed.");
  assert.equal(reloads,0,"The live draft must survive withdrawal without a reload.");
  notice.close();
  await click();
  assert.equal(button.actions,1);
  gateState={current,latest:next,required:true,status:"installing"};
  await click();
  assert(sandbox.gate.updating() && poll);
  update={current:next,latest:next,status:"current"};
  await poll();
  assert.equal(reloads,1,"A real upgrade must still reload the interface.");
  assert.equal(button.actions,1);
  console.log("PASS: beta 50 browser gate, confirmed withdrawal, no replay, real restart.");
})().catch(error=>{ console.error(error);process.exitCode=1; });
