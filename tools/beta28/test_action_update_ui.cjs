const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync(process.argv[2],"utf8");
const begin = source.indexOf("const docPilotActionGate = (() => {");
const end = source.indexOf("\n})();",begin);
assert(begin>=0 && end>begin);
const script=source.slice(begin,end+"\n})();".length);
const tick=()=>new Promise(resolve=>setImmediate(resolve));
class Element {
  constructor(tag="button"){this.tagName=tag.toUpperCase();this.type=tag==="input"?"text":"";this.isConnected=true;this.children={};this.style={};this.replayed=[];}
  setAttribute() {} removeAttribute() {} close(){this.open=false;} showModal(){this.open=true;}
  matches(selector){return selector.split(",").includes(this.tagName.toLowerCase()) || selector==="input,textarea" && this.tagName==="INPUT";}
  closest(selector){
    if (selector.includes("#docpilot-support-dialog")) return this.exempt?this:null;
    return selector.includes("button") && this.tagName==="BUTTON"?this:null;
  }
  querySelector(key){return key.startsWith('input[')?null:this.children[key] ||= new Element();}
  click(){this.replayed.push("click");} dispatchEvent(e){this.replayed.push(e);}
}
class Transfer {
  constructor(){this.files=[];this.data={};this.items={add:file=>this.files.push(file)};}
  get types(){return [...Object.keys(this.data),...(this.files.length?["Files"]:[])];}
  setData(k,v){this.data[k]=v;} getData(k){return this.data[k]||"";}
}
let finish, checks=0, lastRoute, notice, state={required:false,current:"v0.1.0-beta.28",status:"current"};
const store = new Map();
const events={},calls=[];
const sandbox = {
  URL,Date,AbortSignal,DataTransfer:Transfer,navigator:{userActivation:{isActive:true}},
  DragEvent:class{constructor(type,attrs){Object.assign(this,attrs,{type});}},
  Event:class{constructor(type,attrs){Object.assign(this,attrs,{type});}},
  KeyboardEvent:class{constructor(type,attrs){Object.assign(this,attrs,{type});}},
  location:new URL("http://localhost:8765/"),
  document:{scripts:[], addEventListener(){}, querySelector(){},createElement(tag){return new Element(tag);},
    body:{appendChild(el){notice=el;}}, querySelectorAll(){return[];}},
  localStorage:{getItem:key=>store.get(key),setItem:(key,value)=>store.set(key,value),removeItem:key=>store.delete(key)},
  fetch:async (url,options={})=>{
    calls.push(url);
    if(url==="/api/v1/system/action-update"){
      assert.equal(options.method,"POST");assert.equal(options.body,"{}");
      checks++;await new Promise(resolve=>finish=resolve);
      return {ok:!state.required,status:state.required?423:200,json:async()=>({...state})};
    }
    return {ok:true,status:200,json:async()=>({})};
  },
  addEventListener:(kind,handler)=>{events[kind]=handler;},
  setTimeout(){},setInterval(){return 1;},clearInterval(){},
  docPilotSupport:{pdfLink:t=>t.getData("text/uri-list").endsWith(".pdf"),record(){}},
};
sandbox.window=sandbox;
vm.runInNewContext(script+"\nthis.gate=docPilotActionGate;",sandbox);
function event(kind,target,data={}) {
  const e={target,button:0,preventDefault(){this.prevented=true},stopImmediatePropagation(){this.stopped=true},...data};
  events[kind](e);return e;
}
(async()=>{
  const nav=new Element();
  assert(event("click",nav).prevented);assert.equal(nav.replayed.length,0);
  assert(event("click",nav).prevented);assert.equal(checks,1);
  finish();await tick();assert.deepEqual(nav.replayed,["click"]);
  const help=new Element();help.exempt=true;
  assert(!event("click",help).prevented);assert.equal(checks,1);

  const search=new Element("input");search.ownerDocument=sandbox.document;
  event("focusin",search);assert.equal(checks,2);event("click",nav);
  finish();await tick();assert.equal(nav.replayed.length,2);
  assert.equal(checks,2);
  const form=new Element("form");form.requestSubmit=()=>form.replayed.push("submit");
  assert(event("submit",form).prevented);finish();await tick();assert.deepEqual(form.replayed,["submit"]);
  const zone=new Element("main");
  const file={name:"fixture.pdf"},transfer=new Transfer();transfer.items.add(file);
  const drop=event("drop",zone,{dataTransfer:transfer});assert(drop.prevented);
  transfer.files.length=0;finish();await tick();assert.equal(zone.replayed[0].dataTransfer.files[0],file);
  const ordinary=new Transfer();ordinary.setData("text/uri-list","https://example.invalid/article");
  assert(!event("drop",zone,{dataTransfer:ordinary}).prevented);
  const unsupported=new Transfer();unsupported.setData("text/uri-list","https://example.invalid/doc.pdf");
  assert(event("drop",zone,{dataTransfer:unsupported}).prevented);finish();await tick();
  assert.equal(zone.replayed.at(-1).dataTransfer.getData("text/uri-list"),"https://example.invalid/doc.pdf");
  const scan=new Element();sandbox.gate.view("scanner","storage","all",null);
  state={required:true,current:"v0.1.0-beta.28",latest:"v0.1.0-beta.29",status:"installing"};
  assert(event("click",scan).prevented);finish();await tick();
  assert.equal(scan.replayed.length,0);
  assert.match(notice.querySelector("[role=status]").textContent,/beta\.29/);
  const draft=JSON.parse(store.get("docpilot.action-update.draft.v1"));
  assert(draft.required);assert.equal(draft.route.page,"scanner");
  assert(event("click",scan).prevented);assert.equal(scan.replayed.length,0);
  assert(!event("click",help).prevented);
  console.log("OK. Premiere action, clic rapide, saisie, assistance, submit, FileList ephemere et 423 sans rejouer le scanner.");
})().catch(err=>{console.error(err);process.exitCode=1;});
