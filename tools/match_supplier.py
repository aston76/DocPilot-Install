def match_invoice_supplier(r,text,fields,session,ar,h,LegalEntity):
    """Prefer the unique invoice catalogue entry over a longer tariff name."""
    from sqlalchemy import select
    if not r.legal_entity_id or not r.creditor_id or not r.confidence.get("archive"):
        return
    info=json.loads(r.confidence["archive"].detail)
    if info.get("document_type")!="invoice" or info.get("document_subtype") or info.get("route"):
        return
    party=session.get(LegalEntity,r.legal_entity_id)
    if not party or not party.active or ar.resolve(party.name,"invoice"):
        return
    name=norm(party.name)
    if name not in norm(text) or fields.get("invoice_count") not in (None,1):
        return
    base=re.split(r"\s+[-–—]\s+|\s+\(",name,maxsplit=1)[0]
    if base==name or len(base)<8 or len(base.split())<2:
        return
    matches=[e for e in (ar.catalogue() or {}).get("entries",[]) if e.get("category")=="Factures"
             and base in {norm(v) for v in [e.get("supplier"),*(e.get("aliases") or [])]}]
    if len(matches)!=1:
        return
    canonical=matches[0]["supplier"]
    entities=session.scalars(select(LegalEntity).where(LegalEntity.active.is_(True),LegalEntity.name==canonical)).all()
    if len(entities)!=1 or ar.resolve(canonical,"invoice")!=matches[0]:
        return
    r.legal_entity_id,r.legal_entity_name=entities[0].id,None
    ar.attach(r,session,dict(fields,supplier=canonical,document_type="invoice",archive_route=None),
              text,h.FieldConfidence,LegalEntity,select)
    r.confidence["legal_entity"]=h.FieldConfidence(.85,"invoice_catalogue_alias",
        "Nom complet imprimé et dossier de factures unique : "+canonical)
