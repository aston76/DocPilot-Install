
# Append to document_checks after ref.py. These readers are also used on old
# documents. Do not change stored values or remember text between calls.
_lx_header_before = invoice_header
_lx_slip = re.compile(
    r"(?i)\b(?:section\s+(?:de\s+)?paiement|payment\s+part|zahlteil|sezione\s+(?:di\s+)?pagamento)\b"
)
_lx_currency = r"(?:CHF|EUR|GBP|USD|€|£|Frs?\.)"
_lx_label = re.compile(
    r"(?i)^(?:(?P<balance>solde (?:net )?(?:a payer|du)|reste a (?:payer|regler)|"
    r"net a (?:payer|regler)|(?:montant|total) a (?:payer|regler)|a payer|total en notre faveur|"
    r"(?:balance|amount|total) due|amount payable|zahlbetrag|zu zahlen|zahlbarer betrag|"
    r"(?:totale|importo|saldo) da pagare)|"
    r"(?P<gross>total t\.?t\.?c\.?(?: gesamtbetrag)?|total (?:facture|tva (?:incluse|comprise)|including vat)|"
    r"rechnungsbetrag|rechnungstotal|bruttobetrag|gesamtsumme|grand total|invoice total|"
    r"totale (?:fattura|documento|iva inclusa))|(?P<net>total net)|(?P<plain>total|totale))"
    r"(?=\s|:|$)"
)
_lx_value = re.compile(
    r"(?i)[: ]*(?:(?:en|in) )?(?P<before>" + _lx_currency + r")?[: ]*"
    r"(?P<inclusive>ttc|t\.t\.c\.|inkl\.? mwst\.?)?[: ]*"
    r"(?P<value>" + MONEY + r") *(?P<after>" + _lx_currency + r")?"
    r"(?: *(?:paiement\b|date d['’ ]echeance\b|echeance\b|payment terms\b).*)?"
)
_lx_adjustment = re.compile(
    r"(?i)^(?:acompte(?: verse| recu)?|avance|deja paye|total paye(?: a ce jour)?|"
    r"paid|amount paid|deposit|anzahlung|bereits bezahlt|acconto|gia pagato)"
    r"[: ]+(?:[-−] *)?(" + _lx_currency + r")?[: ]*[-−]? *(" + MONEY + r") *(" + _lx_currency + r")?$"
)
_lx_scadenze = re.compile(
    r"^scadenze.{0,48}\btot\..{0,64}\b(?:eur|chf)\b.{0,30}\b(chf|eur) (" + MONEY + r")$"
)
_lx_tax_table = re.compile(
    r"^total (chf|eur) h\.?t\.? *(" + MONEY + r") "
    r"total *(?:e|eur|chf)? *t\.?v\.?a\.? *(" + MONEY + r") "
    r"total *(?:e|eur|chf)? *t\.?t\.?c\.? *(" + MONEY + r")$"
)


def _lx_money_line(s):
    # Keep currency symbols and Swiss thousands separators through ASCII folding.
    s = s.replace("’", "'").replace("−", "-").replace("€", " EUR ").replace("£", " GBP ")
    return norm(s)


def _lx_code(code):
    if code:
        return "CHF" if code.lower() in ("fr.", "frs.") else code.upper()


def _lx_amount(s):
    return cents(s) if len(s) <= 26 else None


def _lx_qr(slip):
    # A payment slip alone must never supply a payable total. Require the same
    # currency/amount twice and an independent match on the face of the invoice.
    matches = [(_lx_amount(v), c.upper()) for c, v in re.findall(
        r"(?i)\b(CHF|EUR)[ \t]+(" + MONEY + r")(?![0-9.,])", slip
    )]
    if len(set(matches)) > 1 or any(not v for v, _ in matches):
        return False
    return matches


