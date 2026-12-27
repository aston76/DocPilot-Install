"""Run offline against the trusted beta 50 package: python3.12 tools/test_invoice50.py PATH_TO_ZIP.

Exercise the real shipped correction, detection and review handlers with a
synthetic upstream reading, in-memory session and stubbed archive metadata.
"""

import ast
import contextvars
import json
import marshal
import re
import struct
import sys
import types
import unicodedata
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace as NS

if sys.version_info[:2] != (3, 12):
    raise SystemExit("Python 3.12 requis pour les objets code de cette version.")
if not __debug__:
    raise SystemExit("Exécuter sans -O pour vérifier les assertions.")

with zipfile.ZipFile(Path(sys.argv[1])) as z:
    assert json.loads(z.read("version.json"))["version"] == "v0.1.0-beta.50"
    e = z.read("DocPilot.exe")
    ui = z.read("web/assets/index-CEFd-v_U.support-beta50.js").decode()
    assert (
        ui.index("await saveArchiveDocumentType(l.id")
        < ui.index("const corrected=await F.correct(l.id")
        < ui.index("if(dpName40Review(corrected))")
    )
    assert "confirmed40&&!numberReview50" in ui
    assert "numberReview50&&confirmed40&&number50?{confirm_invoice_number:number50}" in ui
    assert "numberReview50?number50:null" in ui and "Confirmer le numéro " in ui

# Lecture en mémoire de l'archive Python selon tools/beta34/build_release.py.
cookie = struct.Struct("!8sIIII64s")
entry = struct.Struct("!iIIIBc")
cp = e.rindex(b"MEI\x0c\x0b\x0a\x0b\x0e")
_, size, offset, length, version, _ = cookie.unpack_from(e, cp)
assert version == 312
start = cp + cookie.size - size
pos = start + offset
while pos < start + offset + length:
    row, at, packed, raw, compressed, kind = entry.unpack_from(e, pos)
    if kind == b"z":
        blob = e[start + at : start + at + packed]
        pyz = zlib.decompress(blob) if compressed else blob
    pos += row
table = dict(marshal.loads(pyz[struct.unpack_from("!i", pyz, 8)[0] :]))


def load(module):
    _, begin, length = table[module]
    return marshal.loads(zlib.decompress(pyz[begin : begin + length]))


def recurse(code):
    yield code
    for value in code.co_consts:
        if isinstance(value, types.CodeType):
            yield from recurse(value)
        elif isinstance(value, bytes) and value[:1] in (b"c", b"\xe3") and len(value) > 500:
            try:
                nested = marshal.loads(value)
            except (ValueError, TypeError, EOFError):
                continue
            if isinstance(nested, types.CodeType):
                yield from recurse(nested)


def bind(module, name, globals_, **cells):
    code = next(
        c
        for c in recurse(load(module))
        if c.co_name == name
        and set(c.co_freevars) == set(cells)
        and (module != "document_checks" or name != "review" or "invoice2data" in c.co_consts)
    )
    return types.FunctionType(
        code, globals_, closure=tuple(types.CellType(cells[k]) for k in code.co_freevars) or None
    )


def embedded_function(source, name, namespace):
    # Écarter le démarrage FastAPI, les décorateurs et l’injection de session.
    node = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == name)
    node.decorator_list = []
    node.args.defaults = []
    for arg in node.args.args:
        arg.annotation = None
    exec(compile(ast.Module(body=[node], type_ignores=[]), "app.api.documents", "exec"), namespace)
    return namespace[name]


def reader():
    constants = [
        x
        for f in recurse(load("document_checks"))
        if f.co_name == "<module>"
        for x in f.co_consts
        if isinstance(x, str)
    ]
    g = dict(re=re, json=json, unicodedata=unicodedata)
    g["TITLES"] = {
        "order_confirmation": next(x for x in constants if "auftragsbestatigung" in x),
        "purchase_order": next(x for x in constants if "ordine di acquisto" in x),
    }
    g["OTHER"] = next(x for x in constants if x.startswith("facture|invoice|rechnung|fattura|avoir"))
    parser = {}
    exec(next(x for x in constants if "def _apply_grouping" in x), parser)
    g["_i2d_parse"] = parser["parse"]
    for name in ("norm", "title", "separate_slip", "valid_reference50", "invoice_header"):
        g[name] = bind("document_checks", name, g)
    return g


