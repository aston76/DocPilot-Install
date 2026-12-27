"""Patch the beta 49 invoice review in the Windows package, retaining unrelated checks."""

import marshal
from pathlib import Path
import struct
import zlib

from build_beta37 import replace_one

HERE = Path(__file__).parent

# Keep the detector's evidence. Store explicit, value-bound consent separately.
# The original handler commits both the value and this confirmation together.
CONFIRM = """
def record_invoice_confirmation50(d, doc, payload, session):
    confirmation = getattr(payload, "confirm_invoice_number", None)
    provided = "invoice_number" in payload.model_fields_set
    number = (payload.invoice_number or "").strip() if provided else None
    confidence = dict(doc.confidence or {})
    key = "invoice2data_confirmation"
    previous = confidence.get(key, {})
    if confirmation is not None:
        mark = confidence.get("invoice2data", {})
        if (not number or confirmation != number or not mark
                or d._archive.info(doc).get("document_type") != "invoice"
                or (mark.get("method") not in ("document_conflict", "document_ambiguous")
                    and confidence.get("invoice_number", {}).get("method") != "invoice2data")):
            raise d.HTTPException(422, "Vérifiez le numéro de facture avant de le confirmer.")
        confidence[key] = {"score": 1., "method": "manual_invoice_number", "detail": number}
        doc.confidence = confidence
        d.log_event(session, "field_corrected", document_id=doc.id, field="invoice_number",
                    old_value=doc.invoice_number, new_value=number, detail={"source": "manual_invoice_number"})
    elif previous and provided and number != previous.get("detail"):
        confidence.pop(key)
        doc.confidence = confidence

"""


def naming(code):
    source = (HERE / "naming42.py").read_text(encoding="utf8")
    source = replace_one(
        source,
        "        category = d._archive.category(kind_for(doc))",
        """        category = d._archive.category(kind_for(doc))
        from order_history import category_for
        category = category_for(doc,d._archive,path,category,session)""",
    )
    if compile(source, code.co_filename, "exec") != code:
        raise ValueError("Unexpected beta 49 naming handler")
    source = replace_one(
        source,
        '        if "proposed_filename" not in payload.model_fields_set and legacy(doc):',
        """        record_invoice_confirmation50(d, doc, payload, session)
        if "proposed_filename" not in payload.model_fields_set and legacy(doc):""",
    )
    return compile(source + CONFIRM, code.co_filename, "exec")


def detector(code):
    # Preserve all nested detector versions and the bundled invoice2data parser.
    (previous,) = [x for x in code.co_consts if isinstance(x, bytes)]
    license_text, parser, _ = [x for x in code.co_consts if isinstance(x, str)]
    source = "import marshal\nexec(marshal.loads(" + repr(previous) + "))\n"
    source += (
        "_license_i2d="
        + repr(license_text)
        + "\n_i2d={}\nexec("
        + repr(parser)
        + ',_i2d)\n_i2d_parse=_i2d["parse"]\n'
    )
    source += (HERE / "invoice48" / "detect.py").read_text(encoding="utf-8-sig")
    if compile(source, code.co_filename, "exec") != code:
        raise ValueError("Unexpected beta 49 invoice detector")
    source = replace_one(
        source,
        '    if not isinstance(ref,str) or not re.search(r"\\d",ref) or not ref[-1].isalnum():',
        """    if isinstance(ref,list):
        values={v.casefold():v for v in ref if isinstance(v,str) and valid_reference50(v)}
        if len(values)>1:
            return tuple(values.values())
        return next(iter(values.values()),None)
    return valid_reference50(ref)

def valid_reference50(ref):
    if not isinstance(ref,str) or not re.search(r"\\d",ref) or not ref[-1].isalnum():""",
    )
    source = replace_one(
        source,
        "        if any(v and str(v).casefold()!=ref.casefold()",
        """        if isinstance(ref,tuple):
            conf["invoice2data"]=h.FieldConfidence(0.,"document_conflict","Plusieurs numéros de facture imprimés. Vérifiez que le PDF contient une seule facture.")
        elif any(v and str(v).casefold()!=ref.casefold()""",
    )
    source = replace_one(
        source,
        '            return mark["detail"]',
        """            confirmed=doc.confidence.get("invoice2data_confirmation",{})
            if kind=="invoice" and not (confirmed.get("method")=="manual_invoice_number"
                    and doc.invoice_number and doc.invoice_number==confirmed.get("detail")):
                return mark["detail"]""",
    )
    return compile(source, code.co_filename, "exec")


def schema(code):
    if "DocumentUpdate" not in code.co_names or "confirm_invoice_number" in code.co_names:
        raise ValueError("Unexpected correction schema")
    # Build the extended model before the existing FastAPI route imports it.
    source = "import marshal\nexec(marshal.loads(" + repr(marshal.dumps(code)) + "))\n"
    source += "class DocumentUpdate(DocumentUpdate):\n    confirm_invoice_number: str | None = None\n"
    return compile(source, code.co_filename, "exec")


def patch_modules(pyz: bytes) -> bytes:
    patches = {"document_checks": detector, "docpilot_naming40": naming, "app.schemas": schema}
    entries = marshal.loads(pyz[struct.unpack_from("!i", pyz, 8)[0] :])
    output, table = bytearray(pyz[:12]), []
    for name, (kind, pos, size) in entries:
        data = pyz[pos : pos + size]
        if name in patches:
            code = patches.pop(name)(marshal.loads(zlib.decompress(data)))
            data = zlib.compress(marshal.dumps(code), 6)
        table.append((name, (kind, len(output), len(data))))
        output.extend(data)
    if patches:
        raise ValueError("Missing invoice modules " + repr(list(patches)))
    struct.pack_into("!i", output, 8, len(output))
    return bytes(output) + marshal.dumps(table)


