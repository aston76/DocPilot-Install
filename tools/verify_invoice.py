def invoice_totals(body):
    body=re.sub(r"\bt\s*\.\s*t\s*\.\s*c\.?", "ttc",body)
    body=re.sub(r"(?<=\s)[*x]{2,}(?=\d)","",body)
    return re.findall(r"(?<![-\w])(?:total(?: ttc| due| a payer| a regler)?|net a payer|amount due|montant a payer|grand total|gesamtbetrag|zahlbetrag|totale da pagare|netto a pagare)\s*[: ]*\s*(chf|eur|usd|gbp)?\s*("+MONEY+r")\s*(chf|eur|usd|gbp)?\b",body)

def first_page_pair(text,r):
    body=norm(text.replace("’","'"))
    if not (re.search(r"\b(?:total|gesamtbetrag|totale)\b",body) and
            re.search(r"\b(?:net a payer|amount due|montant a payer|zahlbetrag|(?:totale|netto) da pagare)\b",body)):
        return False
    totals=invoice_totals(body)
    return (len(totals)>=2 and {cents(v) for _,v,_ in totals}=={r.amount_minor} and
            {v.upper() for a,_,b in totals for v in (a,b) if v}=={r.currency})

def verify_invoice(r,text,fields,session,ar,h,LegalEntity,layout):
    """Corroborate only values already found by the pipeline, using independent printed evidence."""
    data=r.confidence
    if not (r.invoice_date and r.invoice_number and r.amount_minor and r.currency and
            r.legal_entity_id and data.get("archive") and fields.get("invoice_count") in (None,1)):
        return
    if any(getattr(data.get(k),"method","") in ("document_conflict","document_ambiguous","separate_qr")
           for k in ("ai","invoice_date","amount","legal_entity","currency","creditor","invoice_number")):
        return
    info=json.loads(data["archive"].detail)
    if info.get("document_type")!="invoice" or info.get("document_subtype"):
        return
    party=session.get(LegalEntity,r.legal_entity_id)
    if not party or not party.active:
        return
    route=ar.resolve(party.name,"invoice")
    if not route or route.get("category")!="Factures":
        return
    panel=layout.get("amount_panel")
    boundary=layout.get("verified_page_length")
    checked_panel=False
    if isinstance(boundary,int) and 0<boundary<=len(text):
        first=text[:boundary]
        import amount_panel
        identified=amount_panel.identify(first)
        independent=(isinstance(panel,dict) and identified and tuple(panel.get(k) for k in ("ref","amount","currency"))==identified
                and identified==(str(r.invoice_number),f"{r.amount_minor//100}.{r.amount_minor%100:02d}",r.currency)
                and getattr(data.get("amount"),"method","")=="panel_review")
        paired=first_page_pair(first,r) and fields.get("total_due") is not None and fields.get("currency")==r.currency
        if ((independent or paired) and fields.get("invoice_count")==1 and fields.get("document_type")=="invoice"
                and fields.get("invoice_number")==str(r.invoice_number)
                and (boundary==len(text) or re.search(r"(?i)\b(?:pj|annexes?|attachments?|beilagen?|allegati|pieces jointes)\b",first))):
            checked_panel=bool(independent)
            text=first
    body=norm(text.replace("’","'"))
    if not re.search(r"\b(?:facture|invoice|rechnung|fattura|numero doc\.)",body):
        return
    if re.search(r"\b(?:avoir|pro[ -]?forma|note de credit|credit note|gutschrift|rappel|acompte|solde a payer)\b",body):
        return
    ref=norm(str(r.invoice_number))
    if len(ref)<3 or not re.search(r"(?<!\w)"+re.escape(ref)+r"(?!\w)",body):
        return
    refs=set(re.findall(r"\b(?:facture|invoice|rechnung|fattura)\s+(?:n(?:o|r)?\.?|number|#)\s*[:.]?\s*([a-z0-9./'-]*\d[a-z0-9./'-]*)",body))
    if refs and refs!={ref}:
        return
    if fields.get("invoice_number") and norm(str(fields["invoice_number"]))!=ref:
        return
    if fields.get("currency") and fields["currency"]!=r.currency:
        return
    if fields.get("invoice_date") and str(fields["invoice_date"])!=str(r.invoice_date):
        return
    if fields.get("total_due") is not None:
        try:
            if Decimal(str(fields["total_due"]).replace(",", "."))!=Decimal(r.amount_minor)/100:
                return
        except ArithmeticError:
            return
    def confirm(key,message):
        current=data.get(key)
        if current and current.method in ("chatgpt","issuer_review","footer_domain","heuristic","native_payment_review","explicit_total","panel_review"):
            data[key]=h.FieldConfidence(.97,"printed_invoice_verified",message)
    # The vendor name must match both catalogue and a printed domain, not only a model guess.
    domains=set(re.findall(r"@([a-z0-9-]+)\.",body)) & set(re.findall(r"\bwww\.([a-z0-9-]+)\.",body))
    names={norm(v) for v in [party.name,route.get("supplier"),*(route.get("aliases") or [])] if v}
    def domain_confirmed(name):
        key=re.sub("[^a-z0-9]","",name)
        if len(key)>=5 and key in domains:
            return True
        # A business prefix in the domain is common; require the full printed name twice.
        tokens=re.findall(r"[a-z0-9]+",name)
        while tokens and tokens[-1] in ("sa","sarl","ag","gmbh","ltd","cie","sas"):
            tokens.pop()
        if not tokens or len(tokens[-1])<5:
            return False
        pattern=r"\b"+r"[\s.-]+".join(map(re.escape,tokens))+r"\b"
        return (len(re.findall(pattern,body))>=2 and re.search(pattern,body[:550])
                and any(domain.endswith("-"+tokens[-1]) for domain in domains))
    if any(domain_confirmed(name) for name in names):
        from sqlalchemy import select
        ar.attach(r,session,dict(fields,supplier=party.name,document_type="invoice",archive_route=None),text,h.FieldConfidence,LegalEntity,select)
        confirm("legal_entity","Nom du fournisseur dans le catalogue confirmé par son adresse e-mail et son site.")
    if body.count(ref)>=2 and (refs or "numero fattura: "+ref in body):
        confirm("invoice_number","Référence de facture répétée et concordante.")
    dates=set(re.findall(r"\b(?:date de facture|invoice date|rechnungsdatum|data fattura|date)\s*:?\s+(\d{1,2})[ ./-]+([a-z]+|\d{1,2})[. /-]+(\d{4})\b",body))
    if "numero doc. data doc." in body:
        dates.update(re.findall(re.escape(ref)+r"\s*\|?\s*(\d{1,2})/(\d{1,2})/(\d{4})\b",body))
    if len(dates)==1:
        day,month,year=dates.pop()
        months="janv fevr mars avr mai juin juil aout sept oct nov dec".split()
        if month in months:
            month=str(months.index(month)+1)
        if month.isdigit() and f"{year}-{int(month):02}-{int(day):02}"==str(r.invoice_date):
            confirm("invoice_date","Date imprimée sous le libellé de facturation et lecture concordantes.")
    totals=invoice_totals(body)
    if not totals or any(cents(v)!=r.amount_minor for a,v,b in totals):
        return
    currencies={code.upper() for a,v,b in totals for code in (a,b) if code}
    if currencies!={r.currency}:
        return
    if checked_panel or len(totals)>=2 or fields.get("total_due") is not None:
        message=("Total TTC et net à payer confirmés par deux lectures de la première page."
                 if checked_panel else "Total et devise imprimés confirmés par la lecture de la facture.")
        confirm("amount",message)
        confirm("currency",message)
