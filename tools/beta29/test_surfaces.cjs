const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const bundle = fs.readFileSync(process.argv[2],"utf8");
function part(name, next) {
  const start=bundle.indexOf("function "+name+"("), end=next?bundle.indexOf("function "+next+"(",start):bundle.length;
  assert(start>=0 && end>start,name);return bundle.slice(start,end);
}
const signatures = [
  ["Np","Cp","application","settings"],["Cp","Ep","application","settings"],["Ep","Tp","storage","settings"],
  ["Tp","zp","application","settings"],["Lp","archiveDuplicateInfo","application","history"],
  ["ArchiveVerificationErrors","DocumentArchiveScan","storage","archive"],["DocumentArchiveScan","ArchiveDuplicateNotice","storage","archive"],
  ["ArchiveScanControl","quickFilingReady","storage","archive"],["QuickFiling","docPilotFetch","unknown","filing"],
  ["WorkspaceGate","SimpleWorkspace","storage","archive"],["PcInboxPanel","ScannerPanel","document","import"],
  ["ScannerPanel","Dp","scanner","scan"],["ScannerPanel","Dp","printer","printer"],
  ["AppUpdateButton","pilotApiJson","update","update"],["InlineDestination","inlineFilingMissingFields","storage","filing"],
  ["QueueFolderPicker","ThemeSwitch","storage","archive"],["CatalogueRecovery",null,"storage","archive"]
];
for (const [name,next,category,scope] of signatures) {
  assert(part(name,next).includes('docPilotContext.action("'+category+'"'), name+' contextual action');
  assert(part(name,next).includes('"'+scope+'"'), name+' scope');
}
const dp=part("Dp","Sa");
assert.match(dp,/O\(K\)/);
assert.match(dp,/Array\.isArray\(L\)\?L\.map/);
assert(!dp.includes('O(K.join('));
assert.equal((bundle.match(/docPilotSupport\.record\("import\.empty_drop"\)/g)||[]).length,1,"one producer of an empty drop");
assert.equal((bundle.match(/docPilotSupport\.record\("import\.pdf_link"\)/g)||[]).length,1,"one producer of a PDF link drop");
assert.match(dp,/message\(docPilotSupport\.record\("import.pdf_link"\)/);
const scanner=part("ScannerPanel","Dp");
assert.match(scanner,/connection\.available===false && docPilotContext.action\("scanner",connection/);
assert.match(scanner,/\["error","empty"\]\.includes\(state\?\.status\) && docPilotContext.action/);
assert.match(scanner,/docPilotContext.bind\(Error\(next.detail/);
assert(!scanner.includes('[object Object]'));

let state;
const ctx={
  o:{jsx:(type,props)=>({type,props}),jsxs:(type,props)=>({type,props}),Fragment:'Fragment'},
  N:{useState:value=>[(state||[]).shift()??value,()=>{}],useEffect:()=>{}},
  docPilotContext:{action:(category,source,scope)=>({type:'support',props:{category,scope,source}})},
  Mc:()=>'', docPilotFetch:()=>Promise.resolve({}),
};
vm.createContext(ctx);
vm.runInContext(part("DocDiagnostics","SyncDashboard"),ctx);
function hasButton(node) {
  if(Array.isArray(node))return node.some(hasButton);
  if(!node||typeof node!=="object")return false;
  return node.type==="support" || hasButton(node.props?.children);
}
function diagnostics(code,needsAction) {
  state=[{needs_action:needsAction, messages:[{code,title:"A",action:"B"}],dates:[]},"",false];
  return ctx.DocDiagnostics({doc:{id:3},onChanged:()=>{}});
}
assert(hasButton(diagnostics("date_missing",true)));
assert(hasButton(diagnostics("ai_connection",true)));
assert(!hasButton(diagnostics("date_missing",false)));
assert(!hasButton(diagnostics("duplicate",true)));
console.log("PASS: contextual actions across the Windows UI, individual failed imports, one drop occurrence and document-only help.");
