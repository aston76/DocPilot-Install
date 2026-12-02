const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const bundle = fs.readFileSync(process.argv[2], "utf8");
const supportStart = bundle.indexOf("const docPilotSupport = (() => {");
const supportEnd = bundle.indexOf("\n})();", supportStart);
assert(supportStart >= 0 && supportEnd > supportStart);
const runtime = bundle.slice(supportStart, supportEnd + "\n})();".length);
const posted = [];
const listeners = new Map();
const storage = new Map();
const reference = "DP-111111111111";
let online = true, delivered = false, resolved = false, statusReference = null;
const fixture = "PRIVATE-ACCOUNT-INVOICE.pdf";
const page = "http://127.0.0.1:8765/";
const moduleUrl = page + "assets/index.example.js";
const delay = () => new Promise(resolve => setImmediate(resolve));
const response = body => ({ok:true, json:async () => body});
const fetcher = async (input, options = {}) => {
  if (!online) throw new TypeError("Network error containing " + fixture);
  const path = new URL(input, page).pathname;
  if (path === "/api/v1/support/events") {
    posted.push(JSON.parse(options.body));
    statusReference = reference;
    // Delivery must be read from /status, even if this response says 'delivered'.
    return response({reference, delivered:true});
  }
  if (path === "/api/v1/support/resolve") {
    assert.deepEqual(JSON.parse(options.body), {reference});
    resolved = true;
    return response({reference});
  }
  if (path === "/api/v1/support/status") return response({reference:statusReference, delivered, resolved});
  return response({});
};
class FakeElement {
  constructor() { this.children = {}; this.handlers = {}; }
  setAttribute() {}
  querySelector(key) { return this.children[key] ||= new FakeElement(); }
  addEventListener(kind, callback) { this.handlers[kind] = callback; }
  showModal() { this.open = true; }
  close() { this.open = false; this.handlers.close(); }
  get style() { return this._style ||= {}; }
}
let dialog;
const polls = [];
const sandbox = {
  URL, Date, Error, Promise, AbortSignal, console, location:new URL(page),
  sessionStorage:{getItem:key=>storage.get(key), setItem:(key,v)=>storage.set(key,v)},
  document:{
    scripts:[{type:"module", src:moduleUrl}],
    createElement:() => new FakeElement(),
    body:{appendChild(element){dialog=element;}},
  },
  fetch:fetcher,
  setTimeout, clearTimeout, clearInterval,
  setInterval(callback, ms){polls.push({callback,ms});return 0;},
  addEventListener:(kind, callback)=>listeners.set(kind,callback),
};
sandbox.window = sandbox;
sandbox.setTimeout = () => 0;
const ctx = vm.createContext(sandbox);
vm.runInContext(runtime+"\nthis.support=docPilotSupport;", ctx);
const {support} = sandbox;
const data = (entries, files=[]) => ({
  types:Object.keys(entries), files,
  getData(type){return entries[type] || "";},
});
const drops = bundle.slice(bundle.indexOf(" const isFileDrag=event=>"), bundle.indexOf(' window.addEventListener("dragover",dragOver,true);'));
assert(drops.length > 100);
const imports = [], messages = [];
Object.assign(sandbox, {S:()=>{},O:text=>messages.push(text),docPilotWorkflowLog:()=>{},uploadHandler:{current:files=>imports.push(files.length)},uploadRunning:{current:false}});
vm.runInContext(drops+'\nthis.dropFile = drop;',ctx);
function drop(transfer) {
  const event = {dataTransfer:transfer,defaultPrevented:false,preventDefault(){this.defaultPrevented=true;},stopPropagation(){}};
  sandbox.dropFile(event);
  return event.defaultPrevented;
}
(async () => {
  assert.equal(drop(data({"text/uri-list":page+fixture+"?token=PRIVATE-TOKEN"})),true);
  assert.match(messages.at(-1), /Téléchargements/);
  assert.equal(drop(data({"text/uri-list":page+"article"})),false);
  assert.equal(drop(data({"text/x-moz-url":page+"attachment/1\n"+fixture})),true);
  assert.equal(drop(data({DownloadURL:"application/pdf:"+fixture+":"+page})),true);
  assert.equal(drop(data({Files:"","text/uri-list":page+fixture},[{name:fixture}])),true);
  assert.deepEqual(imports,[1]);
  assert.equal(drop(data({Files:""})),true);
  support.workflow("filing.error",{httpStatus:503,backendReported:true});
  support.workflow("import.error",{httpStatus:422,source:"picker",id:999});
  support.workflow("filing.error",{httpStatus:null});
  support.archive({scan_errors:4,scan_error_examples:[fixture+" WinError 10060"],last_scan:40});
  support.archive({scan_errors:4,scan_error_examples:[fixture+" WinError 10060"],last_scan:40});
  listeners.get("error")({message:fixture,filename:moduleUrl,lineno:66,colno:7});
  listeners.get("error")({message:fixture,filename:"https://other.example/"+fixture,lineno:70,colno:8});
  listeners.get("unhandledrejection")({reason:{stack:fixture}});
  await delay();
  assert.equal(posted.filter(x=>x.event==="import.pdf_link").length,1);
  assert.equal(posted.filter(x=>x.event==="import.error").length,0);
  assert.equal(posted.filter(x=>x.event==="filing.error").length,1);
  assert.deepEqual(posted.filter(x=>x.event==="archive.error"),[{event:"archive.error",stage:"archive",source:"browser",code:"timeout_10060",count:4}]);
  assert.deepEqual(posted.filter(x=>x.event==="ui.error").map(x=>[x.line,x.column]),[[66,7],[undefined,undefined]]);
  assert(!JSON.stringify(posted).includes("PRIVATE"));
  assert(!JSON.stringify(posted).includes(page));

  online=false;
  await assert.rejects(sandbox.fetch("/api/v1/scanner"));
  await assert.rejects(sandbox.fetch("/api/v1/scanner"));
  await assert.rejects(sandbox.fetch("https://other.example/api/v1/scanner"));
  await delay();
  assert.equal(JSON.parse(storage.get("docpilot.support.pending.v1")).length,1);
  online=true; await listeners.get("online")(); await delay();
  assert.equal(posted.filter(x=>x.event==="scan.error"&&x.code==="network_error").length,1);

  statusReference=null; support.open(); await delay();
  const state = dialog.querySelector('[role="status"]');
  assert.match(state.textContent,/Aucun signalement/);
  const submit = dialog.querySelector('[data-action="report"]');
  const confirm = dialog.querySelector('[data-action="resolve"]');
  submit.onclick(); await delay();
  assert.match(state.textContent,/DP-111111111111/); assert.match(state.textContent,/en attente/);
  delivered=true;
  await polls.find(entry=>entry.ms===5000).callback();
  assert.match(state.textContent,/Reçu par le support/); assert.equal(confirm.hidden,false);
  confirm.onclick(); await delay();
  assert.equal(confirm.hidden,true); assert.match(state.textContent,/essai a été confirmé/);
  assert(posted.some(x=>x.event==="support.manual"));
  console.log("OK. Dépôts fichier et lien, signaux privés, déduplication, panne locale, reçu et nouvel essai.");
})().catch(error=>{console.error(error);process.exitCode=1;});
