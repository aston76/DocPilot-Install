
# Extend the role labels without treating addresses, IBAN recipients or
# third-party delivery references as sellers or billed customers.
def _lang_label(pattern, alternatives):
    # PDF layout extraction can insert extra spaces between words of a label.
    header, value = pattern.pattern.split(r")\s*[:：]", 1)
    header = header.replace("^(?:", "^(?:" + alternatives + "|", 1)
    return re.compile(re.sub(r"(?<!\[) (?!/)", lambda _:r"[ \t]+",header)
                      + r")\s*[:：]" + value, pattern.flags)

_lx_issuer = _lang_label(_lx_issuer, (
    r"vendeur|[ée]mise par|factur[ée]e? par|prestataire|"
    r"verk(?:ä|ae|a)ufer|rechnungs(?:aussteller|stellerin)|"
    r"venditore|fattura emessa da|cedente\s*/\s*prestatore"))
_lx_buyer = _lang_label(_lx_buyer, (
    r"facture adress[ée]e [àa]|rechnungs(?:empfaenger|anschrift)|rechnung an|"
    r"intestatario(?: fattura)?|fatturato a|cessionario\s*/\s*committente"))

_lang_base_parties = _lx_parties
_lang_role_separator = re.compile(
    r"(?:[ \t]{2,}|\t+|[ \t]*\|[ \t]*)(?:" + "(?=" +
    "|".join(rx.pattern.split("^",1)[1].split("[:：]",1)[0] + "[:：]"
             for rx in (_lx_issuer, _lx_buyer)) + "))", re.I)

def _lx_parties(text):
    # Preserve addresses and long names. Only split a physical row when both
    # cells are explicit labelled parties, including two contradictory issuers.
    if not text or not re.search(r"[:：][^\r\n]*[:：]", text):
        return _lang_base_parties(text)
    rows = []
    for line in text.splitlines():
        cells = _lang_role_separator.split(line.strip())
        if (len(cells) >= 2 and all((_lx_issuer.fullmatch(s) or _lx_buyer.fullmatch(s))
                                    and s.count(':') + s.count('：') == 1 for s in cells)):
            rows.extend(cells)
        else:
            rows.append(line)
    return _lang_base_parties("\n".join(rows))
