"""Append to docpilot_auto_engine. Corroborate two-column date tables."""
from contextvars import ContextVar as _DateScope
from functools import wraps as _date_wraps
import unicodedata as _date_unicode


_table_issue = (
    r"date (?:de (?:la )?)?facture|date de facturation|date d['’]emission|"
    r"rechnungs[ -]?datum|data (?:della )?fattura|data (?:di )?emissione|invoice date"
)
_table_due = r"(?:date d['’])?echeance|fae?llig(?: am|keitsdatum)?|(?:data (?:di )?)?scadenza|due date"
_table_head = re.compile(rf"\b(?:(?P<issue>{_table_issue})|(?P<due>{_table_due}))\b")
_table_number = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}([./-])\d{1,2}\1\d{4})\b")
_table_method = "invoice_date_columns_ai"
_table_scope = _DateScope("docpilot_invoice_date_columns", default=None)


def _table_day(value):
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return _GuardDate.fromisoformat(value)
    day, month, year = map(int, re.split("[./-]", value))
    return _GuardDate(year, month, day)


def _table_candidates(text):
    import docpilot_dates as dates
    normalise = getattr(dates, "_calendar_text", None)
    return dates.candidates(normalise(text) if normalise else text)


def _table_cells(line, pattern):
    pair = list(pattern.finditer(line))
    if len(pair) != 2:
        return
    a, b = pair
    if (line[:a.start()].strip() or line[b.end():].strip(" :")
            or not re.fullmatch(r":? {2,}", line[a.end():b.start()])):
        return
    return a, b


def _table_date(text):
    """Return ISO date, '' for unsafe tables, or None for ordinary prose."""
    folded = "".join(c for c in _date_unicode.normalize("NFKD", text or "")
                     if not _date_unicode.combining(c)).lower()
    lines = [s.expandtabs() for s in folded.replace("\f", "\n\f\n").split("\n")]
    headers = []
    for index, line in enumerate(lines):
        names = list(_table_head.finditer(line))
        if len(names) < 2 or re.search(r"\d", line[names[0].end():names[1].start()]):
            continue  # ordinary "label: date   label: date" stays unchanged
        if any(m.lastgroup == "issue" for m in names):
            headers.append(index)
    if not headers:
        return None
    if len(headers) != 1:
        return ""
    i = headers[0]
    j = i + 1
    while j < len(lines) and not lines[j].strip(" \r"):
        j += 1
    heads = _table_cells(lines[i].rstrip("\r"), _table_head)
    values = _table_cells(lines[j].rstrip("\r"), _table_number) if j < len(lines) else None
    if not heads or not values or heads[0].lastgroup == heads[1].lastgroup:
        return ""
    # Text extraction estimates spaces independently per row. Require each
    # cell to start within its own column, with a clear gutter on both rows.
    gap = min(b.start() - a.start() for a, b in (heads, values))
    if (max(heads[0].end(), values[0].end()) + 2 > min(heads[1].start(), values[1].start())
            or any(abs(h.start() - v.start()) > .30 * gap for h, v in zip(heads, values))):
        return ""
    try:
        days = {h.lastgroup: _table_day(v.group()) for h, v in zip(heads, values)}
    except ValueError:
        return ""
    issued = days["issue"]
    if not 1900 <= issued.year <= _GuardDate.today().year + 1 or issued >= days["due"]:
        return ""
    # Additional issue dates or detached values must still trigger review.
    rest = "\n".join(lines[:i] + [""] + lines[j+1:])
    if any(m.lastgroup == "issue" for m in _table_head.finditer(rest)):
        return ""
    if any(entry["kind"] != "other" for entry in _table_candidates(rest)):
        return ""
    return issued.isoformat()


_before_table_dates = dated_text
_before_table_guard = _guard_date
_before_table_evidence = _guard_evidence
_before_table_install = install


def dated_text(text):
    current = _table_scope.get()
    if current and current[0] is text:
        return {current[1]}
    return _before_table_dates(text)


def _table_detail(day):
    return f"Date d’émission du {day} confirmée dans la colonne de facturation et par l’IA."


def _table_agrees(day, fields):
    if (not day or fields.get("document_type") != "invoice"
            or fields.get("coverage_warning") or fields.get("document_subtype")
            or type(fields.get("invoice_count")) is not int or fields["invoice_count"] != 1
            or fields.get("invoice_date") != day
            or {"document_type", "invoice_count", "invoice_date"}.intersection(
                fields.get("uncertain_fields") or ())):
        return False
    # A contradictory citation cannot be used to corroborate the field.
    evidence = fields.get("evidence") or {}
    if not isinstance(evidence, dict):
        return False
    proof = evidence.get("invoice_date")
    if not proof:
        return True
    entries = _table_candidates(proof) if isinstance(proof, str) else []
    return len(entries) == 1 and entries[0]["date"] == day and entries[0]["kind"] == "issue"


def _table_classifier(original, confidence):
    @_date_wraps(original)
    def classify(session, text, layout=None):
        day = _table_date(text)
        if day is None:
            return original(session, text, layout)
        fields = (layout or {}).get("chatgpt_fields") or {}
        agreed = _table_agrees(day, fields)
        # Scope the refinement to this call. The original text, OCR and all
        # other classification and conflict checks stay intact.
        token = _table_scope.set((text, day) if agreed else None)
        try:
            result = original(session, text, layout)
        finally:
            _table_scope.reset(token)
        if getattr(result.confidence.get("ai"), "method", "") == "document_ambiguous":
            return result
        method = getattr(result.confidence.get("invoice_date"), "method", "")
        if agreed and str(result.invoice_date) == day and method == "text_and_ai":
            result.confidence["invoice_date"] = confidence(.97, _table_method, _table_detail(day))
        elif method != "document_conflict":
            result.invoice_date = None
            result.confidence["invoice_date"] = confidence(
                0., "document_conflict", "Vérifiez la date d’émission et la colonne d’échéance.")
        return result
    return classify


@_date_wraps(_before_table_install)
def install(app):
    result = _before_table_install(app)
    from app.api import documents as d
    from app.pipeline.decide import heuristics as h
    h.classify = d.classify = _table_classifier(h.classify, h.FieldConfidence)
    return result


def _guard_date(text, invoice_date, checks):
    day = _table_date(text)
    if day is None:
        return _before_table_guard(text, invoice_date, checks)
    return bool(day and day == str(invoice_date))


def _guard_evidence(session, doc, archive, d):
    # Re-read the actual stored columns. A retained marker alone cannot
    # validate a changed text, and an old unverified read has no marker.
    mark = (doc.confidence or {}).get("invoice_date") or {}
    day = _table_date(doc.extracted_text or "")
    if ((mark.get("method") == _table_method) != (day is not None)
            or (day is not None and (not day or mark.get("detail") != _table_detail(day)))):
        return "Confirmez la date de facture sur le document."
    return _before_table_evidence(session, doc, archive, d)
