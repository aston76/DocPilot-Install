RULES += """
Détermine d’abord le sens de la facture. Recoupe l’émetteur avec le logo, le pied de page, le domaine de contact et le numéro TVA. Identifie séparément le client dans le bloc d’adresse de facturation. Cite chaque indice avec sa page. Ne confonds pas destinataire de livraison et client. Si notre société émet la facture, ne propose aucun dossier d’achat ni fournisseur externe. Distingue le total TTC du HT, des taxes et du solde à payer. Ne déduis pas la devise du pays.
"""
_before_roles=install

def domain_key(name):
    return re.sub('[^a-z0-9]','',re.sub(r' (sa|sarl|ag|gmbh|srl|ltd)$','',norm(name)))

def read_roles(text,companies):
    if not text or title(text) or separate_slip(text):
        return
    footer=text[-900:].lower()
    mail=set(re.findall(r'@([a-z0-9-]+\.[a-z]{2,})\b',footer))
    web=set(re.findall(r'\bwww\.([a-z0-9-]+\.[a-z]{2,})\b',footer))
    if len(mail|web)!=1 or not mail&web:
        return
    host=next(iter(mail&web)).split('.')[0].replace('-','')
    if len(host)<5 or host in ('gmail','outlook','hotmail','yahoo','icloud','protonmail'):
        return
    matches=[name for name in companies if domain_key(name)==host]
    if len(matches)!=1:
        return
    lines=[s.strip() for s in text.splitlines() if s.strip()]
    headings=[i for i,s in enumerate(lines) if re.match(r'(?i)^(?:facture|invoice|rechnung|fattura)\b',s)]
    if not headings or re.search(r'\b(?:avoir|pro[ -]?forma|rappel|credit note|gutschrift|note de credit)\b',norm(text)):
        return
    client=None
    if len({norm(lines[i]) for i in headings})==1:
        names=set()
        for i,s in enumerate(lines[:20]):
            if i+2>=len(lines) or len(s)>85 or not re.search(r'[A-Za-z]',s):
                continue
            if not re.search(r'(?i)\b(?:rue|route|chem\w{0,3}in|chemin|avenue|ch\.|via|place|boulevard)\s',lines[i+1]) or not re.match(r'^(?:CH-)?\d{4,5}\s+\D',lines[i+2]):
                continue
            if host in domain_key(s) or re.search(r'(?i)livraison|expédition|delivery|versand', ' '.join(lines[max(0,i-2):i+1])):
                continue
            if i>headings[0] and not re.search(r'(?i)client|factur[ée] à|bill to',s):
                continue
            names.add(re.sub(r'(?i)^(?:client|facturé à|bill to)\s*:\s*','',s))
        if len(names)==1:
            client=names.pop()
    return matches[0],client

def printed_due(text):
    # Prefer explicit payable labels, then final totals, then unqualified total.
    for labels in (r"net à payer|total à payer|montant à payer|amount due|zahlbetrag|totale da pagare|total due",r"total ttc|total net",r"total"):
        points=re.findall(r"(?im)^[ \t]*(?:"+labels+r")[ \t:]*\b(CHF|EUR|GBP|USD)?[ \t]*("+MONEY+r")[ \t]*(CHF|EUR|GBP|USD)?(?=$|\s|paiement)",text)
        if points:
            break
    if points and len({cents(v) for _,v,_ in points})==1 and labels.startswith("net"):
        other=re.findall(r"(?im)^[ \t]*total ttc[ \t:]*(?:(?:CHF|EUR|GBP|USD)\s*)?("+MONEY+r")",text)
        if any(cents(v)!=cents(points[0][1]) for v in other) and not re.search(r"(?i)acompte|déjà payé|avance",text):
            return False
    values={cents(v) for _,v,_ in points}
    codes={s.upper() for a,_,b in points for s in (a,b) if s}
    if len(values)==1 and len(codes)<=1:
        return values.pop(),next(iter(codes),None)
    if points:
        return False

