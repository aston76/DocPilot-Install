"""Patch the Windows UI to distinguish the invoice check from pending Drive files."""


def _one(source, before, after):
    if source.count(before) != 1:
        raise ValueError("Expected one Windows UI hook near " + before[:65])
    return source.replace(before, after)


def _section(source, start, stop, body):
    if source.count(start) != 1 or source.count(stop) != 1:
        raise ValueError("Unexpected Windows UI section near " + start[:65])
    left = source.index(start)
    right = source.index(stop, left + len(start))
    return source[:left] + body + source[right:]


_DETAILS = r'''
function archiveWaitingForDrive(state) {
  return state?.phase === "partial" && !state.running && state.scan_online_pending > 0 &&
    state.scan_online_pending === state.scan_errors && !(state.scan_online_manual > 0);
}

function archiveProgressText(state) {
  if (state?.scan_message) return state.scan_message;
  if (state?.running) return "Vérification de l’archive en cours…";
  if (state?.scan_online_pending > 0) {
    if (state.scan_online_manual > 0) return "Consultez le détail du contrôle pour terminer la vérification.";
    return "DocPilot réessaiera automatiquement. Si l’attente persiste, vérifiez la connexion dans Synology Drive Client.";
  }
  return "Vérification de l’archive en attente.";
}

function ArchiveVerificationErrors({state}) {
  if (!state || state.running) return null;
  const examples = Array.isArray(state.scan_error_examples)
    ? state.scan_error_examples.filter(item => typeof item === "string") : [];
  const total = Number(state.scan_errors) || examples.length;
  if (!total) return null;
  const pending = Number(state.scan_online_pending) || 0;
  const other = Math.max(0, total - pending);
  const label = pending ? "Fichiers à vérifier" : "Erreurs du dernier contrôle";
  const locked = examples.some(item => /\b(?:winerror|errno) (?:5|13|32)\b|refus[ée]|verrouill|utilis[ée] par/i.test(item));
  return o.jsxs("div", {className:"dp-status-text",children:[
    state.scan_online_manual > 0 && o.jsx("span",{children:state.scan_online_manual===1?
      "1 fichier demande votre intervention. Consultez le détail ci-dessous.":
      state.scan_online_manual+" fichiers demandent votre intervention. Consultez le détail ci-dessous."}),
    other > 0 && o.jsx("span", {role:"alert",children:
      (other===1?"1 erreur de lecture. ":other+" erreurs de lecture. ")+
      (locked?"Fermez les fichiers concernés et vérifiez les droits de lecture.":"Consultez le détail ou demandez de l’aide.")}),
    o.jsxs("details", {children:[
      o.jsx("summary",{children:label+" ("+examples.length+" sur "+total+")"}),
      pending > 0 && o.jsx("p",{children:pending===1?"1 fichier en attente de Synology Drive.":pending+" fichiers en attente de Synology Drive."}),
      examples.length > 0 && o.jsx("ul",{style:{overflowWrap:"anywhere"},children:examples.map((item,index)=>o.jsx("li",{children:item},index))}),
      o.jsx("small",{children:"Journal sur ce PC · %LOCALAPPDATA%\\DocPilot\\archive.log"}),
      docPilotContext.action("storage",state,"archive")
    ]})
  ]});
}

'''


_NOTICE = '''
 if(showFilingArchiveScanNotice(doc,info)){
  const blocked=filingArchiveCheckPending(doc);
  if(compact&&!blocked)return null;
  return o.jsxs("div",{
   className:"dp-local dp-attention dp-status-text",role:blocked?"alert":"status",children:[
    !blocked&&o.jsx("span",{children:"Le contrôle des autres fichiers ne bloque pas ce document."}),
    o.jsxs("details",{children:[
      o.jsx("summary",{children:blocked?"Vérification des doublons en attente":"Voir le contrôle de l’archive"}),
      blocked&&o.jsx("span",{children:filingArchiveCheckMessage(doc)}),
      onArchiveChecked?o.jsx(DocumentArchiveScan,{docId:doc.id,onChecked:onArchiveChecked}):
        o.jsx("small",{children:info.scan_message||"Certains fichiers de l’archive restent à vérifier."}),
      !onArchiveChecked&&docPilotContext.action("storage",doc,"archive")
    ]})
  ]});
 }
'''


