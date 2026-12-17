# Local, independent re-read for a single scanned invoice. Never take missing
# text from model output or from the directory. The second OCR must reproduce it.
def _scan_header_rows(page, dpi):
    rect = page.rect
    clip = fitz.Rect(0, 0, rect.width, rect.height * .40)
    if max(clip.width, clip.height) * dpi / 72 > 3000:
        return ""
    pix = page.get_pixmap(dpi=dpi, clip=clip, alpha=False)
    with fitz.open("pdf", pix.pdfocr_tobytes(language="fra+eng+ita+deu")) as ocr:
        words = ocr[0].get_text("words")
    # Tesseract sometimes separates the degree mark after N° into an extra
    # overlapping box and puts the number in a new text block. Use geometry.
    groups = []
    for word in sorted(words, key=lambda w: (w[1]+w[3],w[0])):
        center = (word[1]+word[3])/2
        if not groups or abs(center-groups[-1][0]) > 2.5:
            groups.append((center,[]))
        groups[-1][1].append(word)
    rows = []
    for _, row in groups:
        line, end = [], None
        for left,top,right,bottom,token,*_ in sorted(row):
            if end is not None and left-end>max(25, 2*(bottom-top)):
                rows.append(" ".join(line))
                line = []
            if (line and line[-1].lower() in ("n°","nº") and left-end < 6
                    and right-left < .6*(bottom-top)
                    and _scan_re.fullmatch(r"[°º©()]|\([oO©]\)", token)):
                continue
            line.append(token)
            end = right
        rows.append(" ".join(line))
    return "\n".join(rows)


def _scan_header_fix(text, fields, read):
    import document_checks as dc
    if (not fields or fields.get("document_type") != "invoice" or fields.get("invoice_count") != 1
            or fields.get("uncertain_fields") or not all(isinstance(fields.get(k),str) and fields[k]
            for k in ("invoice_number","supplier","creditor","invoice_date","currency","total_due"))
            or dc.title(text) or dc.separate_slip(text) or dc.invoice_conflicts(text)):
        return text
    issuer = dc._lx_party_key(fields["supplier"])
    buyer = dc._lx_party_key(fields["creditor"])
    issuers, buyers = dc._lx_parties(text)
    if not issuer or not buyer or issuer == buyer or issuers != {issuer} or len(buyers)!=1:
        return text
    number = fields["invoice_number"]
    refs = dc._lx_references(text)
    if refs and refs!=(number,):
        return text
    old = next(iter(buyers))
    if old == buyer and refs:
        return text
    # A dropped letter can be corroborated. No substitution, fuzzy entity
    # search or replacement of a different company is allowed.
    if old != buyer and not (len(old)>=8 and len(buyer)==len(old)+1 and
            any(buyer[:i]+buyer[i+1:]==old for i in range(len(buyer)))):
        return text
    if not refs:
        # Do not replace a damaged title carrying a different identifier.
        for line in text.splitlines():
            if _scan_re.match(r"(?i)^\s*(?:facture|fattura|rechnung|invoice)\b(?!\s+(?:date|total)\b)",line):
                if any(c.isdigit() for c in line) and not _scan_re.fullmatch(
                    r"(?i)\s*(?:facture|fattura|rechnung|invoice)\s+(?:n[°ºor]?\.?|#)\s+"
                    r"(?:[°º©]|[([li]?[eo©][)\]])?\s*" + _scan_re.escape(number) + r"\s*", line):
                    return text
    for dpi in (200,160):
        crop = read(dpi)
        if (dc._lx_parties(crop)!=({issuer},{buyer}) or dc.invoice_header(crop)!=number
                or dc.invoice_conflicts(crop)):
            return text
    result = text
    if old!=buyer:
        originals = [s for s in text.splitlines() if dc._lx_buyer.fullmatch(s.strip())]
        readings = [s for s in crop.splitlines() if dc._lx_buyer.fullmatch(s)]
        if len(originals)!=1 or len(readings)!=1 or text.count(originals[0])!=1:
            return text
        result = text.replace(originals[0], readings[0], 1)
    if not refs:
        titles = [s for s in crop.splitlines() if dc.invoice_header(s)==number]
        if len(titles)!=1:
            return text
        result += "\n"+titles[0]
    if dc.invoice_conflicts(result) or dc.invoice_header(result)!=number:
        return text
    return result


def _scan_verify(path,result):
    if result.ocr_used and result.page_count==1 and result.metadata.get("chatgpt_fields"):
        try:
            with fitz.open(path) as doc:
                page = scan_view(doc[0],0)
                updated = _scan_header_fix(result.text, result.metadata["chatgpt_fields"],
                                           lambda dpi:_scan_header_rows(page,dpi))
            if updated != result.text:
                result.metadata["ocr_header_verified"] = True
                result.text = updated
        except (OSError,RuntimeError,ValueError,TypeError,KeyError,AttributeError):
            # Optional re-read. No partial changes upon failure.
            pass
    return result