def install():
    _before_roles()
    from app.api import documents as d
    from app.pipeline.decide import heuristics as h
    from app.domain import Creditor,LegalEntity
    from sqlalchemy import select
    import docpilot_naming40 as naming
    base=h.classify
    old_out=d._to_out
    old_review=naming.review
    def companies(session):
        return session.scalars(select(Creditor.name).where(Creditor.active.is_(True))).all()
    def review(doc,kind):
        mark=(doc.confidence or {}).get("roles_guard")
        if mark and mark.get("method")=="document_conflict":
            return mark["detail"]
        return old_review(doc,kind)
    naming.review=review
    @wraps(base)
    def classify(session,text,layout=None):
        r=base(session,text,layout)
        data=r.confidence
        if not text or not data.get("archive"):
            return r
        info=json.loads(data["archive"].detail)
        if info.get("document_type")!="invoice" or info.get("document_subtype"):
            return r
        fields=(layout or {}).get("chatgpt_fields") or {}
        roles=read_roles(text,companies(session))
        reason=None
        if roles:
            reason="Facture émise par "+roles[0]+". Vérifier la vente avant tout classement."
            info.update(route=None,supplier=None,reason=reason)
            data["archive"]=h.FieldConfidence(0.,"archive_catalogue",json.dumps(info,ensure_ascii=False))
            r.legal_entity_id=r.legal_entity_name=r.creditor_id=None
            for k in ("legal_entity","creditor"):
                data[k]=h.FieldConfidence(0.,"document_conflict",reason)
        elif not r.legal_entity_id and fields.get("invoice_count") in (None,1) and not title(text) and not separate_slip(text) and not any(getattr(v,"method","") in ("document_conflict","document_ambiguous","separate_qr") for v in data.values()):
            party=known_footer(text,session.scalars(select(LegalEntity).where(LegalEntity.active.is_(True))))
            if party and (not fields.get("supplier") or norm(fields["supplier"])==norm(party.name)):
                r.legal_entity_id=party.id
                r.legal_entity_name=None
                data["legal_entity"]=h.FieldConfidence(.7,"footer_domain","Nom et domaine en pied de facture.")
                reason="Fournisseur proposé sur la base du pied de page. Vérifier le dossier."
        due=printed_due(text)
        if due is False or (due and ((r.amount_minor is not None and due[0]!=r.amount_minor) or (due[1] and r.currency and due[1]!=r.currency))):
            reason=(reason or "")+" Totaux ou devises divergents. Vérifier le solde à payer."
        if due and due[1] and due[0]>0 and r.amount_minor is None and not reason and fields.get("invoice_count") in (None,1) and not separate_slip(text) and not title(text) and not any(getattr(v,"method","") in ("document_conflict","document_ambiguous","separate_qr") for v in data.values()):
            r.amount_minor,r.currency=due
            r.amount_raw=format(Decimal(due[0])/100,'.2f')
            data["amount"]=h.FieldConfidence(.6,"printed_due","Total lu sur la facture, à confirmer.")
            reason="Montant proposé à partir du texte. Vérifier le solde à payer."
        if reason:
            data["roles_guard"]=h.FieldConfidence(0.,"document_conflict",reason)
        return r
    @wraps(old_out)
    def output(session,doc):
        out=old_out(session,doc)
        data=doc.confidence or {}
        if not doc.extracted_text or not isinstance(data.get("archive"),dict):
            return out
        try:
            info=json.loads(data["archive"]["detail"])
        except (ValueError,KeyError,TypeError):
            return out
        if info.get("document_type")!="invoice" or info.get("document_subtype"):
            return out
        roles=read_roles(doc.extracted_text,companies(session))
        supplier=out.legal_entity_name
        buyer=out.creditor_name
        if roles:
            supplier,buyer=roles
        due=printed_due(doc.extracted_text)
        label="Vente probable" if roles else "Facture"
        desc=label+" · Émetteur : "+(supplier or "à identifier")+" · Client : "+(buyer or "à confirmer")
        if due is False or (due and ((doc.amount_minor is not None and doc.amount_minor!=due[0]) or (due[1] and doc.currency and due[1]!=doc.currency))):
            desc+=" · Totaux ou devises à vérifier"
        elif due:
            desc+=" · Total lu : "+format(Decimal(due[0])/100,'.2f')+" "+(due[1] or "(devise à confirmer)")
        elif doc.amount_minor is not None:
            desc+=" · Montant proposé : "+format(Decimal(doc.amount_minor)/100,'.2f')+" "+(doc.currency or "(devise à confirmer)")
        else:
            desc+=" · Total à vérifier"
        out.confidence=dict(out.confidence or {},invoice_roles=dict(score=0.,method="invoice_roles",detail=desc))
        return out
    d._to_out=output
    d.classify=h.classify=classify