_UPDATE_TEXT = '''
  function updateProgressText(state, automatic=false) {
    if (!state) return "Recherche d’une mise à jour…";
    const note = typeof state.message === "string" ? state.message : "";
    if (state.status === "error") {
      if (/^(La recherche a échoué|Téléchargement interrompu|Le paquet n|Préparation impossible|Attendez la fin|La mise à jour est installée|Installation interrompue)/.test(note)) return note;
      return automatic ? "Échec de la mise à jour. DocPilot prépare un nouvel essai." :
        "Mise à jour interrompue. Vérifiez la connexion Internet et réessayez. Si le problème persiste, demandez de l’aide.";
    }
    if (state.verification_status === "error") {
      return "DocPilot fonctionne, mais la recherche de mises à jour a échoué. Vérifiez la connexion Internet et réessayez.";
    }
    const phase = state.phase || state.status;
    switch (phase) {
      case "checking": return "Recherche d’une mise à jour…";
      case "waiting": return "DocPilot attend la fin du traitement en cours avant l’installation.";
      case "retry": return "DocPilot va réessayer automatiquement.";
      case "starting": return "Préparation de la mise à jour automatique…";
      case "downloading": return /^(Téléchargement|DocPilot télécharge)/.test(note) ? note : "Téléchargement de la mise à jour…";
      case "verifying": return "Vérification des fichiers de la mise à jour…";
      case "extracting": return note.startsWith("Préparation") ? note : "Préparation des fichiers à installer…";
      case "installing": return "Installation automatique en cours. Laissez le PC allumé.";
      case "restarting": return "Installation terminée. DocPilot redémarre automatiquement.";
      case "reconnecting": return "Reconnexion à DocPilot en cours…";
      case "offline": return "Connexion indisponible. Vérifiez votre accès à Internet.";
      case "complete": return "Installation terminée.";
      case "available": return automatic ? "Préparation de l’installation automatique…" : "Une nouvelle version est disponible.";
      case "current": return automatic ? "Vérification de la version installée…" : "Vous avez la dernière version.";
      default: return "Vérification de la version installée…";
    }
  }
'''


