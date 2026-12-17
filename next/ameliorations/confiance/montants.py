"""Append to document_checks after install_manual and the multilingual readers."""

_payments_setup = install_manual
_payments_original_due = printed_due
_payment_proof_page = re.compile(
    r"(?i)^\s*(?:p(?:age|agina)?\.?|seite)\s*\d+\s*[-—–:·|]?\s*"
)


_extra_balance = re.compile(
    r"\b(?:montant\s+(?:restant\s+)?d[uû]|reste\s+d[uû]|solde\s+(?:restant\s+)?[àa]\s+r[ée]gler|"
    r"solde\s+restant\s+[àa]\s+payer|restbetrag|offener\s+(?:rechnungs)?betrag|"
    r"noch\s+zu\s+(?:zahlen|bezahlen)|zu\s+(?:bezahlen|zahlender\s+betrag)|"
    r"importo\s+residuo(?:\s+da\s+pagare)?|(?:saldo|importo|totale)\s+da\s+versare|"
    r"saldo\s+residuo(?:\s+da\s+pagare)?|netto\s+da\s+pagare|"
    r"(?:outstanding|remaining)\s+balance|total\s+payable|amount\s+to\s+pay)\b", re.I
)


def _other_balances(text):
    # These labels can contradict a verified balance. They must not supply a
    # missing amount, a currency or any of the three required payment lines.
    if not text or not _extra_balance.search(text):
        return
    lines = text.splitlines()
    for i, raw in enumerate(lines):
        for label in _extra_balance.finditer(raw):
            prefix = raw[:label.start()]
            if prefix.strip() and not (prefix.rstrip().endswith(("|", ";"))
                                       or prefix.endswith(("  ", "\t"))):
                continue  # A passing mention in prose is not a payment cell.
            tail = raw[label.end():].strip(" \t:=")
            if not tail and i + 1 < len(lines):
                tail = lines[i + 1]
            tail = _lx_money_line(tail)
            if not (re.search(MONEY, tail) or re.match(
                    r"^(?:[a-z]{3}\s*[-+]?\s*\d|[-+]?\d[\d '.,-]*\s*[a-z]{3}\b)", tail)):
                continue
            found = _lx_value.fullmatch(tail)
            if not found:
                yield None, None
                continue
            codes = {_lx_code(c) for c in (found["before"], found["after"]) if c}
            if len(codes) > 1:
                yield None, None
            else:
                yield _lx_amount(found["value"]), next(iter(codes), None)


def printed_due(text):
    due = _payments_original_due(text)
    if due:
        for amount, code in _other_balances(text):
            if amount != due[0] or (code and due[1] and code != due[1]):
                return False
    return due


def _payment_preference(text, fields, local):
    """Reconcile the local *gross* guess before the normal consistency checks."""
    gross_guess, local_code, _, certain = local
    if (not certain or not gross_guess or not local_code
            or not isinstance(fields, dict) or fields.get("document_type") != "invoice"
            or fields.get("document_subtype") or fields.get("coverage_warning")
            or type(fields.get("invoice_count")) is not int or fields["invoice_count"] != 1
            or fields.get("currency") != local_code):
        return local
    uncertain = fields.get("uncertain_fields")
    value = fields.get("total_due")
    evidence = fields.get("evidence")
    if (not isinstance(uncertain, list) or uncertain
            or not isinstance(value, str) or not re.fullmatch(r"\d{1,15}[.,]\d{2}", value)
            or not isinstance(evidence, dict) or not isinstance(evidence.get("total_due"), str)):
        return local
    payable = cents(value)
    gross = gross_guess * 100
    if (not 0 < payable < gross or not _amount_payment_word.search(text) or
            _lx_slip.search(text) or separate_slip(text) or title(text) or
            re.search(r"(?i)\bQR[ -]?(?:bill|rechnung|facture|fattura)\b", text)):
        return local
    refs = _lx_references(text)
    if len(refs) > 1 or (refs and refs[0].casefold() != str(fields.get("invoice_number")).casefold()):
        return local
    if printed_due(text) != (payable, local_code) or next(_other_balances(text), None):
        return local

    # Require one explicitly labelled gross, one already-paid amount and one
    # explicit balance in document order and the same currency on all three.
    # Repeated page totals or duplicate prepayments require individual review.
    entries = []
    for raw in text.splitlines():
        line = _lx_money_line(raw)
        paid = _lx_adjustment.fullmatch(line)
        if paid:
            kind, raw_value = "paid", paid[2]
            codes = (paid[1], paid[3])
        else:
            label = _lx_label.match(line)
            if not label:
                continue
            found = _lx_value.fullmatch(line[label.end():])
            if not found:
                continue
            kind, raw_value = label.lastgroup, found["value"]
            codes = (found["before"], found["after"])
        if {_lx_code(c) for c in codes if c} != {local_code}:
            return local
        entries.append((kind, _lx_amount(raw_value), line, raw_value))
    if [entry[0] for entry in entries] != ["gross", "paid", "balance"]:
        return local
    billed, paid, balance = entries
    if (billed[1] != gross or not paid[1] or balance[1] != payable
            or billed[1] - paid[1] != payable):
        return local

    # The cited line must really be present. Only normalize typography and
    # the optional page prefix. Never trust an amount or citation on its own.
    for field in ("total_due", "currency"):
        quote = evidence.get(field)
        if (not isinstance(quote, str) or len(quote) > 250
                or _lx_money_line(_payment_proof_page.sub("", quote)) != balance[2]):
            return local
    return Decimal(payable).scaleb(-2), local_code, balance[3], True


def _install_payment_comparison(h, documents):
    import threading
    context = threading.local()
    find = h.find_amount
    classify = h.classify

    @wraps(find)
    def amount(text):
        local = find(text)
        active = getattr(context, "invoice", None)
        if not active or text is not active[0]:
            return local
        return _payment_preference(text, active[1], local)

    @wraps(classify)
    def compare(session, text, layout=None):
        previous = getattr(context, "invoice", None)
        context.invoice = (text, (layout or {}).get("chatgpt_fields"))
        try:
            return classify(session, text, layout)
        finally:
            context.invoice = previous

    h.find_amount = amount
    h.classify = documents.classify = compare


def install_manual(app):
    _payments_setup(app)
    from app.api import documents
    from app.pipeline.decide import heuristics
    _install_payment_comparison(heuristics, documents)
