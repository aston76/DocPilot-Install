"""Append to docpilot_dates. Keep the existing parser and its conflict rules."""

# candidates() strips accents before finding labels. Fällig therefore becomes
# fallig, while the common ASCII transliteration Faellig keeps the extra e.
# Match the whole label so a trailing "Datum" cannot become a generic date.
OTHER = (
    r"\b(?:fae?llig\w*|zahlungs(?:ziel|frist|termin|datum)|leistungs(?:datum|zeitraum)|"
    r"versanddatum|liefer\w*|auftrag\w*|bestell\w*)(?:[ -]+datum)?\b|"
    r"\b(?:paiement|reglement|expedition|prestation|a\s+payer\s+(?:le|avant))\b|"
    r"\b(?:pagamento|ordine|spedizione|consegna|da\s+pagare\s+entro)\b|"
    + OTHER
)
ISSUE = (
    r"\b(?:rechnungs[ -]+datum|date\s+de\s+facturation|data\s+(?:di\s+)?emissione)\b|"
    + ISSUE
)
LABELS = re.compile(
    rf"(?P<issue>{ISSUE})|(?P<other>{OTHER})|(?P<generic>\b(?:date|datum|data|fecha)\b)",
    re.I,
)


def invoice_dates(text):
    entries = candidates(text)
    # Two headings followed by two dates (possibly on the next line) lose
    # their column alignment in plain text. Never apply the last heading to
    # the first value. Preserve both as a conflict for the existing verifier.
    for first, second in zip(entries, entries[1:]):
        if first["date"] == second["date"]:
            continue
        header = first["evidence"]
        if len(NUMERIC.findall(header)) != 1:
            continue
        kinds = {m.lastgroup for m in LABELS.finditer(header)}
        if not {"issue", "other"} <= kinds:
            continue
        values = list(NUMERIC.finditer(second["evidence"]))
        if second["kind"] == "unlabelled" or (
            len(values) >= 2 and not LABELS.search(second["evidence"], values[-2].end())
        ):
            return {first["date"], second["date"]}
    explicit = {e["date"] for e in entries if e["kind"] == "issue"}
    return explicit or {e["date"] for e in entries if e["kind"] == "generic"}
