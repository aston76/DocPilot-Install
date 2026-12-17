_guard_before_months = _guard_date

def _guard_date(text, invoice_date, checks):
    from docpilot_dates import _calendar_text, candidates
    clean = _calendar_text(text)
    if clean!=text:
        kinds = {e['kind'] for e in candidates(clean) if e['date']==str(invoice_date)}
        if 'other' in kinds and 'issue' not in kinds:
            return False
    return _guard_before_months(text, invoice_date, checks)