def patch_ui(source: str) -> str:
    def change(before, after):
        nonlocal source
        source = replace_one(source, before, after)

    change(
        "function dpName40Review(doc) {",
        """function dpInvoiceReview50(doc,kind="invoice",value=doc?.invoice_number) {
  const confidence=doc?.confidence||{}, mark=confidence.invoice2data;
  const approved=confidence.invoice2data_confirmation;
  const number=String(value||"").trim();
  if(kind!=="invoice"||!mark||(!["document_conflict","document_ambiguous"].includes(mark.method)&&
     confidence.invoice_number?.method!=="invoice2data"))return "";
  if(approved?.method==="manual_invoice_number"&&number&&number===approved.detail)return "";
  return mark.detail||"Vérifiez le numéro de facture.";
}
function dpName40Review(doc) {""",
    )
    change(
        "  onKind,onConfirm,onAnalyze,onChoose,onRename}) {",
        "  onKind,onConfirm,onAnalyze,onChoose,onRename,numberReview50,number50}) {",
    )
    change(
        'children:"Corrigez le type ci-dessus ou confirmez votre choix."',
        'children:numberReview50?"Comparez le numéro avec le PDF et corrigez-le si nécessaire.":"Corrigez le type ci-dessus ou confirmez votre choix."',
    )
    change(
        'button("Confirmer ce type",onConfirm)',
        """numberReview50?button(number50?"Confirmer le numéro "+number50:"Saisissez un numéro",onConfirm,undefined,!number50):button("Confirmer ce type",onConfirm)""",
    )
    change(
        'children:"Type confirmé pour ce classement."',
        'children:numberReview50?"Numéro confirmé pour ce classement.":"Type confirmé pour ce classement."',
    )
    change(
        " const review40=dpName40Review(l);",
        """ const number50=String(j||"").trim(),numberReview50=dpInvoiceReview50(l,Ak,j);
 const review40=numberReview50||dpName40Review(l);""",
    )
    change(
        "JSON.stringify([l.id,review40,kind])",
        "JSON.stringify([l.id,review40,kind,numberReview50?number50:null])",
    )
    change(
        "setTypeApproval40(review40&&kind!==archiveDocumentInfo(l).document_type?",
        "setTypeApproval40(review40&&!numberReview50&&kind!==archiveDocumentInfo(l).document_type?",
    )
    change(
        "await saveArchiveDocumentType(l.id,Ak,As,confirmed40);",
        "await saveArchiveDocumentType(l.id,Ak,As,confirmed40&&!numberReview50);",
    )
    change(
        "invoice_number:j||null,currency:archiveMonetary(Ak)?_||null:null,",
        """invoice_number:j||null,currency:archiveMonetary(Ak)?_||null:null,
   ...(numberReview50&&confirmed40&&number50?{confirm_invoice_number:number50}:{}),""",
    )
    change(
        "review:review40,confirmed:confirmed40,busy:",
        "review:review40,confirmed:confirmed40,numberReview50,number50,busy:",
    )
    change(
        "open:!h||!p||archiveMonetary(Ak)&&(!w||!c||!_)",
        "open:!!numberReview50||!h||!p||archiveMonetary(Ak)&&(!w||!c||!_)",
    )
    change(
        "value:j,onChange:E=>S(E.target.value)",
        """"data-filing-field":"invoice_number",value:j,onChange:E=>{if(numberReview50)setTypeApproval40("");S(E.target.value)}""",
    )
    change(
        'filingBlockers.push("Confirmez le type de document.")',
        'filingBlockers.push(numberReview50?"Confirmez le numéro de facture.":"Confirmez le type de document.")',
    )
    change(
        'review40&&!confirmed40?"kind":name40.error?',
        'review40&&!confirmed40?(numberReview50?"invoice_number":"kind"):name40.error?',
    )
    change(
        ' if(missingField==="kind")return flow.stop(',
        """ if(missingField==="invoice_number")return flow.stop(1,"Vérifiez le numéro de facture.","Vérifier le numéro",()=>focusDetail("invoice_number"),"review");
 if(missingField==="kind")return flow.stop(""",
    )
    change(
        'flow.stop(1,"Le type du document reste à confirmer."',
        '''if(dpInvoiceReview50(corrected,Ak))flow.stop(1,"Le numéro de facture reste à confirmer.","Vérifier le numéro",()=>focusDetail("invoice_number"),"review");
     else flow.stop(1,"Le type du document reste à confirmer."''',
    )
    change(
        'if(doc.confidence?.naming_review?.detail)return "Vérifiez le type du document dans la fiche.";',
        'if(doc.confidence?.naming_review?.detail)return dpInvoiceReview50(doc)?"Vérifiez le numéro de facture dans la fiche.":"Vérifiez le type du document dans la fiche.";',
    )
    change(
        'if(dpName40Review(doc))return "Ouvrez la fiche pour confirmer le type du document. "+dpName40Review(doc);',
        'if(dpName40Review(doc))return (dpInvoiceReview50(doc)?"Ouvrez la fiche pour confirmer le numéro. ":"Ouvrez la fiche pour confirmer le type du document. ")+dpName40Review(doc);',
    )
    change(
        'if (dpName40Review(d)) return stop(1,"Le type du document est à vérifier."',
        'if (dpName40Review(d)) return stop(1,dpInvoiceReview50(d)?"Le numéro de facture est à vérifier.":"Le type du document est à vérifier."',
    )
    return source
