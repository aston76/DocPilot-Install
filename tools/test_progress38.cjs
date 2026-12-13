"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const js=fs.readFileSync(process.argv[2],"utf8");
const gate=js.slice(js.indexOf("const docPilotActionGate ="), js.indexOf("\n})();",js.indexOf("const docPilotActionGate =")));
const app=js.slice(js.indexOf("function AppUpdateButton("),js.indexOf("async function pilotApiJson("));
for (const source of [gate,app]) {
  assert.ok(source.length > 500);
  assert.doesNotMatch(source, /<progress|['"]progress['"]|% de cette étape/);
}
const ctx=vm.createContext({document:{body:{}}, Ie:{createPortal:n=>n},
  o:{jsx:(type,props)=>({type,props}),jsxs:(type,props)=>({type,props})}});
vm.runInContext(gate.slice(gate.indexOf("function updateProgressText("),gate.indexOf("  let dpPercent="))+app,ctx);
const status={current:"v0.1.0-beta.38",latest:"v0.1.0-beta.39",status:"installing",message:"technical details"};
ctx.docPilotActionGate={updateProgressText:ctx.updateProgressText,updating:()=>false};
const refs=[];
for(const [phase,percent,shown,label] of [
  ["checking",undefined,0,"Recherche de la mise à jour"], ["downloading",22,22,"Téléchargement"],
  ["verifying",63,63,"Vérification des fichiers"], ["extracting",48,63,"Préparation des fichiers"],
  ["installing",90,90,"Installation"], ["reconnecting",null,90,"Reconnexion à DocPilot"],
  ["restarting",100,100,"Redémarrage de DocPilot"]
]){
  let i=0,j=0;
  const args=[{...status,phase,percent},true,""];
  ctx.N={useState:()=>[args[i++],()=>{}],useRef:v=>refs[j++]??(refs[j-1]={current:v}),useEffect:()=>{}};
  const output=ctx.AppUpdateButton().props.children.props.children;
  assert.deepEqual(Array.from(output,item=>item.props.children),[shown+" %",label]);
}
// Re-run the click, draft, 423 and scanner protections with the simplified label.
const fixture=fs.readFileSync(path.join(__dirname,"beta28/test_action_update_ui.cjs"),"utf8")
  .replace(String.raw`/beta\.29/`,"/Préparation de la mise à jour/");
new Function("require","process",fixture)(require,process);
console.log("Update dialog: step and non-decreasing percentage only.");
