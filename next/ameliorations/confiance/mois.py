"""Month names in labelled dates. Keep original text and evidence for diagnostics."""
_month_numbers = {
    token: i
    for i, variants in enumerate((
        'janvier januar gennaio', 'février fevrier februar febbraio', 'mars märz maerz marz marzo',
        'avril april aprile', 'mai maggio', 'juin juni giugno', 'juillet juli luglio',
        'août aout august agosto', 'septembre september settembre',
        'octobre oktober ottobre','novembre november','décembre decembre dezember dicembre'
    ), 1)
    for token in variants.split()
}
_month_numbers.update({name: i for i, name in enumerate(
    "january february march april may june july august september october november december".split(), 1)})
_month_date = re.compile(
    r"(?<![\w./-])(1er|\d{1,2})\.?[ \t\u00a0]+(" + "|".join(_month_numbers)
    + r")[ \t\u00a0]+(\d{4})(?![\w/-])",re.I)
_numeric_invoice_dates = invoice_dates

def _calendar_text(text):
    def replace(match):
        day, month, year = match.groups()
        try:
            return date(int(year),_month_numbers[month.lower()],int(day.lower().removesuffix("er"))).isoformat()
        except (ValueError,KeyError):
            return match.group()
    return _month_date.sub(replace, text or "")

def invoice_dates(text):
    clean = _calendar_text(text)
    if clean == text:
        return _numeric_invoice_dates(text)
    # Month names never turn an unlabelled service period or generic date
    # into proof of issue. Include them when checking multiple issue dates.
    entries = candidates(clean)
    if any(e['kind']=='issue' for e in entries):
        return _numeric_invoice_dates(clean)
    return _numeric_invoice_dates(text)