def _update_ui(source):
    # The action gate still checks every gesture and never replays a write after restart.
    source = _one(source, "  function showMandatory(state, opening=true) {",
                  _UPDATE_TEXT + "  function showMandatory(state, opening=true) {")
    source = _section(source, '    const status = {waiting:"DocPilot attend',
                      "  function versionChanged(state)",
                      '''    const message = updateProgressText(state, true);
    tell("Mise à jour automatique"+version+". "+message+" Votre écran sera rouvert après le redémarrage.",
         null,null,Number.isFinite(state.percent)?state.percent:null,opening);
  }
''')
    source = _one(source, 'return {resume,view,scanView};',
                  'return {resume,view,scanView,updateProgressText,updating:()=>!!mandatory,reopen:()=>{if(notice&&!notice.open)notice.showModal();}};')
    source = _one(source, 'DocPilot redémarre. Votre écran sera rouvert dès que l’application répond.',
                  'Reconnexion à DocPilot en cours. Votre écran se rouvrira automatiquement.')
    source = _one(source, "if(next.status==='current'&&lastStatus.current==='installing')setOpened(false);",
                  """if(next.status==='complete'||(next.status==='current'&&lastStatus.current==='installing'&&next.verification_status!=='error'))setOpened(false);""")
    source = _one(source, "if(['installing','error'].includes(next.status)&&lastStatus.current!==next.status)setOpened(true);",
                  "if(['installing','error'].includes(next.status)&&lastStatus.current!==next.status&&!docPilotActionGate.updating())setOpened(true);")
    source = _one(source, "message:'DocPilot applique la mise à jour en arrière-plan et redémarrera automatiquement. Veuillez patienter…'",
                  "phase:'reconnecting',percent:null")
    source = _one(source, "const busy=['checking','installing'].includes(state?.status),complete=state?.status==='complete';",
                  """const busy=['checking','installing'].includes(state?.status);
 const failed=state?.status==='error'||state?.verification_status==='error';
 const detail=state?.check_error||state?.message;""")
    source = _one(source, "setOpened(true);if(!busy&&!complete)action('check')",
                  "if(docPilotActionGate.updating())return docPilotActionGate.reopen();setOpened(true);if(!busy)action('check')")
    source = _one(source, "opened&&Ie.createPortal(o.jsx('div',{className:'pilot-modal-backdrop'",
                  "opened&&!docPilotActionGate.updating()&&Ie.createPortal(o.jsx('div',{className:'pilot-modal-backdrop'")
    source = _one(source, "children:complete?'Mise à jour terminée':'Mise à jour de DocPilot'",
                  "children:'Mise à jour de DocPilot'")
    source = _one(source, "'Version installée : '+state.current+(available?' · Version disponible : '+state.latest:'')",
                  "'Version installée · '+state.current+((available||active)&&newer(state.current,state.latest)?' → '+state.latest:'')")
    source = _section(source, """   o.jsx('p',{role:error?'alert':'status','aria-live':'polite',children:o.jsxs(o.Fragment,{children:[error||state?.message""",
                      "   busy&&o.jsx('progress',{max:100,",
                      """   o.jsx('p',{role:error||failed?'alert':'status','aria-live':'polite',children:o.jsxs(o.Fragment,{children:[
     error||(state?.status==="available"&&!available?"Aucune version plus récente confirmée.":docPilotActionGate.updateProgressText(state)),
     (error||failed)&&docPilotContext.action("update",error||state,"update")
   ]})}),
   (error||failed)&&o.jsxs('details',{children:[
     o.jsx('summary',{children:'Détail pour l’assistance'}),
     failed&&typeof detail==='string'&&detail!==docPilotActionGate.updateProgressText(state)&&o.jsx('p',{children:detail}),
     o.jsx('small',{children:'Journal sur ce PC · %LOCALAPPDATA%\\\\DocPilot\\\\updater.log'})
   ]}),
""")
    source = _one(source, "active&&o.jsx('p',{children:'DocPilot redémarrera automatiquement à la fin de l’installation. Vos données et réglages sont conservés.'})",
                  "active&&state.phase!=='restarting'&&o.jsx('p',{children:'DocPilot se rouvrira automatiquement après l’installation.'})")
    source = _one(source,
                  """children:complete?o.jsx('button',{className:'pilot-primary',onClick:()=>{setOpened(false);action('dismiss')},children:'OK'}):o.jsxs('div',{children:[""",
                  """children:o.jsxs('div',{children:[""")
    return source



