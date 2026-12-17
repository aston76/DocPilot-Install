"""Additional policy for docpilot_auto_engine. Execute after the packaged module."""
import logging
import re
import threading
import types
from datetime import date as _GuardDate
from pathlib import Path as _GuardPath, PureWindowsPath as _GuardWindowsPath


AUTO_FILING_LOCK = threading.RLock()
_GUARD_DUPLICATE = "Même fournisseur, société et numéro de facture. Vérifiez le doublon."
_GUARD_UNVERIFIED = "La vérification des doublons de ce document reste à terminer."
_GUARD_FOLDER = "Confirmez le dossier du fournisseur dans cette archive."
_GUARD_COMPANY = "La société ne correspond pas à cette archive."


def _guard_reference(value):
    return re.sub(r"[\s'’._/\-]+", "", str(value or "")).casefold()


def _guard_supplier_keys(archive, name, kind):
    """Accept only aliases which resolve to the same supplier, not ambiguous brands."""
    original = archive.key(name)
    entry = archive.resolve(name, kind)
    aliases = {original}
    for alias in (entry or {}).get("aliases", ()):
        if archive.resolve(alias, kind) == entry:
            aliases.add(archive.key(alias))
    return aliases - {""}


def semantic_duplicate(session, doc):
    """Independent of file hashes. Re-exported PDFs may differ in date or amount."""
    from sqlalchemy import func, select
    from app.domain import Document, LegalEntity
    import docpilot_archive as archive

    reference = _guard_reference(getattr(doc, "invoice_number", None))
    if not reference or not doc.legal_entity_id or not doc.creditor_id:
        return None
    kind = archive.info(doc).get("document_type")
    if kind not in ("invoice", "customs_invoice", "credit_note"):
        return None
    # Leave the oldest pending import usable. A filed original always wins,
    # even when it has a higher ID. Query IDs only, never the full OCR queue.
    number = func.lower(Document.invoice_number)
    for separator in (" ", "\t", "\u00a0", "'", "’", ".", "_", "/", "-"):
        number = func.replace(number, separator, "")
    query = select(Document.id, Document.legal_entity_id).where(
        Document.id != doc.id,
        Document.creditor_id == doc.creditor_id,
        Document.status.in_(("FILED", "VALIDATED", "STORING", "STORED")) |
        ((Document.status == "TO_VALIDATE") & (Document.id < doc.id)),
        number == reference,
    )
    keys = None
    for other_id, supplier_id in session.execute(query):
        if not supplier_id:
            continue
        if supplier_id != doc.legal_entity_id:
            if keys is None:
                supplier = session.get(LegalEntity, doc.legal_entity_id)
                keys = _guard_supplier_keys(archive, supplier.name, kind) if supplier else set()
            other_supplier = session.get(LegalEntity, supplier_id)
            if not other_supplier or not keys.intersection(
                _guard_supplier_keys(archive, other_supplier.name, kind)
            ):
                continue
        other = session.get(Document, other_id)
        other_kind = archive.info(other).get("document_type") if other else None
        if other_kind == kind or not other_kind:
            return _GUARD_DUPLICATE
    return None


def _guard_component(name):
    return (isinstance(name, str) and 0 < len(name) <= 255
            and not name.endswith((".", " ")) and name == name.strip()
            and not re.search(r'[\x00-\x1f<>:"/\\|?*]', name)
            and not _GuardWindowsPath(name).is_reserved())


def filing_route_issue(session, doc, path=None, *, allow_new=False):
    """Check catalogue identity and the exact folder, without accessing the NAS."""
    from app.domain import LegalEntity, Creditor
    import docpilot_archive as archive

    path = doc.proposed_path if path is None else path
    if not isinstance(path, str) or not all(_guard_component(p) for p in path.split("/")):
        return _GUARD_FOLDER
    info = archive.info(doc)
    kind = info.get("document_type")
    category = archive.category(kind)
    catalogue = archive.catalogue()
    if not catalogue or not catalogue.get("root") or not catalogue.get("company"):
        return "Archive non configurée pour cette société."
    company = session.get(Creditor, doc.creditor_id) if doc.creditor_id else None
    supplier = session.get(LegalEntity, doc.legal_entity_id) if doc.legal_entity_id else None
    if not company or not company.active or archive.key(company.name) != archive.key(catalogue["company"]):
        return _GUARD_COMPANY
    if (not supplier or not supplier.active or not archive.key(supplier.name)
            or archive.key(supplier.name) == archive.key(company.name)):
        return "Confirmez le fournisseur qui a émis le document."
    if not category or path.split("/")[0] != category:
        return _GUARD_FOLDER
    if category == "Douanes":
        return None if archive.validate_route(path) else _GUARD_FOLDER
    entry = archive.resolve(supplier.name, kind, subtype=info.get("document_subtype"))
    if entry:
        if entry.get("category") != category or entry.get("layout") == "irregular":
            return _GUARD_FOLDER
        expected = entry["path"]
    else:
        # A new supplier requires an explicit decision. Never create a new
        # folder to resolve an alias shared by several existing suppliers.
        new_name = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "", supplier.name).strip(" .")
        if not allow_new or not _guard_component(new_name):
            return _GUARD_FOLDER
        key = archive.key(supplier.name)
        for item in catalogue.get("entries", ()):
            if item.get("category") != category:
                continue
            names = [item.get("supplier", ""), item["path"].split("/")[-1], *item.get("aliases", ())]
            if key in {archive.key(n) for n in names if n}:
                return _GUARD_FOLDER
        expected = category + "/" + new_name
    if category == "Factures":
        if len(expected.split("/")) != 2:
            return _GUARD_FOLDER
        expected += "/" + str(archive.year_of_registration(doc.received_at))
    return None if path == expected else _GUARD_FOLDER