def run(initial_number, expected_message, extra=""):
    ref = "AB-2026-147"
    raw = "Facture N° AB-2026-147\nDate de facture : 15.12.2026\nTotal TTC CHF 100.00" + extra
    g = reader()
    h = NS(FieldConfidence=lambda score, method, detail: NS(score=score, method=method, detail=detail))

    def base(*args):
        return NS(
            invoice_number=initial_number,
            confidence={"archive": NS(detail='{"document_type":"invoice"}')},
        )

    classify = bind("document_checks", "classify", g, base=base, h=h)
    result = classify(None, raw, {})
    doc = NS(
        id=1,
        invoice_number=result.invoice_number,
        status="TO_VALIDATE",
        proposed_filename="f.pdf",
        proposed_path="Factures/Test/2026",
        year=2026,
        creditor_id=2,
        legal_entity_id=3,
        stored_at=None,
        received_at="2026-12-16",
        extracted_text=raw,
        confidence={k: vars(v) for k, v in result.confidence.items()},
    )
    session = NS(get=lambda model, i: doc if i == 1 else NS(name="Demo"), commit=lambda: None)
    payload = NS(
        model_fields_set={"invoice_number"},
        invoice_number=ref,
        creditor_id=None,
        legal_entity_id=None,
        year=None,
        invoice_date=None,
        amount=None,
        currency=None,
        proposed_path=None,
    )
    events = []
    d = NS(
        log_event=lambda *args, **kwargs: events.append(kwargs),
        HTTPException=ValueError,
        _generated_filename=lambda *args: "f.pdf",
        _CORRECTABLE={"TO_VALIDATE"},
        Document=object,
    )
    archive = NS(
        info=lambda d: json.loads(d.confidence["archive"]["detail"]),
        key=lambda a: a,
        catalogue=lambda: {"company": "Demo"},
        category=lambda kind: "Factures",
        resolve=lambda *a, **kw: {"supplier": "Demo", "category": "Factures", "path": "Factures/Test"},
        validate_route=lambda p: True,
        year_of_registration=lambda received: 2026,
    )
    d._archive = archive
    env = dict(
        vars(d),
        DocumentStatus=NS(ERROR="ERROR"),
        log_event=lambda *a, **kw: None,
        Creditor=object,
        LegalEntity=object,
        _archive_json=json,
        _archive=archive,
    )
    source = next(
        v
        for f in recurse(load("app.api.documents"))
        for v in f.co_consts
        if isinstance(v, str) and "reject unrecognised destinations" in v
    )
    refresh = embedded_function(source, "_refresh_proposal", env)
    env["_refresh_proposal"] = bind(
        "docpilot_auto_engine",
        "refresh",
        g,
        archive=archive,
        invoice_route=lambda *a: "Factures/Test/2026",
        old_refresh=refresh,
    )
    nm = "docpilot_naming40"
    ext = lambda *a: ".pdf"
    kind = lambda item: archive.info(item)["document_type"]
    legacy = lambda item: False
    gn = dict(g, _target=contextvars.ContextVar("ext"))
    gn["normalized"] = bind(nm, "normalized", gn)
    gn["checks"] = NS(title=g["title"], separate_slip=g["separate_slip"], LABELS={})
    for label in ("_PRICE", "_INVOICE", "_DUE", "_ISSUED"):
        gn[label] = re.compile(r"(?!)")
    gn["record_invoice_confirmation50"] = bind(nm, "record_invoice_confirmation50", gn)
    standard = bind(nm, "review", gn)
    prior = next(
        f
        for f in recurse(load("document_checks"))
        if f.co_name == "review" and "order_match" in f.co_consts
    )
    previous = types.FunctionType(prior, gn, closure=(types.CellType(standard),))
    gn["review"] = bind("document_checks", "review", g, old_review=previous)
    env["_before_type40"] = bind(nm, "before_type", gn, d=d, extension=ext, kind_for=kind, legacy=legacy)
    env["_restore_choice40"] = bind(nm, "restore_choice", gn, extension=ext)
    issue = bind(nm, "issue", gn, d=d, kind_for=kind, legacy=legacy)
    env["_to_out"] = bind(
        nm,
        "to_out",
        gn,
        d=d,
        issue=issue,
        legacy=legacy,
        original_out=lambda session, item: NS(confidence=dict(item.confidence)),
    )
    guard = bind(
        nm, "guard", gn, d=d, extension=ext, issue=issue, kind_for=kind, HTTPException=ValueError
    )
    update_type = embedded_function(source, "update_archive_type", env)
    original = bind("app.api.documents", "update_document", env)
    correct = bind(nm, "update", gn, d=d, extension=ext, legacy=legacy, original_update=original)

    request = NS(client=NS(host="testclient"), headers={})
    update_type(1, request, {"document_type": "invoice"}, session)
    response = correct(1, payload, session)
    assert doc.invoice_number == ref
    assert "naming_type" not in doc.confidence
    message = response.confidence.get("naming_review", {}).get("detail", "")
    assert message == expected_message == issue(session, doc), (message, expected_message)
    if not message:
        assert "invoice2data_confirmation" not in doc.confidence
        print("Matching invoice header - no prompt")
        return

    def rejected(action, status=422):
        try:
            action()
        except ValueError as exc:
            assert exc.args[0] == status
        else:
            raise AssertionError("Expected refusal")

    # Ordinary corrections and type confirmation must not dismiss a number alert.
    rejected(lambda: guard(session, doc, doc.proposed_path))
    update_type(1, request, {"document_type": "invoice", "confirm_type": True}, session)
    assert issue(session, doc) == message
    doc.confidence.pop("naming_type")
    payload.confirm_invoice_number = "MISMATCH"
    rejected(lambda: correct(1, payload, session))
    payload.invoice_number = payload.confirm_invoice_number = "  "
    rejected(lambda: correct(1, payload, session))
    payload.invoice_number = payload.confirm_invoice_number = ref
    payload.model_fields_set.clear()
    rejected(lambda: correct(1, payload, session))
    payload.model_fields_set.add("invoice_number")
    assert issue(session, doc) == message

    # The explicit action is bound to the saved value, independent of type approval.
    original_mark = dict(doc.confidence["invoice2data"])
    doc.confidence["archive_duplicate"] = {"detail": "unchanged"}
    response = correct(1, payload, session)
    assert response.confidence.get("naming_review") is None
    assert "naming_type" not in doc.confidence
    assert doc.confidence["invoice2data"] == original_mark
    assert doc.confidence["archive_duplicate"] == {"detail": "unchanged"}
    assert events[-1]["detail"]["source"] == "manual_invoice_number"
    assert doc.confidence["invoice2data_confirmation"]["detail"] == ref
    doc.confidence = json.loads(json.dumps(doc.confidence))
    payload.confirm_invoice_number = None
    correct(1, payload, session)
    assert not issue(session, doc)
    doc.confidence["order_match"] = {"method": "possible_order_duplicate", "detail": "other check"}
    assert issue(session, doc) == "other check"
    rejected(lambda: guard(session, doc, doc.proposed_path))
    del doc.confidence["order_match"]
    assert not issue(session, doc)
    payload.invoice_number = "AB-2026-148"
    correct(1, payload, session)
    assert "invoice2data_confirmation" not in doc.confidence
    assert issue(session, doc) == message
    payload.invoice_number = ref
    correct(1, payload, session)
    assert issue(session, doc) == message
    print(
        "Explicit review, persistence, independent guards and invalidation OK",
        initial_number,
        bool(extra),
    )


assert any("confirm_invoice_number" in code.co_consts for code in recurse(load("app.schemas")))
run(None, "Numéro proposé, à vérifier.")
run("AB-2026-174", "Numéros de facture divergents, vérification requise.")
run("AB-2026-147", "")
run("AB-2026-147", "", "\nFacture N° ab-2026-147")
run(
    "AB-2026-147",
    "Plusieurs numéros de facture imprimés. Vérifiez que le PDF contient une seule facture.",
    "\nFacture N° AB-2026-148",
)