_GUIDANCE = r'''
function filingAdvice(raw) {
  const reason = String(raw || "").split(" Fichier · ")[0];
  if (/disque|espace (libre|sur le PC)/i.test(reason)) return ["Le PC manque de place. Libérez de l’espace.", "check"];
  if (/volumineux|limiter les téléchargements/i.test(reason)) return ["Ce fichier est trop lourd pour le récupérer ici. Connectez le PC au réseau de l’entreprise.", "check"];
  if (/accès refusé|droits de lecture|winerror 5\b/i.test(reason)) return ["DocPilot n’a pas accès au fichier. Vérifiez vos droits.", "check"];
  if (/verrouill|utilisé par|winerror 32\b/i.test(reason)) return ["Un autre programme utilise le fichier. Fermez-le.", "check"];
  if (/hors connexion|connexion|réseau|synology|synchronisation|uniquement en ligne/i.test(reason)) return ["DocPilot attend la connexion au dossier partagé.", "check"];
  if (/doublon|copie possible|vérification de l’archive/i.test(reason)) return ["DocPilot doit encore vérifier si ce document existe déjà.", "check"];
  if (/nom existe déjà|fichier existe déjà/.test(reason)) return ["Ce nom est déjà utilisé.", "filename"];
  if (/dossier|destination|chemin/i.test(reason)) return ["Le dossier de classement est à vérifier.", "folder"];
  if (/changé|rouvr|rouvrez/i.test(reason)) return ["La fiche a changé. Gardez vos corrections avant de la rouvrir.", "draft"];
  if (/délai|encore continuer/i.test(reason)) return ["Le traitement peut être en cours. Vérifiez son état avant de réessayer.", "check"];
  return ["Le traitement n’a pas abouti. Consultez le détail ou demandez de l’aide.", "help"];
}

function focusFilingField(event, field) {
  const input = event.currentTarget.closest(".pilot-detail")?.querySelector('[data-filing-field="'+field+'"]');
  if(!input)return;
  const section = input.closest("details");
  if(section)section.open=true;
  input.focus();
}

function FilingGuidance({reason,help,onCheck,onFolder,busy,field,label,id}){
  const [message,kind] = filingAdvice(reason);
  const action=field?event=>focusFilingField(event,field):
    kind==="folder"&&onFolder?onFolder:kind==="draft"?null:onCheck;
  const title=field?"Compléter":kind==="folder"&&onFolder?"Choisir le dossier":"Vérifier à nouveau";
  return o.jsxs("div",{id,className:"dp-local dp-attention dp-status-text",role:"status",children:[
    o.jsx("strong",{children:label||message}),
    o.jsxs("div",{className:"dp-buttons",children:[
      action&&o.jsx("button",{type:"button",className:"pilot-secondary",disabled:!!busy,onClick:action,children:title}),
      help
    ]}),
    !field&&reason&&reason!==(label||message)&&o.jsxs("details",{children:[
      o.jsx("summary",{children:"Voir le détail"}),o.jsx("small",{children:String(reason)})
    ]})
  ]});
}

function FilingNextStep({doc,reasons,remote,field,onCheck,busy,hasDraft}){
  const id="filing-detail-blockers";
  if (archiveDuplicateConfirmed(doc)) return o.jsx("span",{id,children:"Doublon détecté. Vérifiez la copie existante."});
  if (hasDraft) return o.jsx("span",{id,children:"Reprenez votre brouillon pour continuer."});
  if (!remote || remote.interrupted || !remote.configured) {
    const label=!remote?"Connexion au dossier à vérifier.":remote.interrupted?
      "Synology Drive est hors connexion.":"DocPilot ne trouve pas le dossier de travail.";
    return o.jsx(FilingGuidance,{id,reason:label,label,onCheck,busy,help:docPilotContext.action("storage",doc,"archive")});
  }
  if (filingArchiveCheckPending(doc)) {
    const reason=filingArchiveCheckMessage(doc);
    return o.jsx(FilingGuidance,{id,reason,onCheck,busy,help:docPilotContext.action("storage",doc,"archive")});
  }
  return o.jsx(FilingGuidance,{id,reason:reasons[0],label:reasons[0],field,busy});
}

function quickFilingReason(doc){
  const kind = archiveDocumentInfo(doc).document_type || "invoice";
  const fields=inlineFilingMissingFields(doc,kind);
  if (fields.length && fields[0]!==doc.error_message) return "À compléter · "+fields[0]+".";
  if (doc.error_message) return filingAdvice(doc.error_message)[0];
  if (!doc.proposed_path) return "Choisissez un dossier pour classer ce document.";
  return "Vérifiez les informations du document.";
}

'''


