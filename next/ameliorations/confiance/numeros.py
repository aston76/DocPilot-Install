
# document_checks. The shared title reader feeds both invoice_header and
# invoice_conflicts, so a second accented reference also blocks filing.
_fr_label = "number|nummer|numero|"
if _lx_reference.pattern.count(_fr_label) != 1:
    raise RuntimeError("Format du lecteur de références incompatible.")
_lx_reference = re.compile(
    _lx_reference.pattern.replace(_fr_label, "number|nummer|num[ée]ro|"),
    _lx_reference.flags,
)

# An explicit page counter is not part of the reference. Parse it on every
# page so a second invoice cannot disappear from the conflict check.
_number_refs_before_page = _lx_references
_number_page_suffix = re.compile(
    r"(?im)(?<![ \t])[ \t]+(?:page|seite|pagina)[ \t]*:?[ \t]*\d{1,4}"
    r"(?:[ \t]*(?:/|sur|von|di|of)[ \t]*\d{1,4})?[ \t]*(?=\r?$)"
)

def _lx_references(text):
    return _number_refs_before_page(_number_page_suffix.sub("", text))