def _guard_date(text, invoice_date, checks):
    try:
        value = _GuardDate.fromisoformat(str(invoice_date))
    except (TypeError, ValueError):
        return False
    dates = dated_text(text)
    if dates:
        return dates == {value.isoformat()}
    # Common forms in invoice headers, including dates next to the invoice ID.
    day, month = value.day, value.month
    written = rf"(?<!\d)(?:0?{day}[./-]0?{month}[./-](?:{value.year}|{value.year % 100:02d})|{value})(?!\d)"
    return bool(re.search(written, text) or checks.french_date(text) == value.isoformat())


def _guard_named(text, names):
    # Word boundaries exclude short names embedded in unrelated words.
    for name in names:
        if name and re.search(r"(?<![a-z0-9])" + r"[^a-z0-9]*".join(
                re.escape(c) for c in name) + r"(?![a-z0-9])", text):
            return True
    return False


def _guard_evidence(session, doc, archive, d):
    import document_checks as checks
    from app.domain import LegalEntity, Creditor
    from sqlalchemy import select

    info = archive.info(doc)
    kind = info.get("document_type")
    text = doc.extracted_text or ""
    confidence = doc.confidence or {}
    methods = {v.get("method") for v in confidence.values() if isinstance(v, dict)}
    if (confidence.get("roles_guard") or confidence.get("order_match")
            or methods.intersection({"document_conflict", "document_ambiguous", "separate_qr",
                                     "confirmation_as_invoice", "confirmation_total"})):
        return "Vérifiez le type de document et son émetteur."
    if not archive.monetary_kind(kind):
        return None  # The existing engine requires independent type and score checks.
    if info.get("document_subtype") or checks.title(text) or checks.separate_slip(text):
        return "Confirmez le type de document avant de le classer."
    if kind == "invoice":
        conflicts = checks.invoice_conflicts(text)
        if conflicts:
            return conflicts[0]
        printed_number = checks.invoice_header(text)
        number = _guard_reference(doc.invoice_number)
        if not number or not any(c.isdigit() for c in number) or number != _guard_reference(printed_number):
            return "Confirmez le numéro de facture sur le document."
    elif not doc.invoice_number or archive.local_document_type(text) != kind:
        return "Confirmez le type et le numéro du document."
    if not _guard_date(text, doc.invoice_date, checks):
        return "Confirmez la date de facture sur le document."
    due = checks.printed_due(text)
    if (not due or not doc.currency or due != (doc.amount_minor, doc.currency)
            or not doc.amount_minor or (kind == "invoice" and doc.amount_minor < 0)):
        return "Confirmez le montant et la devise indiqués sur le document."
    supplier = session.get(LegalEntity, doc.legal_entity_id)
    company = session.get(Creditor, doc.creditor_id)
    companies = session.scalars(select(Creditor.name).where(Creditor.active.is_(True))).all()
    if checks.read_roles(text, companies):
        return "Vérifiez qui a émis la facture et qui doit la payer."
    body = checks.norm(text)
    aliases = _guard_supplier_keys(archive, supplier.name, kind)
    issuers, buyers = checks._lx_parties(text)
    customer = archive.key(company.name)
    if ((buyers and buyers != {checks._lx_party_key(company.name)} and buyers != {customer})
            or not _guard_named(body, [customer])):
        return "Confirmez la société destinataire sur le document."
    if ((issuers and not issuers.issubset(aliases | {checks._lx_party_key(supplier.name)}))
            or not _guard_named(body, aliases)):
        return "Confirmez le fournisseur sur le document."
    # A corroborated value may clear the default threshold. A user-specified
    # higher threshold still applies even if the older policy allowed 0.80.
    try:
        threshold = max(.9, float(d._get_setting(session, "auto_threshold", ".95")))
    except (TypeError, ValueError):
        threshold = .95
    if threshold > .97 and any(confidence.get(k, {}).get("score", 0.) < threshold
                               for k in ("legal_entity", "creditor", "invoice_date", "amount",
                                         "invoice_number", "currency")):
        return "Le niveau de confiance demandé n’est pas atteint."
    return None


