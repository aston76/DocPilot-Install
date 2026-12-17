"""Append to docpilot_auto_engine after the filing checks."""

_guard_date_before_labels = _guard_date


def _guard_date(text, invoice_date, checks):
    if not _guard_date_before_labels(text, invoice_date, checks):
        return False
    # A printed date in a title may lack a label. The presence check in the
    # original fallback must not also accept a due, order or delivery date.
    from docpilot_dates import candidates

    value = _GuardDate.fromisoformat(str(invoice_date))
    # The original check accepts two-digit years too. Expand only the date
    # already under review, without guessing a century during extraction.
    short = rf"\b0?{value.day}[./-]0?{value.month}[./-]{value.year % 100:02d}\b"
    expanded = re.sub(short, value.isoformat(), text)
    kinds = {entry["kind"] for entry in candidates(expanded)
             if entry["date"] == value.isoformat()}
    return "other" not in kinds or bool(kinds & {"issue", "generic"})