def printed_due(text):
    """Return (minor units, optional currency), None for no proof, False for conflict."""
    if not text:
        return None
    clean = text.replace("\xa0", " ").replace("\u202f", " ").replace("\u2009", " ")
    parts = _lx_slip.split(clean)
    if len(parts) > 2:
        return False
    body = parts[0]
    qr = None
    slips = []
    tails = []
    if len(parts) == 2:
        # OCR sometimes appends "Amount due CHF 515.50" for "CHF 2 515.50".
        # Strip only this exact generated line from the QR section, then check
        # every such line against both the actual slip and the invoice below.
        suffix = re.compile(r"(?m)^Amount due (CHF|EUR) (\d{1,15}\.\d{2})[ \t]*\r?$")
        tails = [(cents(v), c) for c, v in suffix.findall(parts[1])]
        slips = _lx_qr(suffix.sub("", parts[1]))
        if slips is False:
            return False
        if len(slips) >= 2:
            qr = slips[0]
    codes = set()
    totals = {"balance": set(), "gross": set(), "net": set(), "plain": set()}
    adjustments = []
    for line in body.splitlines():
        s = _lx_money_line(line)
        table = _lx_tax_table.fullmatch(s)
        if table:
            amounts = [_lx_amount(v) for v in table.groups()[1:]]
            if None in amounts or amounts[0] + amounts[1] != amounts[2]:
                return False
            if len(set(re.findall(r"chf|eur", s))) != 1:
                return False
            codes.add(table[1].upper())
            totals["gross"].add(amounts[2])
            continue
        if slips and s.startswith("scadenze"):
            # Italian invoice tables repeat the final total in two columns.
            # Only use the rightmost labelled currency with a matching QR value.
            last = _lx_scadenze.fullmatch(s)
            if last:
                if (_lx_amount(last[2]), last[1].upper()) != slips[0]:
                    return False
                totals["gross"].add(slips[0][0])
                codes.add(slips[0][1])
            continue
        label = _lx_label.match(s)
        if not label:
            paid = _lx_adjustment.fullmatch(s)
            if paid:
                value = _lx_amount(paid[2])
                if value is None:
                    return False
                codes.update(_lx_code(v) for v in (paid[1], paid[3]) if v)
                adjustments.append(value)
            continue
        tail = s[label.end():]
        found = _lx_value.fullmatch(tail)
        if not found:
            # No amount from a date, a tax/quantity row, a negative credit,
            # an unsupported currency, or several amounts in different columns.
            if re.match(r"^ (?:h\.?t\.?|hors taxe|excl|avant |par )", tail):
                continue
            if label.lastgroup != "plain" and re.search(MONEY, tail):
                return False
            if re.match(r"[: ]*(?:(?:chf|eur|usd|gbp) *)?(?:[\-(] *\d|\d+[.,]\d{2} *(?:-|[a-z]{3}\b))", tail):
                return False
            continue
        value = _lx_amount(found["value"])
        if value is None:
            return False
        codes.update(_lx_code(v) for v in (found["before"], found["after"]) if v)
        totals["gross" if found["inclusive"] else label.lastgroup].add(value)
    if slips:
        codes.add(slips[0][1])
    if len(codes) > 1:
        return False
    # Priority applies to weaker labels only. Two explicit balances or a
    # disagreement with TTC without a matching payment must be reviewed.
    selected = next((values for values in totals.values() if values), None)
    if not selected and qr:
        # Existing reader also verifies right-aligned "À payer" columns.
        checked = payment(clean) if re.search(r"(?im)[ \t]{3,}(?:[aà] payer|total[ \t]+(?:chf|eur))\b", body) else None
        if checked is False:
            return False
        if checked and checked == qr:
            selected = {checked[0]}
        elif tails and all(pair == qr for pair in tails) and re.search(r"(?im)^[ \t]*payable\b", body):
            vals = re.findall(r"(?im)^[ \t]*payable\b[^\n]*?\b(CHF|EUR)[ \t]+(" + MONEY + r")[ \t]*\r?$", body)
            if {(_lx_amount(v), c.upper()) for c, v in vals} != {qr}:
                return False
            selected = {qr[0]}
    if not selected:
        return None
    if len(selected) != 1 or len(totals["gross"]) > 1:
        return False
    due = next(iter(selected))
    if totals["balance"] and totals["gross"]:
        gross = next(iter(totals["gross"]))
        if gross != due + sum(adjustments):
            return False
    elif totals["balance"] and totals["plain"] and adjustments:
        if totals["plain"] != {due + sum(adjustments)}:
            return False
    elif not totals["balance"] and sum(adjustments):
        return False  # A paid deposit alone cannot establish the remainder.
    if slips and (due != slips[0][0] or (codes and slips[0][1] not in codes)):
        return False
    for value, code in tails:
        if (codes and code not in codes) or (value != due and not (qr and due >= 100000 and value == due % 100000)):
            return False
    return due, next(iter(codes), None)