def _guard_preflight(session, doc, d):
    """Run the potentially expensive checks only immediately before writing."""
    import docpilot_archive as archive
    root = _GuardPath(d._filing_root(session)).resolve(strict=True)
    if root != _GuardPath(archive.catalogue()["root"]).resolve(strict=True):
        return _GUARD_COMPANY
    folder = _GuardPath(d._safe_destination(root, doc.proposed_path))
    destination = folder.resolve()
    if (destination != root / doc.proposed_path or not destination.is_relative_to(root)
            or not destination.parent.is_dir()
            or (not destination.is_dir() and (destination.exists() or
                                             doc.proposed_path.split("/")[0] != "Factures"))):
        return _GUARD_FOLDER
    final = destination / doc.proposed_filename
    if final.exists() or final.is_symlink():
        return "Ce nom de fichier existe déjà dans le dossier du fournisseur."
    check = getattr(d._duplicates, "lookup_for_document", None)
    if not check:
        return _GUARD_UNVERIFIED
    result = check(session, doc)
    if result.get("matches"):
        return "Fichier identique déjà présent dans l’archive."
    if (result.get("verification_complete") is not True or result.get("matches") != []
            or result.get("peer_pending") or result.get("targeted_message")):
        return _GUARD_UNVERIFIED
    if result.get("root") and _GuardPath(result["root"]).resolve(strict=True) != root:
        return _GUARD_COMPANY
    return None


def _guard_functions(archive, d, duplicates, invoice_route, perform):
    # install() closes over these two functions in the upload, re-analysis
    # and output handlers. Replacing only d._attempt_auto_filing misses those.
    def blockers(session, doc):
        try:
            original = types.FunctionType(
                _guard_base_blockers, globals(),
                closure=tuple(types.CellType(v) for v in (archive, d, duplicates, invoice_route)),
            )
            reasons = original(session, doc)
            if doc.status != "TO_VALIDATE":
                return reasons
            duplicate = semantic_duplicate(session, doc)
            if duplicate:
                reasons.insert(0, duplicate)
            pending = getattr(doc, "_pending_auto_check", None)
            if pending and pending not in reasons:
                reasons.append(pending)
            if reasons:
                return reasons
            if not _guard_component(doc.proposed_filename) or (
                    archive.monetary_kind(archive.info(doc).get("document_type"))
                    and not doc.proposed_filename.lower().endswith(".pdf")):
                return ["Nom de fichier invalide."]
            issue = filing_route_issue(session, doc) or _guard_evidence(session, doc, archive, d)
            return [issue] if issue else []
        except Exception as error:
            # A read error must not turn an uncertain document into a write
            # or prevent the user from opening the queue to review it.
            logging.getLogger(__name__).warning("Contrôle du classement interrompu (%s)", type(error).__name__)
            return ["Vérifiez les informations et le dossier avant le classement."]

    def attempt(session, doc):
        with AUTO_FILING_LOCK:
            try:
                session.refresh(doc)
                doc._pending_auto_check = None
                if blockers(session, doc):
                    return False
                issue = _guard_preflight(session, doc, d)
                if issue:
                    doc._pending_auto_check = issue
                    return False
            except Exception as error:
                logging.getLogger(__name__).warning("Archive à vérifier (%s)", type(error).__name__)
                session.rollback()
                doc._pending_auto_check = _GUARD_UNVERIFIED
                return False
            try:
                final, digest, verified, replaced = perform(session, doc, "ask")
                d._mark_filed(session, doc, final, digest, verified, replaced, auto=True)
                session.commit()
                return True
            except Exception as error:
                session.rollback()
                doc.error_message = "Classement automatique impossible : " + str(error)
                session.commit()
                return False

    return blockers, attempt


def _guard_install_policy(fn):
    # Fail at build/test time on an incompatible packaged engine.
    originals = {c.co_name: c for c in fn.__code__.co_consts if isinstance(c, types.CodeType)}
    replacements = {f.__name__: f.__code__ for f in _guard_functions(None, None, None, None, None)}
    for name, new in replacements.items():
        old = originals[name]
        if old.co_freevars != new.co_freevars or old.co_argcount != new.co_argcount:
            raise RuntimeError("Moteur de classement incompatible avec le contrôle automatique.")
    fn.__code__ = fn.__code__.replace(co_consts=tuple(
        replacements.get(getattr(c, "co_name", None), c) for c in fn.__code__.co_consts
    ))
    return originals["blockers"]


_guard_base_blockers = _guard_install_policy(install)
