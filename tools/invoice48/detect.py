# Local invoice2data detector. Keep classification and filing checks independent.
_previous_install = install
def invoice_header(text):
    if not text or title(text) or separate_slip(text):
        return None
    if re.search(r"\b(?:avoir|acompte|pro[ -]?forma|note de credit|credit note|gutschrift|rappel|devis|offerte|annulee|storno|nota di credito)\b",norm(text)):
        return None
    pattern = (r"(?im)^[ \t]*(?:(?:facture|invoice|rechnung|fattura)(?:[ \t-]*(?:n[°ºor]?\.?|number|nummer|#))?|numero fattura)"
               r"[ \t:]+([a-z0-9][a-z0-9'./_-]{2,39}(?:[ \t]+/[ \t]+\d{1,12})?)[ \t]*\r?$")
    if re.search(r"(?i)no de client\s+no de facture",text):
        return None
    ref=_i2d_parse(None,"invoice_number",{"regex":pattern},text)
    if not isinstance(ref,str) or not re.search(r"\d",ref) or not ref[-1].isalnum():
        return None
    if re.fullmatch(r"\d{1,4}[./-]\d{1,2}[./-]\d{2,4}",ref):
        return None
    return ref

def install():
    _previous_install()
    from app.pipeline.decide import heuristics as h
    from app.api import documents as d
    base=h.classify
    @wraps(base)
    def classify(session,text,layout=None):
        fields=(layout or {}).get("chatgpt_fields") or {}
        ref=invoice_header(text)
        r=base(session,text,layout)
        if not ref or fields.get("invoice_count") not in (None,1) or fields.get("document_type") not in (None,"invoice","other") or fields.get("document_subtype"):
            return r
        conf=r.confidence
        if any(getattr(v,"method","") in ("document_conflict","document_ambiguous","separate_qr") for v in conf.values()):
            return r
        if not conf.get("archive"):
            return r
        info=json.loads(conf["archive"].detail)
        if info.get("document_type")!="invoice" or info.get("document_subtype"):
            return r
        if any(v and str(v).casefold()!=ref.casefold() for v in (r.invoice_number,fields.get("invoice_number"))):
            conf["invoice2data"]=h.FieldConfidence(0.,"document_conflict","Numéros de facture divergents, vérification requise.")
        elif not r.invoice_number:
            r.invoice_number=ref
            conf["invoice_number"]=h.FieldConfidence(.5,"invoice2data","Numéro lu dans le titre, à vérifier.")
            conf["invoice2data"]=h.FieldConfidence(0.,"document_ambiguous","Numéro proposé, à vérifier.")
        else:
            conf["invoice2data"]=h.FieldConfidence(.95,"invoice2data","Numéro confirmé dans le titre.")
        return r
    old_review=__import__("docpilot_naming40").review
    def review(doc,kind):
        mark=(doc.confidence or {}).get("invoice2data",{})
        if mark and (mark.get("method") in ("document_conflict","document_ambiguous") or (doc.confidence or {}).get("invoice_number",{}).get("method")=="invoice2data"):
            return mark["detail"]
        return old_review(doc,kind)
    __import__("docpilot_naming40").review=review
    d.classify=h.classify=classify
