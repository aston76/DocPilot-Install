"""Append to document_checks after lecture.py. No amounts derived from geography."""

_amount_base_due = printed_due
_amount_base_number = invoice_header
_amount_base_roles = read_roles

# Keep the three capture groups consumed by printed_due. Match paid amounts
# only, never a future deposit, a discount condition or a line item.
_amount_paid = (
    r"(?:acompte(?: (?:deja )?(?:verse|recu|paye))?|avance(?: versee)?|deja paye|"
    r"total paye(?: a ce jour)?|paid|amount paid|deposit(?: paid| received)?|paid deposit|"
    r"(?:geleistete |erhaltene |bereits geleistete )?anzahlung|anzahlung (?:geleistet|erhalten)|"
    r"bereits bezahlt|acconto(?: (?:gia )?(?:versato|pagato|ricevuto))?|gia pagato)"
)
_amount_paid_start = re.compile(r"^" + _amount_paid + r"(?=[: ])", re.I)
_lx_adjustment = re.compile(
    r"^" + _amount_paid + r"[: ]+(?:[-−] *)?(" + _lx_currency + r")?[: ]*[-−]? *("
    + MONEY + r") *(" + _lx_currency + r")?$", re.I
)
_amount_payment_word = re.compile(
    r"\b(?:acompte|avance|pay[ée]|deposit|paid|anzahlung|bezahlt|acconto|pagato)\b", re.I
)


def printed_due(text):
    result = _amount_base_due(text)
    if not result or not _amount_payment_word.search(text):
        return result
    # A currency on the prepayment by itself does not establish the currency
    # of the invoice. Do not promote it to a verified currency automatically.
    parts = _lx_slip.split(text, maxsplit=1)
    paid = False
    total_currency = False
    for raw in parts[0].splitlines():
        line = _lx_money_line(raw)
        if _amount_paid_start.match(line):
            if _lx_adjustment.fullmatch(line) and line.count("-") < 2:
                paid = True
            elif re.search(MONEY, line):
                return False
        label = _lx_label.match(line)
        if label:
            entry = _lx_value.fullmatch(line[label.end():])
            if entry and (entry["before"] or entry["after"]):
                total_currency = True
    if paid and result[1] and not total_currency:
        slip = _lx_qr(parts[1]) if len(parts) == 2 else None
        if not slip or len(slip) < 2 or slip[0] != result:
            return result[0], None
    return result


# A delivery reference in the metadata of a German invoice is not a delivery
# document. A standalone title, an attachment or a reference before the invoice
# must still trigger the existing conservative checks.
_amount_de_heading = re.compile(
    r"(?im)^[ \t]*rechnung[ \t]+(?:nr\.?|nummer|#)[ \t:]+[a-z0-9][a-z0-9'./_-]{2,39}[ \t]*\r?$"
)
_amount_de_delivery = re.compile(
    r"(?im)(?<!\S)lieferschein[ \t]*(?::|nr\.?[ \t:]+)[ \t]*"
    r"(?=[a-z0-9./_-]*\d)[a-z0-9][a-z0-9./_-]{1,38}[ \t]*\r?$"
)
_amount_de_date = re.compile(
    r"(?im)^[ \t]*rechnungsdatum[ \t:]+\d{1,4}[./-]\d{1,2}[./-]\d{2,4}\b"
)
_amount_de_total = re.compile(
    r"(?im)^[ \t]*(?:zahlbetrag|rechnungsbetrag|rechnungstotal|zu zahlen)\b"
)


def _amount_de_invoice(text):
    if not text or "lieferschein" not in text.lower():
        return text
    heading = _amount_de_heading.search(text)
    if not heading:
        return text
    issue = _amount_de_date.search(text, heading.end())
    total = _amount_de_total.search(text, heading.end())
    if (not issue or not total or issue.end() >= total.start()
            or "\f" in text[heading.end():total.start()]):
        return text
    references = list(_amount_de_delivery.finditer(text, issue.end(), total.start()))
    if not references or not printed_due(text):
        return text
    # Do not remove any other words, including titles on attached pages.
    for match in reversed(references):
        text = text[:match.start()] + " " * len("Lieferschein") + text[match.start() + len("Lieferschein"):]
    return text


def invoice_header(text):
    return _amount_base_number(_amount_de_invoice(text))


def read_roles(text, companies):
    return _amount_base_roles(_amount_de_invoice(text), companies)
