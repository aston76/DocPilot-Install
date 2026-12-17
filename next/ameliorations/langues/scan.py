
# app.pipeline.observe.extractor. One orientation decision is shared by OCR and
# the vision renderer. Only the open in-memory PDF objects are rotated.
from contextlib import contextmanager as _scan_context
from contextvars import ContextVar as _ScanVar
from functools import wraps as _scan_wraps
import os as _scan_os
import re as _scan_re
import unicodedata as _scan_unicode

_scan_active = _ScanVar("docpilot_scan_orientation", default=None)
_scan_labels = frozenset((
    "facture fournisseur client echeance montant livraison commande payer article "
    "devis avoir destinataire paiement tarif contrat "
    "rechnung rechnungsdatum rechnungsempfanger rechnungsbetrag verkaufer fallig "
    "lieferant lieferschein zahlbetrag kundennummer bestellung mwst anzahlung "
    "fattura fornitore cliente scadenza importo acconto consegna pagare totale "
    "preventivo ordine pagamento codice articolo "
    "invoice supplier customer delivery balance amount due subtotal total payment "
    "description iva tva chf eur gbp usd"
).split())
_scan_heads = frozenset(("facture", "rechnung", "fattura", "invoice"))


def _scan_key(path):
    return _scan_os.path.normcase(_scan_os.path.abspath(path))


def _scan_score(document):
    text = _scan_unicode.normalize("NFKD", document[0].get_text())
    words = set(_scan_re.findall("[a-z]+", text.encode("ascii", "ignore").decode().lower()))
    matched = words & _scan_labels
    # Require multiple independent words. A long string of OCR noise, a
    # currency, or an isolated invoice label cannot trigger a rotation.
    if len(matched) < 2:
        return len(matched)
    return len(matched) + (2 if matched & _scan_heads else 0)


def _scan_render(page, rotation, dpi=300):
    if page.rotation != rotation:
        page.set_rotation(rotation)
    # Keep ordinary A4 scans at 300 dpi and cap oversized pages before allocation.
    longest = max(page.rect.width, page.rect.height)
    limit = 3800 if dpi == 300 else 1650
    if longest <= 0 or longest > 72 * limit:
        raise ValueError("Dimensions de page incompatibles avec l'OCR.")
    pix = page.get_pixmap(dpi=min(dpi, int(72 * limit / longest)), alpha=False)
    # Use the lightweight probe only for orientation, never for field values.
    language = "fra+eng+ita+deu" if dpi == 300 else "eng"
    return fitz.open("pdf", pix.pdfocr_tobytes(language=language))


def _scan_pick(page):
    original = page.rotation
    # Prefer native image orientation for a tagged rotation only with clear
    # printed evidence. Correctly tagged camera scans retain the display angle.
    if original:
        try:
            candidate = _scan_render(page, 0)
            if _scan_score(candidate) >= 4:
                return candidate
            candidate.close()
        except (ValueError, RuntimeError):
            pass
    best = _scan_render(page, original)
    score = _scan_score(best)
    if score >= 3:
        return best
    if not best[0].get_text().strip():
        # Tesseract can return no text on a sideways image. Only a uniform
        # thumbnail provides a reason to skip the remaining angle probes.
        scale = 200 / max(page.rect.width, page.rect.height)
        if page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY).is_unicolor:
            return best
    # A scanner can bake a sideways or upside-down image directly into a PDF.
    # Resolve this case using reduced-size probes, then re-read at full quality.
    selected, confidence = original, max(3, score + 1)
    try:
        for delta in (180, 90, 270):
            angle = (original + delta) % 360
            if original and not angle:
                continue
            with _scan_render(page, angle, 145) as probe:
                rank = _scan_score(probe)
            if rank > confidence:
                selected, confidence = angle, rank
                if rank >= 7:
                    break
        if selected != original:
            candidate = _scan_render(page, selected)
            if _scan_score(candidate) >= max(4, score + 2):
                best.close()
                return candidate
            candidate.close()
    except (ValueError, RuntimeError):
        pass
    page.set_rotation(original)
    return best


@_scan_context
def scan_ocr(page, index):
    original = page.rotation
    with _scan_pick(page) as ocr:
        state = _scan_active.get()
        if page.rotation != original and state and _scan_key(page.parent.name) == state[0]:
            state[1][index] = original, page.rotation
        yield ocr


def scan_view(page, index):
    """Apply this extraction's decision to the corresponding vision page."""
    state = _scan_active.get()
    if state and index in state[1] and page.number == index and _scan_key(page.parent.name) == state[0]:
        original, corrected = state[1][index]
        if page.rotation == original:
            page.set_rotation(corrected)
    return page


_scan_extract = extract_pdf


@_scan_wraps(_scan_extract)
def extract_pdf(path):
    token = _scan_active.set((_scan_key(path), {}))
    try:
        return _scan_verify(path, _scan_extract(path))
    finally:
        _scan_active.reset(token)