_lx_reference = re.compile(
    r"(?im)^[ \t]*(?:ordre[ \t]+n[°ºo.]?[ \t:]+[\w./-]+[ \t]*[-–][ \t]*)?"
    r"(?P<label>(?:facture|invoice|rechnung|fattura)(?:[ \t-]*(?:number|nummer|numero|n[°ºor]?\.?|#))?"
    r"|(?:n[°ºo]?\.?|num[ée]ro)[ \t]+(?:de[ \t]+)?(?:facture|fattura)|rechnungs(?:nummer|[- ]?nr\.?))"
    r"[ \t:]+(?P<ref>[a-z0-9][a-z0-9'./_-]{2,39}(?:[ \t]+/[ \t]+\d{1,12})?)"
    r"(?:[ \t]+(?:du|vom|del|dated|date[ \t]*:|[^\W\d_]{2,35},)[ \t]+\d{1,4}[./-]\d{1,2}[./-]\d{2,4}"
    r"(?:[ \t]+(?:page|seite|pagina|n[°ºo]?[ \t]+(?:cde|commande))\b[^\r\n]*)?)?[ \t]*\r?$"
)
_lx_other = re.compile(
    r"\b(?:avoir|pro[ -]?forma|note de credit|credit note|gutschrift|rappel|devis|offerte|"
    r"annulee|storno|nota di credito|mahnung|lieferschein|sollecito|facture d[ ']?acompte)\b"
)


def _lx_references(text):
    refs = {}
    columns = re.search(r"(?i)no de client\s+no de facture", text)
    if columns:
        # The second number is reliable only with repeated client, reference
        # and date on two distinct page numbers (legacy column reader).
        confirmed = repeated_number(text.replace("\r\n", "\n"))
        if confirmed:
            refs[confirmed] = confirmed
    for m in re.finditer(r"(?im)^[ \t]*\S[^\r\n]{1,80}?[ \t]{4,}facture[ \t]*n[°ºo]\.?[ \t:]+(\d{4,15})[ \t]*\r?$", text):
        refs[m[1]] = m[1]
    for m in _lx_reference.finditer(text):
        ref = m["ref"]
        if not ref[-1].isalnum() or not re.search(r"\d", ref):
            continue
        if re.fullmatch(r"\d{1,4}[./-]\d{1,2}[./-]\d{2,4}|\d+[.]\d{2}", ref):
            continue
        if norm(m["label"]) == "numero fattura":
            if columns or re.search(r"(?im)^[ \t]*" + re.escape(ref) + r"[ \t]{2,}[^\n]{3,130}\b\d+[,.]\d{2}\b", text):
                continue
        refs.setdefault(re.sub(r"\s+", "", ref).casefold(), ref)
    return tuple(refs.values())


def invoice_header(text):
    if not text or title(text) or separate_slip(text) or _lx_other.search(norm(text)):
        return None
    refs = _lx_references(text)
    if len(refs) != 1:
        return None
    # Keep invoice2data's original spelling where the two readers agree.
    old = _lx_header_before(text)
    if old and old.casefold() == refs[0].casefold():
        return old
    return refs[0]


def invoice_conflicts(text):
    if not text:
        return ()
    reasons = []
    if len(_lx_references(text)) > 1:
        reasons.append("Plusieurs numéros de facture. Vérifiez les pages avant de classer.")
    if printed_due(text) is False:
        reasons.append("Vérifiez le solde, la devise et le bulletin de paiement.")
    issuers, buyers = _lx_parties(text)
    if len(issuers) > 1:
        reasons.append("Plusieurs émetteurs sont indiqués. Vérifiez le fournisseur.")
    if issuers & buyers:
        reasons.append("Même société indiquée comme fournisseur et comme client.")
    return tuple(reasons)


_lx_issuer = re.compile(
    r"(?i)^(?:fournisseur|[ée]metteur|factur[ée] par|facture [ée]mise par|supplier|seller|issued by|"
    r"lieferant|rechnungssteller|fornitore|emittente|cedente[ /]prestatore)\s*[:：]\s*(.{2,100})$"
)
_lx_buyer = re.compile(
    r"(?i)^(?:client|destinataire|acheteur|factur[ée] [àa]|adresse de facturation|customer|buyer|bill(?:ed)? to|"
    r"rechnungsempf[äa]nger|kunde|rechnungsadresse|cliente|destinatario|cessionario[ /]committente)\s*[:：]\s*([^:：]{2,100})$"
)
_lx_contact = re.compile(
    r"\b(?:client|acheteur|destinataire|facture a|facturation|livraison|expedition|"
    r"customer|buyer|bill(?:ed)? to|ship to|delivery|kunde|lieferadresse|rechnungsempfanger|"
    r"versand|cliente|destinatario|consegna|payable par|zahlbar durch|pagabile da)\b"
)
_lx_domain = re.compile(r"(?i)(@|\bwww\.)([a-z0-9-]+\.[a-z]{2,})(?![\w.-]\w)")
_lx_personal_domains = {"gmail", "outlook", "hotmail", "yahoo", "icloud", "protonmail", "bluewin", "gmx", "live"}


