"""One display name and one verified target for each non-invoice document."""
import re
import unicodedata
from contextvars import ContextVar
from datetime import date
from functools import wraps
from pathlib import Path
import document_checks as checks

LABELS = {
    **checks.LABELS,
    "price_list": "Liste de prix", "quote": "Devis", "product_sheet": "Fiche produit",
    "presentation": "Présentation", "contract": "Contrat", "contract_attachment": "Annexe au contrat",
    "reservation_form": "Bon de réservation", "customs_declaration": "Déclaration en douane",
    "customs_reference": "Instructions douanières", "customs_form": "Formulaire douanier",
    "expense_report": "Note de frais", "payment_reminder": "Rappel", "tax_notice": "Décompte fiscal",
    "insurance_document": "Assurance", "supplier_document": "Document fournisseur",
}
_PRICE = re.compile(r"\b(?:liste (?:des? )?prix|tarifs?|price\s*list|preislisten?|listino(?: prezzi)?)\b")
_INVOICE = re.compile(r"\b(?:rechnung(?:s(?:datum|nummer|nr|betrag))?|facture|fattura|invoice|factura)\b")
_DUE = re.compile(
    r"\b(?:total (?:ttc|a payer|due)|net a payer|montant (?:du|a payer)|amount due|balance due|"
    r"rechnungsbetrag|zahlbetrag|zu bezahlen|zu zahlen|gesamtbetrag|totale fattura|totale da pagare)\b"
)
_ISSUED = re.compile(
    r"\b(?:date (?:de (?:la )?)?facture|invoice date|rechnungsdatum|data fattura|"
    r"rechnung(?:s(?:nummer|nr))?|(?:invoice|facture|fattura) (?:n[ro]?|numero|number))\b"
)
_INVALID = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_RESERVED = re.compile(r"^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", re.IGNORECASE)
_target: ContextVar[str | None] = ContextVar("docpilot_extension", default=None)


def normalized(text):
    return unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()