def _filing_ui(source):
    source = _one(source, "function detailFilingSameProposal(", _GUIDANCE+"function detailFilingSameProposal(")
    for hook, field in (
        ('"Fournisseur",o.jsxs("select",{value:h,', "supplier"),
        ('"Société destinataire",o.jsxs("select",{value:p,', "company"),
        ('o.jsx("input",{type:"date",value:w,onChange:E=>{var je;', "date"),
        ('"Total à payer",o.jsx("input",{disabled:!archiveMonetary(Ak),', "amount"),
        ('"Devise",o.jsx("select",{disabled:!archiveMonetary(Ak),', "currency"),
        ('o.jsx("input",{id:"pilot-custom-filename",', "filename"),
        ('o.jsx("input",{value:filingVisiblePath,', "folder"),
    ):
        source = _one(source, hook, hook.replace('",{', '",{"data-filing-field":"'+field+'",', 1))
    source = _one(source, 'const archiveCheckIncomplete=filingArchiveCheckPending(l)&&!archiveDuplicateConfirmed(l);',
                  '''const missingField=!(h||L.trim())?"supplier":!(p||I.trim())?"company":!archiveMonetary(Ak)?null:
   !w?"date":!c.trim()?"amount":!_?"currency":null;
 const chooseFolder=We?Uc:event=>focusFilingField(event,"folder");''')
    source = _one(source, 'else if(remoteState.interrupted)filingBlockers.push("Synology Drive hors connexion. Vous pouvez garder le brouillon.");',
                  '''else if(remoteState.interrupted)filingBlockers.push("Synology Drive est hors connexion.");
 else if(!remoteState.configured)filingBlockers.push("Dossier de travail à vérifier.");''')
    source = _one(source, 'setFilingRechecking(true);Mt(null);\n  try{\n   const fresh=await F.document(l.id);',
                  '''setFilingRechecking(true);Mt(null);
  try{
   const remote=await dpConnection(l.id).catch(()=>null);
   setRemoteState(remote);
   if(!remote || remote.interrupted || !remote.configured)return;
   const fresh=await F.document(l.id);''')
    source = _section(source, 'filingBlockers.length>0&&o.jsx("p",{id:"filing-detail-blockers"',
                      'o.jsx("button",{className:"pilot-primary pilot-full",disabled:Tn||filingRechecking',
                      '''filingBlockers.length>0&&o.jsx(FilingNextStep,{
   doc:l,reasons:filingBlockers,remote:remoteState,field:missingField,onCheck:recheckFilingArchive,
   busy:filingRechecking||Tn||R,hasDraft:draft&&!resumed}),''')
    source = _section(source, 'Il&&o.jsx("div",{className:"pilot-alert error",role:"alert",children:o.jsxs(o.Fragment,{children:[Il,',
                      'o.jsx(ArchiveDuplicateNotice,{doc:l,onOpenOriginal,',
                      '''(Il||l.error_message&&!archiveDuplicateConfirmed(l))&&o.jsx(FilingGuidance,{
   reason:Il||l.error_message,onCheck:bs?recheckFilingArchive:null,onFolder:bs?chooseFolder:null,busy:Tn||R||filingRechecking,
   help:Il?docPilotContext.action("application",Il,"document"):docPilotContext.action("unknown",l,"document")
  }),''')

    # The queue already has an Open / Correct action. Show one reason next to it,
    # keep secondary diagnostics and file paths collapsed, never retry a write.
    source = _section(source, '!dpDraft(doc)&&!archiveDuplicateFound(doc)&&doc.status==="TO_VALIDATE"&&(quickFilingReady(doc)?',
                      '   doc.status!=="DUPLICATE"&&o.jsx(DocDiagnostics,{doc,onChanged})',
                      '''!dpDraft(doc)&&!archiveDuplicateFound(doc)&&doc.status==="TO_VALIDATE"&&o.jsxs("details",{
     children:[o.jsx("summary",{children:doc.proposed_path?"Modifier le dossier ici":"Choisir le dossier ici"}),
       o.jsx(InlineDestination,{doc,onChanged,simulation})]}),
    !dpDraft(doc)&&!archiveDuplicateFound(doc)&&doc.status==="TO_VALIDATE"&&!quickFilingReady(doc)&&!errors[doc.id]&&
      o.jsx("small",{role:"status",children:quickFilingReason(doc)})]}),
''')
    source = _one(source, 'o.jsx(ArchiveDuplicateNotice,{doc,onOpenOriginal:onOpen})',
                  'o.jsx(ArchiveDuplicateNotice,{doc,onOpenOriginal:onOpen,compact:true})')
    source = _one(source, 'function ArchiveDuplicateNotice({doc,onArchiveChecked,onOpenOriginal})',
                  'function ArchiveDuplicateNotice({doc,onArchiveChecked,onOpenOriginal,compact})')
    source = _one(source, 'children:"Contrôle des doublons à reprendre"}),o.jsx("span",{children:filingArchiveCheckMessage(doc)}),docPilotContext.action("storage",doc,"archive")',
                  '''children:"DocPilot doit encore vérifier les doublons."}),
   !compact&&onOpenOriginal&&o.jsx("button",{type:"button",className:"pilot-secondary",onClick:()=>onOpenOriginal(doc.id),children:"Ouvrir / corriger"}),
   docPilotContext.action("storage",doc,"archive")''')
    source = _one(source, 'errors[doc.id]&&o.jsx("p",{className:"pilot-alert error",role:"alert",children:o.jsxs(o.Fragment,{children:[errors[doc.id],docPilotContext.action("unknown",errors[doc.id],"filing")]})})',
                  '''errors[doc.id]&&o.jsx(FilingGuidance,{reason:errors[doc.id],help:docPilotContext.action("unknown",errors[doc.id],"filing")})''')
    source = _section(source, '  !ready&&o.jsx("small",{role:"alert",children:"Validation bloquée : "',
                      '  o.jsx("button",{className:"pilot-primary",disabled:busy||!ready',
                      '''  reasons.length>0&&o.jsxs("details",{children:[o.jsx("summary",{children:"Détail de l’analyse"}),o.jsx("small",{children:reasons.join(" ")})]}),
''')
    source = _one(source, 'error&&o.jsxs("p",{className:"pilot-alert error",role:"alert",children:[error,docPilotContext.action("storage",error,"filing"),o.jsx("button",{className:"pilot-secondary",disabled:busy,onClick:load,children:"Actualiser la proposition"})]})',
                  '''error&&o.jsx(FilingGuidance,{reason:error,busy,onCheck:load,onFolder:proposal?()=>setPickerOpen(true):load,
   help:docPilotContext.action("storage",error,"filing")})''')
    source = _one(source, '''children:"Action requise · le traitement est terminé"''', '''children:"À vérifier"''')
    source = _one(source, 'return o.jsxs("div",{className:"pilot-diagnostic",role:"alert",children:[o.jsx("strong",{children:"À vérifier"})',
                  '''return o.jsxs("details",{className:"pilot-diagnostic",children:[o.jsx("summary",{children:dates.length&&!doc.invoice_date?"Voir les dates proposées":"Détail de l’analyse"})''')
    source = _one(source, '"Scan de l’archive en cours…" : "Relancer le scan de l’archive"',
                  '"Vérification en cours…" : "Reprendre le contrôle"')
    source = _one(source, '"Scan SHA en cours…":"Actualiser le scan SHA"',
                  '"Vérification en cours…":"Reprendre le contrôle"')
    source = _section(source, 'o.jsx("strong",{children:"Fichier identique présent dans l’archive vérifiée"})',
                      'o.jsxs("details",{children:[o.jsx("summary",{children:"Source de la vérification"})',
                      '''o.jsx("strong",{children:"Ce document est déjà classé. Classement bloqué."}),
   o.jsxs("details",{children:[o.jsx("summary",{children:"Voir l’emplacement de la copie"}),
    ...info.matches.map(path=>o.jsx("b",{children:path},path))]}),''')
    return source


