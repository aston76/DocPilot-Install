# Invoice labels followed by an issue date are stronger than inferred line labels.
_old_header=invoice_header
_before_reference=install
def dated_invoice(text):
    if not text or title(text) or separate_slip(text):
        return None
    refs=re.findall(r"(?im)^[ \t]*facture[ \t]+n[°ºo.]?[ \t:]+([a-z0-9][a-z0-9./_-]{2,39})(?=[ \t]+du[ \t]+\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b|[ \t]*\r?$)",text)
    if len(set(refs))!=1 or not re.search(r'\d',refs[0]):
        return None
    return refs[0]

def product_mismatch(text):
    ref=dated_invoice(text)
    old=_old_header(text)
    if not ref or not old or old==ref:
        return None
    if re.search(r'(?im)^[ \t]*numero fattura:[ \t]*'+re.escape(old)+r'[ \t]*\r?$',text) and re.search(
        r'(?im)^[ \t]*'+re.escape(old)+r'[ \t]{2,}[^\n]{3,130}\b\d+[,.]\d{2}\b',text):
        return ref

def invoice_header(text):
    old=_old_header(text)
    return product_mismatch(text) or old or (dated_invoice(text) if not re.search(r'(?i)\b(?:avoir|pro.forma|rappel|acompte|devis)\b',text) else None)

def install():
    _before_reference()
    import docpilot_naming40 as naming
    from app.api import documents as d
    previous=naming.review
    oldout=d._to_out
    def resolved(doc):
        mark=(doc.confidence or {}).get("invoice2data") or {}
        return mark.get("method")=="document_conflict" and doc.invoice_number and product_mismatch(doc.extracted_text or "")==str(doc.invoice_number)
    class CleanView:
        def __init__(self,doc):
            self.source=doc
            self.confidence={k:v for k,v in doc.confidence.items() if k!="invoice2data"}
        def __getattr__(self,key):
            return getattr(self.source,key)
    def review(doc,kind):
        return previous(CleanView(doc) if resolved(doc) else doc,kind)
    naming.review=review
    @wraps(oldout)
    def out(session,doc):
        result=oldout(session,doc)
        if resolved(doc):
            result.confidence=dict(result.confidence or {},invoice2data=dict(score=.95,method="invoice2data",detail="Numéro confirmé dans le titre daté."))
        return result
    d._to_out=out