def dated_price_list(text):
    # A printed validity date is useful. Never infer a date from a PDF filename or a wine vintage.
    matches = re.findall(
        r"\b(?:tarifs?|liste (?:des? )?prix|price\s*list|preisliste|listino(?: prezzi)?|"
        r"valable (?:des|a partir du|au)|gultig (?:ab|vom)|valid from|stand)"
        r"[ \t]*(?:(?:du|au|vom|ab|del|as of)[ \t]+)?[: -]*"
        r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b", normalized(text)[:4000])
    dates = set()
    for day, month, year in matches:
        try:
            dates.add(date(int(year), int(month), int(day)))
        except ValueError:
            return None
    return next(iter(dates)) if len(dates) == 1 else None


def review(doc, kind):
    confidence = doc.confidence or {}
    if confidence.get("naming_type", {}).get("detail") == kind and kind:
        return ""
    text = normalized(doc.extracted_text)
    if checks.separate_slip(doc.extracted_text or ""):
        return "Bulletin QR séparé. Vérifiez la facture associée avant de classer ce justificatif."
    detected = checks.title(doc.extracted_text or "")
    if detected and (detected[0] == "other" or detected[0] != kind):
        return "Le titre et le type de document sont à vérifier."
    if kind in checks.LABELS:
        return "Confirmez le type et le dossier de cette commande avant classement."
    header = text[:4200]
    price = bool(_PRICE.search(header))
    bill = bool(_INVOICE.search(header) and (_DUE.search(text) or _ISSUED.search(header)))
    if confidence.get("ai", {}).get("method") == "document_ambiguous":
        return "Plusieurs pièces ou informations contradictoires. Vérifiez le document."
    if kind == "price_list":
        if bill:
            return "Le contenu indique une facture. Vérifiez le type avant de classer ce document dans les tarifs."
        if not price:
            return "Le texte ne confirme pas qu’il s’agit d’une liste de prix."
    if kind == "invoice" and price and not bill:
        return "Ce document ressemble à une liste de prix. Vérifiez le type avant de le classer."
    if kind in ("contract", "product_sheet", "presentation", "quote", "reservation_form") and bill and _DUE.search(text):
        return "Le contenu indique une facture. Vérifiez le type de document."
    return ""


def suffix_for(doc, source, monetary):
    if monetary or not source or not source.converted:
        return ".pdf"
    ext = Path(doc.original_filename or "").suffix
    if not re.fullmatch(r"\.[a-zA-Z0-9]{1,12}", ext):
        raise ValueError("Le format du fichier d’origine est à vérifier.")
    return ext


def manual(value, ext):
    value = value.strip()
    stem = value[:-len(ext)] if value.lower().endswith(ext.lower()) else value
    if (not stem or stem in (".", "..") or stem.endswith((".", " ")) or _INVALID.search(stem)
            or _RESERVED.match(stem) or len(stem) > 120):
        raise ValueError("Vérifiez le nom du fichier. Utilisez au maximum 120 caractères sans chemin.")
    return stem + ext


def automatic(doc, kind, supplier, ext):
    label = LABELS.get(kind, "Document")
    if kind=="supplier_document" and (ref:=checks.separate_slip(doc.extracted_text or "")):
        label = "Bulletin QR - Facture " + ref
    if kind in checks.LABELS:
        detected = checks.title(doc.extracted_text or "")
        if detected and detected[0] == kind and detected[1]:
            label += " " + detected[1]
    when = doc.invoice_date
    if not when and kind == "price_list":
        when = dated_price_list(doc.extracted_text)
    tail = " - " + label + (" - " + when.strftime("%d.%m.%Y") if when else "")
    supplier = " ".join(_INVALID.sub(" ", supplier or "").split()).strip(" .")
    stem = (supplier[:120-len(tail)].rstrip(" .") + tail) if supplier else tail[3:]
    return manual(stem, ext)


def install(d):
    from fastapi import HTTPException

    original_name = d._generated_filename
    original_choices = d._naming_choices
    original_update = d.update_document
    original_normalize = d.normalize_pdf_filename
    original_out = d._to_out

    def kind_for(doc):
        return d._archive.info(doc).get("document_type") or "invoice"

    def extension(session, doc):
        return suffix_for(doc, session.get(d.DocumentSource, doc.id), d._archive.monetary_kind(kind_for(doc)))

    local_type = d._archive.local_document_type

    def local_document_type(text):
        previous = local_type(text)
        if previous != "other":
            return previous
        header = normalized(text)[:1200]
        if _PRICE.search(header) and not _INVOICE.search(header):
            return "price_list"
        if _INVOICE.search(header) and _ISSUED.search(header) and _DUE.search(normalized(text)) and not _PRICE.search(header):
            return "invoice"
        return previous

    d._archive.local_document_type = local_document_type

    def generated(session, doc):
        kind = kind_for(doc)
        if (kind == "customs_invoice" and not doc.legal_entity_id
                and (doc.confidence or {}).get("legal_entity",{}).get("method")=="customs_review"):
            return "OFDF - Redevances à vérifier - " + original_name(session, doc)
        if kind not in LABELS:
            return original_name(session, doc)
        supplier = session.get(d.LegalEntity, doc.legal_entity_id) if doc.legal_entity_id else None
        return automatic(doc, kind, supplier.name if supplier else "", extension(session, doc))

    def choices(session, doc):
        if kind_for(doc) in LABELS:
            return []
        return original_choices(session, doc)

    def legacy(doc):
        # Only old pending automatic suggestions are migrated. Never rename an archived file.
        return (kind_for(doc) in LABELS and not (doc.confidence or {}).get("naming_choice")
                and doc.proposed_filename in (doc.original_filename, original_normalize(doc.original_filename)))

    def restore_choice(session, doc, previous):
        if not previous:
            return
        original, ext = previous
        name = original[:-len(ext)] if original.lower().endswith(ext.lower()) else original
        doc.proposed_filename = manual(name, extension(session, doc))

    def before_type(session, doc, kind, payload):
        previous = None
        if doc.proposed_filename and not legacy(doc) and doc.proposed_filename != d._generated_filename(session, doc):
            previous = (doc.proposed_filename, extension(session, doc))
        confidence = dict(doc.confidence or {})
        if kind != kind_for(doc):
            confidence.pop("naming_type", None)
        if payload.get("confirm_type") is True:
            confidence["naming_type"] = {"score": 1., "method": "manual_document_type", "detail": kind}
        doc.confidence = confidence
        return previous

    def normalize(value):
        ext = _target.get()
        if ext is None:
            return original_normalize(value)
        try:
            return manual(value, ext)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @wraps(original_update)
    def update(doc_id, payload, session):
        doc = session.get(d.Document, doc_id)
        if not doc or doc.status not in d._CORRECTABLE:
            return original_update(doc_id, payload, session)
        if "proposed_filename" not in payload.model_fields_set and legacy(doc):
            payload = payload.model_copy(update={"proposed_filename": None})
        if "proposed_filename" in payload.model_fields_set:
            confidence = dict(doc.confidence or {})
            mode = "manual_filename" if (payload.proposed_filename or "").strip() else "automatic_filename"
            confidence["naming_choice"] = {"score": 1., "method": mode, "detail": ""}
            doc.confidence = confidence
        token = _target.set(extension(session, doc))
        try:
            return original_update(doc_id, payload, session)
        finally:
            _target.reset(token)

    def issue(session, doc):
        reason = review(doc, kind_for(doc))
        if reason:
            return reason
        if legacy(doc) and doc.proposed_filename != d._generated_filename(session, doc):
            return "Ancienne proposition. Vérifiez le type et le nouveau nom dans la fiche."
        return ""

    def guard(session, doc, path):
        reason = issue(session, doc)
        if reason:
            raise HTTPException(422, reason)
        category = d._archive.category(kind_for(doc))
        if category and d._archive.catalogue() and (path or "").replace("\\", "/").split("/")[0] != category:
            raise HTTPException(422, "Le dossier ne correspond pas au type du document.")
        name = doc.proposed_filename or ""
        try:
            if not name or manual(name, extension(session, doc)) != name:
                raise ValueError("Vérifiez le nom et le format du fichier.")
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @wraps(original_out)
    def to_out(session, doc):
        result = original_out(session, doc)
        if doc.status in d._CORRECTABLE and not doc.stored_at:
            reason = issue(session, doc)
            if legacy(doc):
                result.proposed_filename = result.automatic_filename
                result.filename_is_custom = False
            if reason:
                result.confidence = dict(result.confidence or {}, naming_review={
                    "score": 0., "method": "verify_document_type", "detail": reason})
        return result

    d._generated_filename, d._naming_choices, d.normalize_pdf_filename = generated, choices, normalize
    def displayed_name(session, doc):
        return d._generated_filename(session, doc) if legacy(doc) else doc.proposed_filename

    d._displayed_name40 = displayed_name
    d._naming_issue, d._naming_guard = issue, guard
    d._before_type40, d._restore_choice40 = before_type, restore_choice
    d._to_out = to_out
    d.update_document = update
    routes = [route for route in d.router.routes if getattr(route, "endpoint", None) is original_update]
    if len(routes) != 1:
        raise RuntimeError("Document update route unavailable")
    routes[0].endpoint = routes[0].dependant.call = update
