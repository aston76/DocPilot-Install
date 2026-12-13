"""Patch the beta 39 filing form, preserving validation and the existing API."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def patch_ui(src):
    def change(before, after, count=1):
        nonlocal src
        if src.count(before) != count:
            raise ValueError("Unexpected naming hook near " + before[:75])
        src = src.replace(before, after)

    def replace_region(begin, end, after):
        if src.count(begin) != 1:
            raise ValueError("Ambiguous naming section near " + begin[:75])
        start = src.index(begin)
        change(src[start:src.index(end, start + len(begin))], after)

    # Keep old drafts readable. Explicit approval of a conflict never survives reload.
    change('const [draftVersion,changeVersion]=N.useState(0),',
           '''const [nameMode40,setNameMode40]=N.useState("keep"),[typeApproval40,setTypeApproval40]=N.useState("");
 const [draftVersion,changeVersion]=N.useState(0),''')
    change('async function saveArchiveDocumentType(id,kind,subtype){',
           'async function saveArchiveDocumentType(id,kind,subtype,confirmType=false){')
    change('JSON.stringify({document_type:kind,document_subtype:subtype||null})',
           'JSON.stringify({document_type:kind,document_subtype:subtype||null,...(confirmType?{confirm_type:true}:{})})')
    change('await saveArchiveDocumentType(l.id,Ak,As);',
           'await saveArchiveDocumentType(l.id,Ak,As,confirmed40);')
    change('...(y?{proposed_filename:Fe.trim()||null}:{}),', '...name40.payload,')
    change('eo=jp(Fe)||l.automatic_filename||l.proposed_filename||"Nom automatique.pdf";',
           '''name40=dpName40Plan(l,Ak,nameMode40,Fe);
 const review40=dpName40Review(l);
 const approvalKey40=kind=>JSON.stringify([l.id,review40,kind]);
 const confirmed40=!!review40&&typeApproval40===approvalKey40(Ak);
 const changeName40=(mode,value)=>{setNameMode40(mode);Pe(value);D(mode!=="keep")};
 function rename40(){
   if(nameMode40!=="custom")changeName40("custom",name40.stem);
   window.requestAnimationFrame(()=>focusDetail("filename"));
 }
 function chooseType40(kind){
   Ask(kind);Aset("");
   setTypeApproval40(review40&&kind!==archiveDocumentInfo(l).document_type?approvalKey40(kind):"");
 }
 function analyze40(){
   if(Tn||R||filingRechecking)return;
   if((filingDraft!==persistedDraft||te||L.trim()||I.trim())&&
      !window.confirm("Réanalyser le document remplacera les informations et le dossier que vous venez de modifier. Continuer ?"))return;
   return Vc();
 }''')
    change('filename:Fe,customName:y};', 'filename:Fe,customName:y,nameMode40};')
    change('Pe(value.filename);D(value.customName);setPreparedDestination(null);',
           '''Pe(value.filename||"");D(!!value.customName);
  setNameMode40(["custom","original","auto","keep"].includes(value.nameMode40)?value.nameMode40:
    value.customName?(value.filename?"custom":"auto"):"keep");
  setTypeApproval40("");setPreparedDestination(null);''')
    # Reanalysis may change the type, but must not discard an explicit choice of name.
    change('const E=await F.reanalyze(l.id);i(E),',
           '''const E=await F.reanalyze(l.id);setTypeApproval40("");i(E),''')
    change(r'''Pe(E.filename_is_custom?(E.proposed_filename||"").replace(/\.pdf$/i,""):""),D(!1);const[he,je]''',
           '''O(""),ee("");
  if(nameMode40==="keep"&&l.filename_is_custom&&l.proposed_filename){
    changeName40("custom",dpName40Plan(l,Ak).stem);
  }
  const[he,je]''')
    change(' if(!l||Tn||filingBlockers.length)return;', ' if(!l||Tn||R||filingRechecking||filingBlockers.length)return;')
    change(' const draft=dpDraft(l);',
           ''' if(review40&&!confirmed40)filingBlockers.push("Confirmez le type de document.");
 if(name40.error)filingBlockers.push(name40.error);
 const draft=dpDraft(l);''')
    change(' const missingField=!(h||L.trim())?', ' const infoMissing40=!(h||L.trim())?')
    change(' const chooseFolder=We?', ''' const missingField=infoMissing40||(review40&&!confirmed40?"kind":name40.error?"filename":null);
 const chooseFolder=We?''')
    change('  if(missingField){\n   const field={supplier:',
           '''  if(missingField==="kind")return flow.stop(1,"Vérifiez le type du document.","Vérifier le type",()=>focusDetail("kind"),"review");
  if(missingField==="filename")return flow.stop(1,name40.error,"Renommer",rename40);
  if(missingField){
   const field={supplier:''')
    change('filename:()=>{D(true);window.requestAnimationFrame(()=>focusDetail("filename"))},','filename:rename40,')
    change('disabled:Tn||filingRechecking||filingBlockers.length>0,','disabled:Tn||R||filingRechecking||filingBlockers.length>0,')
    change('return dpFilingFlow.begin(l,{','return dpFilingFlow.begin({...l,proposed_filename:name40.name||l.proposed_filename},{')
    change('  flow.at(1,l);','  flow.at(1,{...l,proposed_filename:name40.name||l.proposed_filename});')

    # A type change or correction can alter the generated name. Show the server
    # result and require a second explicit validation before writing a different file.
    change('  if(!savedPath||savedPath!==filingVisiblePath){',
           '''  const returnedName40=corrected.proposed_filename||"";
  if(!returnedName40||returnedName40!==name40.name||dpName40Review(corrected)){
   Ml(false);
   if(dpName40Review(corrected)){
     setTypeApproval40("");
     flow.stop(1,"Le type du document reste à confirmer.","Vérifier le type",()=>focusDetail("kind"),"review");
   }else if(!returnedName40||nameMode40==="custom"||nameMode40==="original"){
     flow.stop(1,"Le nom choisi n’a pas été enregistré. Vérifiez-le avant de classer.","Renommer",rename40);
   }else{
     changeName40("keep","");
     flow.stop(1,"Vérifiez le nouveau nom avant de classer.","Vérifier le nom",()=>focusDetail("name"),"review");
   }
   n();return;
  }
  if(!savedPath||savedPath!==filingVisiblePath){''')

    # A pending review cannot be bypassed from the list, including when the
    # document was refreshed between rendering and the user's click.
    change(' if(dpDraft(doc))return false;const needsCheck=true;',
           ' if(dpDraft(doc)||doc.confidence?.naming_review?.detail)return false;const needsCheck=true;')
    change('const ready=doc.status==="TO_VALIDATE"&&!dpDraft(doc)&&',
           'const ready=doc.status==="TO_VALIDATE"&&!dpName40Review(doc)&&!dpDraft(doc)&&')
    change(' if(flow&&archiveDuplicateConfirmed(current))flow.duplicate(current);',
           ''' if(flow&&archiveDuplicateConfirmed(current))flow.duplicate(current);
 if(current.confidence?.naming_review?.detail&&(quick||current.confidence.naming_review.detail!==doc.confidence?.naming_review?.detail))
   throw Error("Le type du document doit être confirmé. Ouvrez la fiche.");''')
    change('function quickFilingReason(doc){',
           '''function quickFilingReason(doc){
  if(doc.confidence?.naming_review?.detail)return "Vérifiez le type du document dans la fiche.";''')
    change('      if (archiveDuplicateConfirmed(d)) return duplicate(d);',
           '''      if (archiveDuplicateConfirmed(d)) return duplicate(d);
      if (dpName40Review(d)) return stop(1,"Le type du document est à vérifier.","Ouvrir la fiche",actions.inspect,"review");''')

    # Include the empty option in the keyed child list (React development validation).
    change('o.jsx("option",{value:"",children:"Choisir la devise"}),...["CHF"',
           'o.jsx("option",{value:"",children:"Choisir la devise"},"empty"),...["CHF"')

    # The type and target filename stay in view even with the other fields collapsed.
    change('bs?"Confirmer le dossier":"Classement"', 'bs?"Vérifier avant de classer":"Classement"')
    change('l.final_filename||l.proposed_filename||l.original_filename',
           'l.final_filename||(bs&&name40.name)||l.proposed_filename||l.original_filename')
    replace_region('o.jsx("p",{className:"pilot-review-intro",children:l.proposed_path?',
                   'o.jsxs("details",{className:"pilot-review-options",open:!h',
                   '''o.jsx(DocPilotName40,{doc:l,kind:Ak,plan:name40,mode:nameMode40,value:Fe,
     review:review40,confirmed:confirmed40,busy:Tn||R||filingRechecking,analyzing:R,
     onKind:chooseType40,onConfirm:()=>setTypeApproval40(approvalKey40(Ak)),
     onAnalyze:analyze40,onChoose:changeName40,onRename:rename40}),''')
    replace_region('o.jsx("button",{className:"pilot-secondary pilot-reanalyze",disabled:R||Tn,onClick:Vc,',
                   'Ak==="customs_invoice"&&o.jsxs("label",',
                   'o.jsxs("div",{className:"pilot-simple-fields",children:[')
    replace_region('o.jsxs("details",{className:"pilot-review-options",children:[o.jsx("summary",{children:"Personnaliser le nom du fichier"})',
                   'o.jsxs("div",{className:"pilot-destination",children:[o.jsx("span",{children:"Dossier proposé"})', '')
    change('o.jsx("small",{children:l.proposed_filename||""}),preparedIsCurrent', 'preparedIsCurrent')

    style = json.dumps((HERE / "naming_ui40.css").read_text(encoding="utf8").rstrip()+"\n\n", ensure_ascii=False)
    script = (HERE / "naming_ui40.js").read_text(encoding="utf8")
    return ('const dpNameStyle40=document.createElement("style");dpNameStyle40.textContent=' +
            style + ';document.head.appendChild(dpNameStyle40);\n' + script + '\n' + src)


def filing_fixture():
    """Supply the new React bindings to the unchanged beta 39 scenario and assertions."""
    source = (HERE / "test_filing39.cjs").read_text(encoding="utf8")
    before = '  section("const dpFilingFlow =",'
    if source.count(before) != 1:
        raise ValueError("Unexpected filing test harness")
    return source.replace(before, '''  section("function dpName40Review(", "function DocPilotName40("),
  "const R=false,filingRechecking=false,confirmed40=false,nameMode40='keep';",
  "const name40=dpName40Plan(l,Ak,nameMode40,'');",
''' + before)


if __name__ == "__main__":
    import sys
    target = Path(sys.argv[1])
    if target.name != "test_filing40.cjs":
        raise ValueError("Expected test_filing40.cjs inside the build directory")
    target.write_text(filing_fixture(), encoding="utf8")
