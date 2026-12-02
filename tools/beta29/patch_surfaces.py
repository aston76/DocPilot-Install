"""Attach a support action to each actual error in the verified beta.28 Windows UI.

Fragments returned by Context.message are valid React children and preserve occurrence
identity. Private strings remain display-only. No business component posts a second report.
"""

import re


NEXT = {
    "docPilotWorkflowLog": "detailFilingDraft", "kp": "Np", "Np": "Cp", "Cp": "Ep",
    "Ep": "Tp", "Tp": "zp", "Lp": "archiveDuplicateInfo",
    "ArchiveVerificationErrors": "DocumentArchiveScan", "DocumentArchiveScan": "ArchiveDuplicateNotice",
    "ArchiveDuplicateNotice": "ArchiveScanControl", "ArchiveScanControl": "quickFilingReady",
    "QuickFiling": "docPilotFetch", "DocDiagnostics": "SyncDashboard", "SyncDashboard": "ProcessingStatus",
    "ProcessingStatus": "WorkspaceGate", "WorkspaceGate": "SimpleWorkspace", "PcInboxPanel": "ScannerPanel",
    "ScannerPanel": "Dp", "Dp": "Sa", "AppUpdateButton": "pilotApiJson", "InlineDestination": "inlineFilingMissingFields",
    "QueueFolderPicker": "ThemeSwitch", "CatalogueRecovery": None,
}


def replace(text, old, new, count=1):
    if text.count(old) != count:
        raise ValueError(f"Unexpected Windows error surface ({text.count(old)} vs {count}): {old[:120]}")
    return text.replace(old, new)


def message(origin, scope, text):
    return f'docPilotContext.message({origin},"{scope}",{text})'


def action(category, origin, scope):
    return f'docPilotContext.action("{category}",{origin},"{scope}")'


def display(text, category, scope, origin=None):
    return 'o.jsxs(o.Fragment,{children:[' + text + ',' + action(category, origin or text, scope) + ']})'


def bind_direct_errors(section):
    # Only the immediate failing response belongs to the thrown error.
    pattern = r'(if\s*\(\s*!(response|r)\.ok\s*\)\s*throw )(?:new )?Error\(([^;\n]*?)\);'
    return re.sub(pattern, lambda m: m[1]+'docPilotContext.bind(Error('+m[3]+'),'+m[2]+');', section)


