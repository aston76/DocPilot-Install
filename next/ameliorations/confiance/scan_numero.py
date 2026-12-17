
# app.pipeline.observe.extractor, after entete.py. Never strip a letter or a
# prefix from a proposed reference. Re-read the title from the original image.
_nr_previous_fix = _scan_header_fix
_nr_mark = _scan_re.compile(
    r"(?im)^[ \t]*facture[ \t]+n[°º][ \t]+(?:o|[a-z]{1,2}[\])])[ \t]+"
    r"([a-z0-9][a-z0-9'./_-]{2,39})[ \t]*\r?$"
)
_nr_titles = _scan_re.compile(r"(?im)^[ \t]*(?:facture|invoice|rechnung|fattura)\b")


def _scan_header_fix(text, fields, read):
    damaged = _nr_mark.search(text)
    if not damaged:
        return _nr_previous_fix(text, fields, read)
    import document_checks as dc
    if (not fields or fields.get("document_type") != "invoice" or fields.get("document_subtype")
            or type(fields.get("invoice_count")) is not int or fields["invoice_count"] != 1
            or fields.get("uncertain_fields") or fields.get("coverage_warning")
            or not all(isinstance(fields.get(k), str) and fields[k].strip()
                       for k in ("invoice_number", "supplier", "creditor", "invoice_date", "currency", "total_due"))
            or len(_nr_titles.findall(text)) != 1 or dc._lx_references(text)
            or dc.title(text) or dc.separate_slip(text) or dc.invoice_conflicts(text)):
        return text
    ref = damaged[1]
    if ref != fields["invoice_number"] or not any(c.isdigit() for c in ref):
        return text
    issuer = dc._lx_party_key(fields["supplier"])
    buyer = dc._lx_party_key(fields["creditor"])
    if not issuer or not buyer or issuer == buyer or dc._lx_parties(text) != ({issuer}, {buyer}):
        return text
    for dpi in (200, 160):
        crop = read(dpi)
        if (not crop or dc.invoice_header(crop) != ref or dc.invoice_conflicts(crop)
                or len(_nr_titles.findall(crop)) != 1):
            return text
        # A footer issuer may be outside the crop. Require at least one matching
        # role in each crop and reject any contradiction with the full page.
        sellers, buyers = dc._lx_parties(crop)
        if not (sellers or buyers) or sellers - {issuer} or buyers - {buyer}:
            return text
        lines = [line for line in crop.splitlines() if dc.invoice_header(line) == ref]
        if len(lines) != 1:
            return text
    # Preserve the original OCR. Only append a line read from the image.
    updated = text + "\n" + lines[0]
    if dc.invoice_header(updated) == ref and not dc.invoice_conflicts(updated):
        return updated
    return text