def patch_ui(source):
    source = _update_ui(source)
    source = _section(source, "function ArchiveVerificationErrors({state})",
                      "function DocumentArchiveScan(", _DETAILS)
    source = _section(source, "if(showFilingArchiveScanNotice(doc,info))",
                      "if(!info.matches?.length){const reason=archiveSemanticDuplicateReason(doc);", _NOTICE)

    # Observe automatic retries without issuing another scan. A manual restart
    # supersedes any in-flight GET; stale responses cannot overwrite its result.
    source = _one(source, "const session = {active: true, timer: null};",
                  "const session = {active: true, timer: null, sequence: 0};")
    source = _one(source, "session.load = async (restart = false, observedScan = false) => {",
                  """session.load = async (restart = false, observedScan = false) => {
      window.clearTimeout(session.timer);
      const sequence = ++session.sequence;""")
    source = _one(source, '''if (!session.active) return;
        if (!["blocked","partial","error"].includes(result.phase))''',
                  '''if (!session.active || sequence !== session.sequence) return;
        if (!["blocked","partial","error"].includes(result.phase))''')
    source = _one(source, '''} else if (restart || observedScan || result.verification_complete) {
          await checked.current();
        }
      } catch (problem) {
        if (session.active) {''',
                  '''} else {
          const changed = session.lastScan && session.lastScan !== result.last_scan;
          session.lastScan = result.last_scan;
          if (result.phase === "partial" && result.scan_online_pending > 0) {
            session.timer = window.setTimeout(() => session.load(), 30000);
          }
          if (restart || observedScan || result.verification_complete || changed) await checked.current();
        }
      } catch (problem) {
        if (session.active && sequence === session.sequence) {''')
    source = _one(source, "    o.jsx(ArchiveVerificationErrors, {state}),",
                  '''    state && !state.running && o.jsx("p",{children:archiveProgressText(state)}),
    o.jsx(ArchiveVerificationErrors, {state}),''')

    source = _one(source, 'children: state.total_files == null ? "Recherche des fichiers…"',
                  'children: state.total_files == null || state.percent == null ? archiveProgressText(state)')

    # Scheduled Drive retries alone are not a new support incident.
    source = _one(source, 'if (!count && state.status !== "error") { observe("archive", null);',
                  'if ((!count || archiveWaitingForDrive(state)) && state.status !== "error") { observe("archive", null);')

    # Keep the same information on the dashboard and in the full archive view.
    source = _one(source, '!complete?"Contrôle de l’archive incomplet"',
                  'archiveWaitingForDrive(a)?"En attente de Synology Drive":!a.running&&a.scan_online_manual>0?"Archive à vérifier dans Détails et contrôles":!complete?"Contrôle de l’archive incomplet"')
    source = _one(source, 'total?total+(total===1?" fichier non vérifié":" fichiers non vérifiés"):""',
                  '''archiveWaitingForDrive(status?.archive)?total+(total===1?" fichier en attente":" fichiers en attente")+" · Nouvel essai automatique":
      total&&!status?.archive?.running?total+(total===1?" fichier non vérifié":" fichiers non vérifiés"):""''')
    source = _one(source, '''!complete?"Vérifiez les doublons sur chaque fiche. ":"")''',
                  '''!complete?"DocPilot vérifie aussi les doublons sur chaque fiche. ":"")''')
    source = _one(source, '''   ...moved.map(d=>button("Emplacement à vérifier · #''',
                  '''   status?.archive&&o.jsx("span",{children:archiveProgressText(status.archive)}),
   o.jsx(ArchiveVerificationErrors,{state:status?.archive}),
   ...moved.map(d=>button("Emplacement à vérifier · #''')
    source = _one(source,
                  '''(state.running?"Scan en cours…":state.scan_message||"Scan automatique en attente")+(state.scan_errors?" · "+state.scan_errors+" erreur(s) de vérification":"")''',
                  'archiveProgressText(state)')
    source = _one(source, '''" fichiers vérifiés · "+state.percent+" %"):"Le scan démarre automatiquement après vérification du dossier. Les fichiers uniquement en ligne restent à vérifier."''',
                  '''" fichiers parcourus"+(state.percent==null?"":" · "+state.percent+" %")):null''')
    return _filing_ui(source)