def _lx_party_key(name):
    return re.sub(r"[^a-z0-9]", "", norm(name))


def _lx_parties(text):
    issuers, buyers = set(), set()
    for raw in text.splitlines():
        line = raw.strip()
        for rx, found in ((_lx_issuer, issuers), (_lx_buyer, buyers)):
            m = rx.fullmatch(line)
            if m and re.search(r"[^\W\d_]", m[1]) and "@" not in m[1]:
                key = _lx_party_key(m[1])
                if key:
                    found.add(key)
    return issuers, buyers


def explicit_supplier(text, suppliers):
    """Return the exact, unambiguous catalogue entry named by an issuer label."""
    if not text:
        return None
    issuers, buyers = _lx_parties(text)
    if len(issuers) != 1 or issuers & buyers:
        return None
    matches = [item for item in suppliers if _lx_party_key(item.name) in issuers]
    return matches[0] if len(matches) == 1 else None


def _lx_footer(text):
    # Do not attribute payer contact information on a QR slip to the issuer.
    body = _lx_slip.split(text, maxsplit=1)[0]
    lines = [s.strip() for s in body[-1100:].splitlines() if s.strip()]
    domains = {}
    for i, line in enumerate(lines):
        if _lx_contact.search(norm(" ".join(lines[max(0, i-2):i+1]))):
            continue
        for prefix, host in _lx_domain.findall(line.lower()):
            domains.setdefault(host, set()).add(prefix)
    if len(domains) != 1:
        return None
    host, evidence = next(iter(domains.items()))
    stem = host.split(".")[0].replace("-", "")
    if len(stem) < 5 or stem in _lx_personal_domains:
        return None
    return lines, stem, evidence


def known_footer(text, suppliers):
    if not text:
        return None
    footer = _lx_footer(text)
    if not footer:
        return None
    issuers, buyers = _lx_parties(text)
    lines, host, _ = footer
    candidates = []
    for item in suppliers:
        if domain_key(item.name) != host or not re.search(r" (?:sa|sarl|ag|gmbh|srl|ltd)$", norm(item.name)):
            continue
        key = _lx_party_key(item.name)
        if key in buyers or (issuers and issuers != {key}):
            continue
        for i, line in enumerate(lines):
            if re.match(re.escape(norm(item.name)) + r"(?:\W|$)", norm(line)) and not _lx_contact.search(
                norm(" ".join(lines[max(0, i-2):i+1]))
            ):
                candidates.append(item)
                break
    return candidates[0] if len(candidates) == 1 else None


def _lx_customers(lines, heading, host):
    customers = {}
    for i, line in enumerate(lines[:30]):
        customer = _lx_buyer.fullmatch(line)
        if not customer:
            if i >= heading or i+2 >= len(lines) or len(line) > 85 or not re.search(r"[^\W\d_]", line):
                continue
            if not re.search(r"\b(?:rue|route|chem\w{0,3}in|avenue|ch\.|via|place|boulevard|strasse|street|road) ", norm(lines[i+1])):
                continue
            if not re.match(r"^(?:[A-Z]{1,2}-)?\d{4,5}\s+\D", lines[i+2]):
                continue
            if re.search(r"\b(?:livraison|expedition|delivery|versand|consegna)\b", norm(" ".join(lines[max(0,i-2):i+1]))):
                continue
        name = customer[1] if customer else line
        if "@" in name or not re.search(r"[^\W\d_]", name):
            continue
        if domain_key(name) == host:
            return None  # The company's own billing address contradicts a sale.
        customers.setdefault(norm(name), name)
    return customers


def read_roles(text, companies):
    if not text or title(text) or separate_slip(text) or _lx_other.search(norm(text)):
        return None
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    heading = next((i for i, s in enumerate(lines) if re.match(r"(?i)^(?:facture|invoice|rechnung|fattura)\b", s)), None)
    if heading is None:
        return None
    issuers, buyers = _lx_parties(text)
    if issuers:
        matches = [name for name in companies if issuers == {_lx_party_key(name)}]
    else:
        footer = _lx_footer(text)
        if not footer or footer[2] != {"@", "www."}:
            return None
        matches = [name for name in companies if domain_key(name) == footer[1]]
    if len(matches) != 1 or _lx_party_key(matches[0]) in buyers:
        return None
    host = domain_key(matches[0])
    customers = _lx_customers(lines, heading, host)
    # A matching site and e-mail can both belong to the buyer. Require a
    # separate customer block, or the explicit issuer label above.
    if customers is None or (not issuers and not customers):
        return None
    client = next(iter(customers.values())) if len(customers) == 1 else None
    return matches[0], client
