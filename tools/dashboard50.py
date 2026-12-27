"""Patch only the supported Windows dashboard in the pinned beta 49 bundle."""
from build_beta37 import replace_one


def patch_ui(source):
    def change(old, new):
        nonlocal source
        source = replace_one(source, old, new)

    # The timer skips a slow read, but user actions always start a fresh read.
    # A later read supersedes any pending response, including a rejected one.
    change('async function refreshDocumentList(setDocuments,setAlert){', '''const listRequests50=new WeakMap();
const removalAlerts50=new WeakSet();
async function refreshDocumentList(setDocuments,setAlert,periodic=false){
 if(periodic && listRequests50.has(setDocuments))return;
 const request={};
 listRequests50.set(setDocuments,request);''')
    change('  setDocuments(await F.documents());', '''  const documents=await F.documents();
  if(listRequests50.get(setDocuments)!==request)return;
  if(!Array.isArray(documents))throw Error("La liste des documents est temporairement indisponible.");
  setDocuments(documents);''')
    change('  const alert=docPilotContext.message(error,"interface",', '''  if(listRequests50.get(setDocuments)!==request)return;
  const alert=docPilotContext.message(error,"interface",''')
    change('  setAlert(current=>!current||documentListAlerts.has(current)?alert:current);', '''  setAlert(current=>!current||documentListAlerts.has(current)?alert:current);
 }finally{
  if(listRequests50.get(setDocuments)===request)listRequests50.delete(setDocuments);''')
    change('window.setInterval(te,3000)', 'window.setInterval(()=>refreshDocumentList(i,O,true),3000)')
    # A late result must not reset a newer outage or create a support receipt.
    change('const disconnected = new Map();', 'const disconnected = new Map();\n  let lastListOperation50;')
    change('const pollKey = target.pathname;', '''const pollKey = target.pathname;
    const isList = pollKey==="/api/v1/documents" && !target.search &&
       String(options?.method || input?.method || "GET").toUpperCase()==="GET";
    if(isList)lastListOperation50=id;''')
    change('      disconnected.delete(pollKey);', '      if(!isList || lastListOperation50===id)disconnected.delete(pollKey);')
    change('      const scan = pollKey.includes', '''      if(isList && lastListOperation50!==id)throw error;
      const scan = pollKey.includes''')

    # Retain receipt identity when a transport error is reworded. An upload
    # must produce only one receipt, linked to the upload help action.
    change('  throw Error("Connexion à DocPilot interrompue. Vérifiez que l’application est ouverte, puis actualisez l’état avant de réessayer.");',
           '''  const translated=docPilotContext.bind(Error("Connexion à DocPilot interrompue. Vérifiez que l’application est ouverte, puis actualisez l’état avant de réessayer."),error);
  translated.supportReported=!!docPilotContext.from(translated);
  throw translated;''')
    change('      const payload = {event:scan?', '''      const payload = pollKey==="/api/v1/documents/upload"
        ? {event:"import.error",source:"browser",stage:"import",code:"network_error"}
        : {event:scan?''')
    change('docPilotWorkflowLog("import.error",{source,httpStatus:Number(Zt.status)||null})',
           'docPilotWorkflowLog("import.error",{source,httpStatus:Number(Zt.status)||null,backendReported:!!Zt.supportReported})')
    change('catch(C){O(docPilotContext.message(C,"document",C instanceof Error?C.message:String(C)))}finally{x(!1)}',
           '''catch(C){
 const alert=docPilotContext.message(C,"document",C instanceof Error?C.message:String(C));
 removalAlerts50.add(alert);O(alert);v(null);
}finally{x(!1)}''')
    change('documentListAlerts.has(L)?docPilotContext.action("application",L,"interface"):docPilotContext.action("unknown",L,"import")',
           '''documentListAlerts.has(L)?docPilotContext.action("application",L,"interface"):
   removalAlerts50.has(L)?docPilotContext.action("document",L,"document"):docPilotContext.action("unknown",L,"import")''')

    # Consistent criterion for counts, badges, filters and the batch summary.
    change('function activeStage(doc){', '''function filed50(doc){return filingSucceeded(doc)&&!!doc.final_path}
function simulated50(doc){return !!doc.dry_run&&["FILED","STORED","VALIDATED","SIMULATED"].includes(doc.status)}
function activeStage(doc){''')
    change('function clearStatus(doc){', '''function clearStatus(doc){
 if(simulated50(doc))return "Simulation · non classé";
 if(["FILED","STORED","VALIDATED"].includes(doc.status)&&!filed50(doc))return "Classement à vérifier";''')
    change('function dpAttention(doc,docs){return ci(doc)&&!dpHandled(doc,docs)}',
           '''function dpAttention(doc,docs){
 if(isTreated(doc))return false;
 if(simulated50(doc)||(["FILED","STORED","VALIDATED"].includes(doc.status)&&!filed50(doc)))return true;
 return ci(doc)&&!dpHandled(doc,docs);
}''')
    change('if(review&&!ci(doc)&&!["NEW","FETCHED","EXTRACTING","EXTRACTED","CLASSIFYING","STORING"].includes(doc.status))return false;',
           'if(review&&!dpAttention(doc,docs)&&!activeStage(doc))return false;')
    change('if(!review&&filter==="attention"&&!ci(doc)&&!activeStage(doc))return false;',
           'if(!review&&filter==="attention"&&!dpAttention(doc,docs))return false;')
    change('if(!review&&filter==="filed"&&!["FILED","STORED","VALIDATED"].includes(doc.status))return false;',
           'if(!review&&filter==="filed"&&!filed50(doc))return false;')
    change('ne.filter(Be=>Be.status==="FILED"||Be.status==="VALIDATED").length', 'ne.filter(filed50).length')
    change('Fe=l.filter(C=>C.status==="FILED"||C.status==="VALIDATED")','Fe=l.filter(filed50)')
    change('n==="filed"&&!["FILED","VALIDATED"].includes(C.status)', 'n==="filed"&&!filed50(C)')
    change('["FILED", "STORED", "VALIDATED"].includes(d.status) ? "done"', 'filed50(d) ? "done"')
    change('const filed = docs.filter((d) => ["FILED", "STORED", "VALIDATED"].includes(d.status)).length;',
           'const filed = docs.filter(filed50).length;')

    # Keep the full list for diagnostic and duplicate cross-references. The
    # counters, distribution, company selector and recent items share one set.
    change('export function WineDashboard({ docs, navigate, onOpen, fetcher = fetch, storageUrl = "/api/v1/workspace" }) {',
           '''export function WineDashboard({ docs: allDocs, navigate, onOpen, fetcher = fetch, storageUrl = "/api/v1/workspace" }) {
  const docs = allDocs.filter(doc=>!isTreated(doc));
  const hidden = allDocs.length-docs.length;''')
    change('const visible = docs.filter((d) => !isTreated(d)&&(!company || d.creditor_name === company));',
           'const visible = docs.filter((d) => !company || d.creditor_name === company);')
    change('const filed = docs.filter(filed50).length;\r\n  const pending = docs.filter(d=>dpAttention(d,docs)).length;',
           'const filed = docs.filter(filed50).length;\n  const pending = docs.filter(d=>dpAttention(d,allDocs)).length;')
    change('className: "wine-dashboard", children: [o.jsx(DpLocalStatus,{docs,onOpen})',
           'className: "wine-dashboard", children: [o.jsx(DpLocalStatus,{docs:allDocs,onOpen})')
    change('!visible.length && /* @__PURE__ */ o.jsxs("div", { className: "wine-empty", children: [',
           '''!visible.length && allDocs.length>0 && o.jsxs("div", { className:"wine-empty", children:[
          o.jsx("strong",{children:docs.length?"Aucun document pour cette société":"Tous les documents sont traités"}),
          docs.length?o.jsx("button",{className:"pilot-primary",onClick:()=>setCompany(""),children:"Toutes les sociétés"}):
            o.jsx("button",{className:"pilot-primary",onClick:()=>navigate("documents",void 0,"treated"),children:"Voir les documents traités ("+hidden+")"})
        ] }),
        !allDocs.length && o.jsxs("div", { className: "wine-empty", children: [''')
    change('children: actions[event.action] || event.action',
           'children: event.detail?.dry_run ? "Classement simulé" : actions[event.action] || event.action')
    return source
