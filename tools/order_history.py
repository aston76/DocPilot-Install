"""Use verified filing history as a suggestion, never as a filing instruction."""
from pathlib import Path
import os
import logging
from supplier_index import key

TYPES = {"order_confirmation", "purchase_order"}
PRICES = "Tarifs-Liste de prix fournisseurs"


def choose(root, kind, supplier, rows, folders, title):
    routes = set()
    for name, stored, text in rows:
        if key(name or "") != key(supplier):
            continue
        detected = title((text or "")[:12000])
        if not detected or detected[0] != kind:
            continue
        parts = (stored or "").replace("\\", "/").split("/")
        if len(parts) != 3 or parts[0] not in ("Commandes", PRICES):
            return None
        if not all(folders._valid(p) for p in parts) or key(parts[1]) != key(supplier):
            return None
        routes.add((parts[0],parts[1]))
        if len(routes) > 1:
            return None
    if not routes:
        return None
    category, company = routes.pop()
    if not all(folders._folder(os.lstat(p)) for p in
               [root.parent,root,root/category,root/category/company]):
        return None
    return category+"/"+company


def previous(doc, archive, supplier, session=None):
    kind = archive.info(doc).get("document_type")
    if kind not in TYPES or not doc.creditor_id or not doc.legal_entity_id:
        return None
    from sqlalchemy.orm import object_session
    from sqlalchemy import select, func
    from app.domain import Document, LegalEntity, Creditor
    import docpilot_folders41 as folders
    from document_checks import title
    session = session if session is not None else object_session(doc)
    if session is None:
        return None
    try:
        with session.no_autoflush:
            party = session.get(LegalEntity,doc.legal_entity_id)
            buyer = session.get(Creditor,doc.creditor_id)
            if not party or not buyer or not party.name or (supplier and key(supplier)!=key(party.name)):
                return None
            record = archive.catalogue()
            if not record or archive.key(buyer.name)!=archive.key(record["company"]):
                return None
            root = Path(record["root"])
            if not root.is_absolute() or ".." in root.parts:
                return None
            names = [row.id for row in session.execute(select(LegalEntity.id,LegalEntity.name))
                     if key(row.name or "") == key(party.name)]
            rows = session.execute(select(LegalEntity.name,Document.final_path,
                func.substr(Document.extracted_text,1,12000)).join_from(
                    Document,LegalEntity,Document.legal_entity_id==LegalEntity.id).where(
                Document.creditor_id==doc.creditor_id,Document.legal_entity_id.in_(names),
                Document.id!=doc.id,Document.status=="FILED",Document.dry_run.is_(False),
                Document.integrity_verified.is_(True),Document.final_path.is_not(None)))
            return choose(root,kind,party.name,rows,folders,title)
    except (OSError, ValueError, KeyError):
        logging.getLogger(__name__).info("Dossier historique indisponible")
        return None


def category_for(doc, archive, path, category, session):
    if category == "Commandes" and isinstance(path,str) and path.startswith(PRICES+"/"):
        if path == previous(doc,archive,None,session):
            return PRICES
    return category
