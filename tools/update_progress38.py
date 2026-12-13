"""The updater supplies one overall percentage. Never substitute a running animation."""
from build_beta37 import replace_one


def replace_between(source, start, stop, value):
    left = source.index(start)
    right = source.index(stop, left)
    return replace_one(source, source[left:right], value)


def patch_progress(source):
    # The mandatory dialog is shared with non-update notifications and draft protection.
    source = replace_one(source, '<progress max="100"></progress>', '')
    source = replace_one(source, 'bar=box.querySelector("progress")', 'title=box.querySelector("#docpilot-action-title")')
    source = replace_between(source, "    visible(bar,progress!==undefined);", "    visible(button,!!label);",
                             '''    const showing=Number.isFinite(progress);
    title.textContent=showing?progress+" %":"Mise à jour de DocPilot";
    title.style.cssText=showing?"margin:8px 0;color:#802440;text-align:center;font:650 56px/1.15 system-ui;font-variant-numeric:tabular-nums;letter-spacing:-.035em":"";
    status.style.cssText=showing?"margin:0 0 10px;text-align:center;font:500 17px/1.45 system-ui;color:#252935":"";
    visible(box.querySelector(".pilot-modal-actions"),!showing);
''')
    source = replace_one(source, 'function updateProgressText(state, automatic=false) {',
                         '''function updateProgressText(state, automatic=false, brief=false) {
    if (brief) {
      const phase=state?.phase || state?.status;
      const stages={checking:"Recherche de la mise à jour",downloading:"Téléchargement",
        verifying:"Vérification des fichiers",extracting:"Préparation des fichiers",
        waiting:"Fin des traitements en cours",installing:"Installation",
        restarting:"Redémarrage de DocPilot",reconnecting:"Reconnexion à DocPilot",
        retry:"Nouvel essai",complete:"Mise à jour terminée"};
      if(phase==="installing"&&!state?.phase)return "Préparation de la mise à jour";
      return stages[phase]||"Préparation de la mise à jour";
    }''')
    source = replace_between(source, "  function showMandatory(state, opening=true) {", "  function versionChanged(state) {",
                             '''  let dpPercent=0;
  function showMandatory(state, opening=true) {
    if(safeVersion(state.latest))newVersion=state.latest;
    if (state.status==="error"||state.status==="offline") {
      tell(updateProgressText(state,true),"Réessayer",()=>void progress(),undefined,opening);
      return;
    }
    if(Number.isFinite(state.percent))dpPercent=Math.max(dpPercent,Math.min(100,Math.floor(state.percent)));
    tell(updateProgressText(state,true,true), null,null,dpPercent,opening);
  }
''')
    source = replace_one(source, 'if(notice?.open)tell("Reconnexion à DocPilot en cours. Votre écran se rouvrira automatiquement.",null,null,null,false);',
                         'if(notice?.open)showMandatory({phase:"reconnecting"},false);')
    source = replace_one(source, "    mandatory=state;showMandatory(state);",
                         "    if (!mandatory) dpPercent=0;\n    mandatory=state;showMandatory(state);")
    source = replace_one(source, '      if(state.status==="error" || state.status==="retry" || (restartSeen && state.status==="current")) {',
                         '''      if(state.status==="error"){showMandatory(state,false);return;}
      if(state.status==="retry" || (restartSeen && state.status==="current")) {''')
    # When a check was launched by the user, the React dialog owns progress.
    source = replace_between(source, "   busy&&o.jsx('progress',", "   o.jsx('div',{className:'pilot-modal-actions',children:o.jsxs('div',{children:[", "")
    source = replace_one(source, " const lastStatus=N.useRef(null);", """ const lastStatus=N.useRef(null);
 const most=N.useRef(0);""")
    source = replace_one(source, " const failed=state?.status==='error'||state?.verification_status==='error';",
                         """ const failed=state?.status==='error'||state?.verification_status==='error';
 if(!busy||state.status==='checking')most.current=0;
 if(busy&&Number.isFinite(state.percent))most.current=Math.max(most.current,Math.min(100,Math.floor(state.percent)));
 if(opened&&busy&&!error&&!docPilotActionGate.updating()){
   return Ie.createPortal(o.jsx('div',{className:'pilot-modal-backdrop',children:
     o.jsxs('div',{className:'pilot-modal',role:'dialog','aria-modal':true,'aria-label':'Mise à jour de DocPilot',
       style:{textAlign:'center',width:'min(330px,calc(100vw - 32px))',padding:'32px 24px'},children:[
       o.jsx('div',{style:{color:'#802440',font:'650 56px/1.15 system-ui',fontVariantNumeric:'tabular-nums',
                    letterSpacing:'-.035em'},children:most.current+' %'}),
       o.jsx('div',{role:'status','aria-live':'polite',style:{marginTop:8,font:'500 17px/1.45 system-ui',color:'#252935'},
                    children:docPilotActionGate.updateProgressText(state,false,true)})
     ]})}),document.body);
 }""")
    return source
