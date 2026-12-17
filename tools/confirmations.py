"""Local rule for incoming order confirmations. Executed after document_checks."""
_base_install = install
_total_label = re.compile(r"^(?:total ttc(?: gesamtbetrag)?|montant (?:total|ttc|a payer)(?: ttc)?|net a payer|total a payer|grand total|order total|total due|gesamtbetrag|gesamtsumme|endbetrag|total inkl\.? (?:mwst|tva)|totale (?:ordine|complessivo|da pagare)|total|totale)\b(?:\s+(?:in|en))?\s*[:=]?\s*")
_money_code = re.compile(r"\b(?:chf|eur|usd|gbp|sfr|frs)\b")

def confirmed_total(text):
    lines = [norm(x.replace("€"," EUR ").replace("’","'")) for x in text.splitlines() if x.strip()]
    codes = {("chf" if v in ("frs","sfr") else v) for v in _money_code.findall(" ".join(lines))}
    if len(codes)!=1:
        return None
    totals=set()
    plain=set()
    for i,line in enumerate(lines):
        m=_total_label.match(line)
        if not m:
            continue
        rest=line[m.end():]
        if (not rest or _money_code.fullmatch(rest)) and i+1<len(lines):
            rest=lines[i+1]
        rest=_money_code.sub("",rest).strip(" :.")
        if re.fullmatch(MONEY,rest):
            (plain if m[0].strip(" :") in ("total","totale") else totals).add(cents(rest))
        elif m[0].strip(" :") not in ("total","totale") and re.search(r"\d",rest):
            return None
    if totals and plain and not plain.issubset(totals):
        return None
    values=totals or plain
    if len(values)!=1 or not min(values):
        return None
    return min(values),codes.pop().upper()

def seller_signature(text):
    header=norm((text or "")[:2400])
    uid=set(re.findall(r"\b(?:ide|uid|tva|mwst)[ :]+che[- ]?(\d{3})[. '’]?(\d{3})[. '’]?(\d{3})\b",header))
    client=set(re.findall(r"\b(?:no client|kunden[- ]?nr|customer no|codice cliente)[.: ]+(\d{4,15})\b",header))
    if len(uid)==len(client)==1:
        return uid.pop(),client.pop()


def install():
    _base_install()
    from app.pipeline.decide import heuristics as h
    from app.api import documents as d
    from app.domain import Document, LegalEntity
    from sqlalchemy import select
    import docpilot_archive as ar
    import docpilot_naming40 as naming
    base=h.classify
    old_review=naming.review

    @wraps(old_review)
    def review(doc,kind):
        conf=doc.confidence or {}
        if kind=="invoice" and conf.get("order_match",{}).get("method")=="possible_order_duplicate":
            if conf.get("naming_type",{}).get("method")!="manual_document_type":
                return conf["order_match"]["detail"]
        return old_review(doc,kind)
    naming.review=review

    @wraps(base)
    def classify(session,text,layout=None):
        r=base(session,text,layout)
        if not text:
            return r
        data=r.confidence
        detected=title(text or "")
        fields=(layout or {}).get("chatgpt_fields") or {}
        is_order=detected and detected[0]=="order_confirmation"
        if is_order:
            if (separate_slip(text) or fields.get("invoice_count") not in (None,0,1)
                or fields.get("document_type") not in (None,"other","order_confirmation","supplier_document","invoice")
                or getattr(data.get("ai"),"method","")=="document_ambiguous"
                or getattr(data.get("archive"),"method","")!="title_review"):
                return r
            summary=confirmed_total(text)
            check=payment(text)
            if check is False or (check and summary and check!=summary):
                summary=None
            if summary and fields.get("currency") not in (None,"",summary[1]):
                summary=None
            if summary and fields.get("total_due") is not None:
                try:
                    if Decimal(str(fields["total_due"]).replace(",","."))!=Decimal(summary[0])/100:
                        summary=None
                except ArithmeticError:
                    summary=None
            ar.attach(r,session,dict(fields,document_type="invoice",document_subtype=None,
                      invoice_count=1,archive_route=None),text,h.FieldConfidence,LegalEntity,select)
            info=json.loads(data["archive"].detail)
            if info.get("document_type")!="invoice":
                return r
            signature=seller_signature(text)
            if (signature and r.legal_entity_id and r.creditor_id
                and getattr(data.get("legal_entity"),"method","") in ("chatgpt","footer_domain","heuristic")):
                with session.no_autoflush:
                    history=session.execute(select(Document.legal_entity_id,Document.extracted_text).where(
                        Document.creditor_id==r.creditor_id,Document.status=="FILED",
                        Document.integrity_verified.is_(True),Document.dry_run.is_(False),
                        Document.final_path.like("Factures%"),
                        Document.extracted_text.contains(signature[1])))
                    matches={party for party,body in history if seller_signature(body)==signature}
                if matches=={r.legal_entity_id}:
                    data["legal_entity"]=h.FieldConfidence(.97,"verified_order_supplier",
                        "IDE et numéro client identiques à une pièce vérifiée de ce fournisseur.")
            if summary:
                r.amount_minor,r.currency=summary
                r.amount_raw=f"{r.amount_minor//100}.{r.amount_minor%100:02d}"
                data["amount"]=data["currency"]=h.FieldConfidence(.97,"confirmation_total",
                    "Confirmation de commande traitée comme facture. Total imprimé : "+r.amount_raw+" "+r.currency)
                data["naming_type"]=h.FieldConfidence(1.,"confirmation_as_invoice","invoice")
            else:
                r.amount_minor=r.currency=r.amount_raw=None
                data["amount"]=h.FieldConfidence(0.,"document_conflict","Total ou devise à vérifier sur la confirmation.")
        if not detected:
            match_invoice_supplier(r,text,fields,session,ar,h,LegalEntity)
            verify_invoice(r,text,fields,session,ar,h,LegalEntity,layout or {})
        if not (r.amount_minor and r.currency and r.legal_entity_id and r.creditor_id and data.get("archive")):
            return r
        if json.loads(data["archive"].detail).get("document_type")!="invoice":
            return r
        # A later invoice can have a different number and date from its confirmation.
        with session.no_autoflush:
            prior=session.scalars(select(Document).where(Document.status=="FILED",
                Document.dry_run.is_(False),Document.legal_entity_id==r.legal_entity_id,
                Document.creditor_id==r.creditor_id,Document.amount_minor==r.amount_minor,
                Document.currency==r.currency))
            for other in prior:
                prev=title(other.extracted_text or "")
                was_order=bool(prev and prev[0]=="order_confirmation")
                if not (is_order or was_order):
                    continue
                same_ref=r.invoice_number and r.invoice_number==other.invoice_number
                try:
                    near=abs((datetime.fromisoformat(str(r.invoice_date))-datetime.fromisoformat(str(other.invoice_date))).days)<=60
                except ValueError:
                    near=True
                if same_ref or (bool(is_order)!=was_order and near):
                    data["order_match"]=h.FieldConfidence(0.,"possible_order_duplicate",
                        "Même montant qu’une commande ou facture déjà classée (n° "+str(other.id)+"). Vérifiez le doublon.")
                    break
        return r
    d.classify=h.classify=classify