def patch_section(name, section):
    section = bind_direct_errors(section)

    def swap(old, new, count=1):
        nonlocal section
        section = replace(section, old, new, count)

    def wrap_setter(setter, cause, expression, scope, count=1):
        swap(setter+'('+expression+')', setter+'('+message(cause,scope,expression)+')', count)

    def wrap_child(expression, category, scope, count=1, origin=None):
        swap('children:'+expression+'}', 'children:'+display(expression, category, scope, origin)+'}', count)

    # Each setter here is an error-only value. Success, selection and loading states
    # remain plain React state and do not display a support action.
    simple = {
        "Np": ("a", "s", "application", "settings", [("x","String(x)",1),("T","T instanceof Error?T.message:String(T)",1),("f","String(f)",2),("T","String(T)",1)]),
        "Cp": ("a", "s", "application", "settings", [("g","String(g)",1),("g","g instanceof Error?g.message:String(g)",1),("x","String(x)",2),("w","String(w)",1)]),
        "Ep": ("m", "c", "storage", "settings", [("D","String(D)",1),("y","y instanceof Error?y.message:String(y)",2),("R","R instanceof Error?R.message:String(R)",1)]),
        "Tp": ("s", "i", "application", "settings", [("S","String(S)",1),("_","_ instanceof Error?_.message:String(_)",1)]),
        "Lp": ("d", "u", "application", "history", [("g","g instanceof Error?g.message:String(g)",1)]),
    }
    if name in simple:
        setter, value, category, scope, paths = simple[name]
        for variable, expression, count in paths:
            wrap_setter(setter,variable,expression,scope,count)
        pattern = ('className:"pilot-alert error",role:"alert",children:' if name=="Lp" else 'className:"banner-error",children:')
        swap(pattern+value+'}', pattern+display(value,category,scope)+'}')
        return section

    if name == "docPilotWorkflowLog":
        swap(' docPilotSupport.workflow(event,data);',' const ticket=docPilotSupport.workflow(event,data);')
        swap(' }catch{}\n}', ' }catch{}\n return ticket;\n}')

    elif name == "kp":
        for variable,count in [("E",2),("he",1)]:
            wrap_setter("Mt",variable,f"String({variable})","document",count)
        # The existing completion log and automatic capture yield one occurrence.
        swap('  docPilotWorkflowLog("filing.error",','  const occurrence=docPilotWorkflowLog("filing.error",')
        old = 'else Mt(error.message||String(error));'
        swap(old, 'else Mt('+message('error.supportReported?error:(occurrence||error)','filing','error.message||String(error)')+');')
        wrap_setter('Mt','error','error.message||String(error)','archive')
        swap('children:Il||"Chargement…"', 'children:Il?'+display('Il','application','document')+':"Chargement…"')
        wrap_child("Il","application","document")
        wrap_child("l.error_message","unknown","document",origin="l")

    elif name == "DocDiagnostics":
        wrap_setter("setError","e","e.message","document",2)
        wrap_child("error","application","document")
        anchor='o.jsx("small",{children:message.action})'
        swap(anchor,anchor+',["ai_connection","processing_error","filing_error"].includes(message.code)&&'+
             'docPilotContext.action(message.code==="ai_connection"?"network":"unknown",message,message.code==="filing_error"?"filing":"document")')
        anchor='...info.messages.map(message=>'
        swap(anchor,'info.messages.some(item=>["date_missing","date_conflict","amount_missing","currency_missing","supplier_missing","company_missing"].includes(item.code))&&'+
             action("document","info","document")+','+anchor)

    elif name in {"SyncDashboard","ProcessingStatus"}:
        scope="sync" if name=="SyncDashboard" else "import"
        wrap_setter("setError","e","e.message",scope)
        wrap_child("error","network" if name=="SyncDashboard" else "application",scope)
        if name == 'SyncDashboard':
            anchor='o.jsx("small",{children:file.message})'
            swap(anchor,anchor+',["missing","unavailable"].includes(file.state)&&'+action("storage","file","sync"))

    elif name == "WorkspaceGate":
        wrap_setter("setError","e","e.message","archive",3)
        anchor='!info?.ready&&o.jsx("small"'
        swap(anchor,'(error||info?.ready===false)&&'+action("storage","error||info","archive")+','+anchor)

    elif name == "ArchiveVerificationErrors":
        swap('  if (!examples.length) return null;\n  const total = Number(state.scan_errors) || examples.length;',
             '  const total = Number(state?.scan_errors) || examples.length;\n  if (!total) return null;')
        anchor='o.jsx("ul", {children: examples.map('
        swap(anchor,action("storage","state","archive")+',\n    '+anchor)

    elif name == "DocumentArchiveScan":
        wrap_setter("setError","problem","problem.message || String(problem)","archive")
        swap('children: error}', 'children: '+display("error","storage","archive")+'}')

    elif name == "ArchiveDuplicateNotice":
        swap('children:filingArchiveCheckMessage(doc)})]','children:filingArchiveCheckMessage(doc)}),'+action("storage","doc","archive")+']')
        anchor='onArchiveChecked&&o.jsx(DocumentArchiveScan'
        swap(anchor,'!onArchiveChecked&&'+action("storage","doc","archive")+','+anchor)

    elif name == "ArchiveScanControl":
        wrap_setter('setError','error','error.message||String(error)','archive')
        wrap_child('error','storage','archive')

    elif name == "QuickFiling":
        expr='error.detail?.code==="file_exists"?"Ce nom existe déjà. Ouvrez la correction pour choisir un autre nom.":error.message||String(error)'
        swap('[doc.id]:'+expr, '[doc.id]:'+message('error','filing',expr))
        wrap_child('errors[doc.id]','unknown','filing')

    elif name == "PcInboxPanel":
        wrap_setter('setError','e','e instanceof Error ? e.message : String(e)','import',4)
        swap(r'throw new Error(detail.detail || "Le fichier n\u2019est plus accessible.");',
             r'throw docPilotContext.bind(Error(detail.detail || "Le fichier n\u2019est plus accessible."),response);')
        anchor='      error,\n'
        swap(anchor,anchor+'        !remove && '+action("document","error","import")+',\n')
        swap('role: "alert", children: error }','role: "alert", children: '+display('error','document','import')+' }')
        anchor='!!state?.errors && /* @__PURE__ */ o.jsxs("span", { children: ['
        swap(anchor,anchor+'\n        !state.running && '+action("storage","state","import")+',')


    elif name == "ScannerPanel":
        wrap_setter("setError","e","String(e)","scan",7)
        # Scanner discovery has an informational message even when healthy. Pair actual
        # failures with their React fragment and preserve the same value across rerenders.
        old=r'''    } catch {
      if (sequence === discovery.sequence) setMessage("D\xE9tection des scanners indisponible.");
'''
        swap(old,old.replace('catch {','catch (error) {').replace('setMessage("','setMessage(docPilotContext.message(error,"scan","').replace(' indisponible.");',' indisponible."));'))
        anchor='    } catch {\n      if (sequence === discovery.sequence) {\n        setPrinters'
        swap(anchor,anchor.replace('catch {','catch (error) {'))
        wrap_setter('setPrinterError','error',r'"D\xE9tection des imprimantes indisponible."','printer')
        wrap_setter('setPrinterError','e',r'e instanceof Error ? e.message : "La s\xE9lection de l\u2019imprimante a \xE9chou\xE9."','printer')
        swap('role: "alert", children: error }','role: "alert", children: '+display('error','scanner','scan')+' }')
        swap('        connection.message\n','        connection.message,\n        connection.available===false && '+action('scanner','connection','scan')+'\n')
        swap('children: scannerMessage }','children: o.jsxs(o.Fragment,{children:[scannerMessage,'
             '!(connection?.available===false) && !loading && (typeof message==="object"||scannerMissing||scanner?.available===false||state?.supported===true&&!devices.length) && '
             +action('scanner','typeof message==="object"?message:scanner||state','scan')+']}) }')
        printer=r'printerError || printers?.message || "Recherche des imprimantes Windows\u2026"'
        swap('children: '+printer+' }','children: o.jsxs(o.Fragment,{children:['+printer+','
             '(printerError||printerMissing||automaticPrinter?.offline) && '+action('printer','printerError||printers','printer')+']}) }')
        anchor='        (state?.running || sending) &&'
        swap(anchor,'        ["error","empty"].includes(state?.status) && '+action('scanner','state','scan')+',\n'+anchor)

    elif name == "Dp":
        expr='C instanceof Error?C.message:String(C)'
        wrap_setter('O','C',expr,'document',2)
        anchor='catch(Zt){docPilotWorkflowLog("import.error",'
        swap(anchor,'catch(Zt){const occurrence=docPilotWorkflowLog("import.error",')
        expr='It.name+" : "+(Zt instanceof Error?Zt.message:String(Zt))'
        swap('K.push('+expr+')','K.push('+message('Zt.supportReported?Zt:(occurrence||Zt)','import',expr)+')')
        swap('O(K.join(" · "))','O(K)')
        # Import batches can fail independently. Name and explanation remain visible
        # locally as before; each line holds its own occurrence and button.
        old='children:[L,o.jsx("button",{onClick:()=>O(null)'
        swap(old,'children:[Array.isArray(L)?L.map((entry,index)=>o.jsxs("div",{children:[entry,'+
             action("unknown","entry","import")+']},index)):L,(!Array.isArray(L)&&typeof L!=="string")&&'+action("unknown","L","import")+
             ',o.jsx("button",{onClick:()=>O(null)')
        text='"Ce dépôt contient un lien vers un PDF. Enregistrez le PDF dans Téléchargements, puis cliquez sur « Importer un fichier » et « Choisir un document »."'
        swap('O('+text+');\n    docPilotSupport.record("import.pdf_link");', 'O('+message('docPilotSupport.record("import.pdf_link")','import',text)+');')
        text='"Le navigateur n’a transmis aucun fichier. Déposez le document depuis l’Explorateur Windows ou utilisez le bouton d’import."'
        swap('docPilotSupport.record("import.empty_drop");O('+text+');','emptyDrop();')
        anchor=' const isFileDrag=event=>'
        swap(anchor,' const emptyDrop=()=>O('+message('docPilotSupport.record("import.empty_drop")','import',text)+');\n'+anchor)
        anchor=' window.addEventListener("dragover",dragOver,true);'
        swap(anchor,' window.addEventListener("docpilot-empty-drop",emptyDrop);\n'+anchor)
        anchor='return()=>{window.removeEventListener("dragover",dragOver,true);'
        swap(anchor,'return()=>{window.removeEventListener("docpilot-empty-drop",emptyDrop);window.removeEventListener("dragover",dragOver,true);')

    elif name == "AppUpdateButton":
        wrap_setter("setError","e","e.message","update")
        expr="error||state?.message||(available?'Une nouvelle version est disponible.':'Vous avez la dernière version.')"
        swap('children:'+expr+'}', 'children:o.jsxs(o.Fragment,{children:['+expr+','
             '(error||state?.status==="error")&&'+action("update","error||state","update")+']})}')

    elif name == "InlineDestination":
        wrap_setter("setError","e","e.message","filing",3)
        swap('children:[error,o.jsx("button"','children:[error,'+action("storage","error","filing")+',o.jsx("button"')

    elif name == "QueueFolderPicker":
        wrap_setter('setError','e','e.name===\'AbortError\'?"Le dossier ne répond pas. Vérifiez le chemin ou la connexion au serveur.":e.message','archive')
        wrap_setter('setError','e','e.message','archive')
        wrap_child('error','storage','archive')

    elif name == "CatalogueRecovery":
        wrap_setter('setError','e','String(e)','archive',2)
        swap('role: "alert", children: error }','role: "alert", children: '+display('error','storage','archive')+' }')
        anchor='state?.running && /* @__PURE__ */ o.jsx("progress"'
        swap(anchor,'state?.status==="error" && !error && '+action("storage","state","archive")+',\n      '+anchor)
    else:
        raise ValueError(f"No error surface defined for {name}")
    return section


def patch_surfaces(bundle):
    for name, following in NEXT.items():
        start = bundle.index('function '+name+'(')
        end = bundle.index('function '+following+'(', start+1) if following else len(bundle)
        bundle = bundle[:start] + patch_section(name,bundle[start:end]) + bundle[end:]
    # The action-update gate holds OS drags asynchronously. Dispatch its empty result to
    # the same mounted Dp handler used by an immediate drop; there must be one occurrence.
    return replace(bundle, '''docPilotSupport.record("import.empty_drop");
        tell("Le navigateur n’a transmis aucun fichier. Choisissez le PDF depuis l’Explorateur Windows.");return;''',
                   'window.dispatchEvent(new Event("docpilot-empty-drop"));return;')
