# Review of a financial field is independent of a document-type correction.
# Loaded last, after the company, duplicate, folder and naming adapters.
def install_manual(app):
    from collections import OrderedDict
    from decimal import Decimal
    from secrets import token_hex, compare_digest
    from threading import RLock
    from time import monotonic
    from fastapi import HTTPException
    from sqlalchemy import select
    from app.api import documents as d
    from app.pipeline.decide import heuristics as h
    from docpilot_inline_filing import local
    import docpilot_auto_engine as auto
    import docpilot_naming40 as naming
    import docpilot_archive as ar

    previous_review, previous_guard = naming.review, d._naming_guard
    previous_out, previous_issue = d._to_out, d._naming_issue
    previous_classify = h.classify
    records, mutex = OrderedDict(), RLock()
    stale = "La facture a changé ou la vérification a expiré. Actualisez la fiche."

    def snapshot(doc):
        return (doc.id, doc.sha256, doc.status, doc.updated_at, doc.legal_entity_id,
                doc.creditor_id, doc.invoice_number, doc.invoice_date, doc.amount_minor,
                doc.currency, doc.year, doc.proposed_path, doc.proposed_filename,
                hash(doc.extracted_text or ""), hash(json.dumps(doc.confidence, sort_keys=True, default=str)))

    def lookup(doc):
        with mutex:
            entry = records.get(doc.id)
            if entry and monotonic() < entry['expires'] and entry['snapshot'] == snapshot(doc):
                return entry
            return {}

    def remember(doc, checked, field=None):
        entry = dict(snapshot=snapshot(doc), checked=frozenset(checked), field=field,
                     ticket=token_hex(24) if field else '', expires=monotonic()+900)
        with mutex:
            records[doc.id] = entry
            records.move_to_end(doc.id)
            if len(records) > 256:
                records.popitem(last=False)
        return entry

    def companies(session):
        return session.scalars(select(d.Creditor.name).where(d.Creditor.active.is_(True))).all()

    def entity(session, model, key):
        return session.get(model, key) if key else None

    def amount_label(value, currency):
        if value is None:
            return 'montant manquant'
        value = format(Decimal(value)/100, ',.2f').replace(',', '’')
        return (value + ' ' + (currency or '')).strip()

    def suggestion(doc, method):
        text = doc.extracted_text or ''
        if method == 'verify_invoice_number':
            ref = invoice_header(text)
            if ref and str(doc.invoice_number or '').casefold() != ref.casefold():
                return ref
        if method in ('verify_currency', 'verify_amount'):
            due = printed_due(text)
            if due and method == 'verify_currency' and due[1] and due[1] != doc.currency:
                return due[1]
            if due and method == 'verify_amount' and due[0] != doc.amount_minor and due[0] > 0:
                return format(Decimal(due[0])/100, '.2f')

    @wraps(previous_classify)
    def classify(session, text, layout=None):
        r = previous_classify(session, text, layout)
        conf = r.confidence
        if not text or not conf.get("archive"):
            return r
        info = json.loads(conf["archive"].detail)
        if info.get("document_type") != "invoice" or info.get("document_subtype"):
            return r
        fields = (layout or {}).get("chatgpt_fields") or {}
        if (fields.get("invoice_count") not in (None, 1) or title(text) or separate_slip(text)
                or read_roles(text, companies(session)) or any(getattr(v, "method", "") in
                ("document_ambiguous", "separate_qr", "document_conflict") for v in conf.values())):
            return r
        issuers, buyers = _lx_parties(text)
        if len(issuers) == 1 and not r.legal_entity_id and not issuers & buyers:
            party = explicit_supplier(text, session.scalars(select(d.LegalEntity).where(d.LegalEntity.active.is_(True))))
            if party and not issuers.intersection(map(_lx_party_key, companies(session))) and (
                    not fields.get("supplier") or _lx_party_key(fields["supplier"]) in issuers):
                r.legal_entity_id, r.legal_entity_name = party.id, None
                conf["legal_entity"] = h.FieldConfidence(.85, "explicit_issuer", "Émetteur indiqué sur la facture.")
        return r

    d.classify = h.classify = classify

    def risks(session, doc):
        text, data = doc.extracted_text or "", doc.confidence or {}
        info = ar.info(doc)
        kind = info.get('document_type') or 'invoice'
        if ar.category(kind) != 'Factures':
            return {}
        labels = companies(session)
        roles = read_roles(text, labels)
        issuers, buyers = _lx_parties(text)
        if roles or (len(issuers) == 1 and issuers.intersection(map(_lx_party_key, labels)) and not issuers & buyers):
            return {'outgoing_invoice': 'Facture émise par votre société. Classement en achats bloqué.'}
        if kind != 'invoice' or info.get('document_subtype'):
            return {}
        flags = {}
        seller = entity(session, d.LegalEntity, doc.legal_entity_id)
        buyer = entity(session, d.Creditor, doc.creditor_id)
        if (len(issuers) > 1 or issuers & buyers or
            (seller and (_lx_party_key(seller.name) in buyers or
                         (issuers and _lx_party_key(seller.name) not in issuers)))):
            flags['verify_supplier'] = 'Vérifiez le nom de l’émetteur sur la facture.'
        if buyer and buyers and _lx_party_key(buyer.name) not in buyers:
            flags['verify_recipient'] = 'Vérifiez à quelle société cette facture est adressée.'
        for key, field, message in (
            ('legal_entity', 'verify_supplier', 'Vérifiez le nom du fournisseur.'),
            ('creditor', 'verify_recipient', 'Vérifiez la société destinataire.'),
            ('invoice_number', 'verify_invoice_number', 'Vérifiez le numéro de facture.'),
            ('amount', 'verify_amount', 'Vérifiez le montant à payer.'),
            ('currency', 'verify_currency', 'Vérifiez la devise de la facture.')):
            mark = (data.get(key) or {}).get('method')
            if mark in ('document_conflict', 'document_ambiguous', 'footer_domain',
                        'printed_due', 'supplier_country', 'country_uncertain', 'explicit_issuer'):
                flags.setdefault(field, message)
        if (data.get('currency') or {}).get('method') == 'supplier_country' and not (printed_due(text) or (0,None))[1]:
            flags['verify_currency'] = 'La devise a été déduite du pays du fournisseur. Vérifiez-la sur la facture.'
        mark = data.get('roles_guard') or {}
        if mark.get('method') == 'document_conflict':
            detail = norm(mark.get('detail') or '')
            if 'fournisseur' in detail or 'vente' in detail:
                flags.setdefault('verify_supplier', 'Vérifiez le nom du fournisseur.')
            if 'montant' in detail or 'totaux' in detail or 'solde' in detail:
                flags.setdefault('verify_amount', 'Vérifiez le solde à payer sur la facture.')
            if not flags:
                flags['verify_supplier'] = mark.get('detail') or 'Vérifiez le fournisseur.'
        refs = _lx_references(text)
        ref = invoice_header(text)
        same = ref and str(doc.invoice_number or '').strip().casefold() == ref.casefold()
        old_conflict = (data.get('invoice2data') or {}).get('method') in ('document_conflict', 'document_ambiguous')
        if (len(refs) > 1 or (ref and not same) or (old_conflict and not (same and product_mismatch(text))) or
                (data.get('invoice_number') or {}).get('method') == 'invoice2data'):
            flags['verify_invoice_number'] = 'Vérifiez le numéro indiqué sur la facture.'
            if len(refs) > 1:
                flags['verify_invoice_number'] = ('Deux numéros apparaissent, ' + refs[0] + ' et ' + refs[1] +
                    '. Si ce sont deux factures, importez-les séparément.')
            elif ref and not same:
                flags['verify_invoice_number'] = 'Le titre indique le n° ' + ref + '. Comparez-le au numéro proposé.'
        due = printed_due(text)
        if due is False:
            flags['verify_amount'] = 'Les totaux diffèrent. Vérifiez le montant et la devise du solde.'
        elif due:
            if doc.amount_minor != due[0]:
                flags['verify_amount'] = ('La facture indique ' + amount_label(*due)
                    + (', la fiche indique ' + amount_label(doc.amount_minor, doc.currency)
                       if doc.amount_minor is not None else '') + '. Vérifiez le solde à payer.')
            if due[1] and due[1] != doc.currency:
                flags['verify_currency'] = 'Le solde est indiqué en ' + due[1] + '. Vérifiez la devise choisie.'
        return flags

    class View:
        def __init__(self, doc):
            self._doc = doc
            self.confidence = {k:v for k,v in (doc.confidence or {}).items()
                               if k not in ('roles_guard','invoice2data')}
        def __getattr__(self, name):
            return getattr(self._doc, name)

    def review(doc, kind):
        # Remove only legacy checks replaced by equivalent field checks.
        # Preserve type, QR, order duplicate and manual filename rules.
        if (kind == 'invoice' and ((doc.confidence or {}).get('naming_type') or {}).get('method')
                == 'confirmation_as_invoice'):
            return 'Le titre indique une confirmation de commande. Vérifiez si elle doit servir de facture.'
        if kind != 'invoice' or lookup(doc).get('checked'):
            return previous_review(View(doc), kind)
        return previous_review(doc, kind)
    naming.review = review

    def pending(session, doc):
        flags = risks(session, doc)
        done = lookup(doc).get('checked', ())
        return next(((k,v) for k,v in flags.items() if k not in done), (None,None))

    def issue(session, doc):
        return pending(session, doc)[1] or previous_issue(session, doc)
    d._naming_issue = issue

    def guard(session, doc, path):
        reason = pending(session, doc)[1]
        if reason:
            raise HTTPException(422, reason)
        previous_guard(session, doc, path)
        kind = ar.info(doc).get('document_type') or 'invoice'
        if ar.category(kind) == 'Factures':
            if not doc.currency or doc.amount_minor is None or not doc.invoice_date:
                raise HTTPException(422, 'Complétez la date, le montant et la devise.')
            problem = auto.filing_route_issue(session, doc, path, allow_new=True)
            if problem:
                raise HTTPException(422, problem)
            duplicate = auto.semantic_duplicate(session, doc)
            if duplicate:
                raise HTTPException(409, duplicate)
    d._naming_guard = guard

    @wraps(previous_out)
    def out(session, doc):
        result = previous_out(session, doc)
        if doc.status not in d._CORRECTABLE or doc.stored_at:
            return result
        method, msg = pending(session, doc)
        if not method:
            return result
        extra = dict(naming_review=dict(method=method, detail=msg, score=0.))
        if method.startswith('verify_'):
            entry = lookup(doc)
            if entry.get('field') != method:
                entry = remember(doc, entry.get('checked', ()), method)
            extra['manual_review'] = dict(method='field_check', detail=entry['ticket'], score=0.)
            value = suggestion(doc, method)
            if value:
                extra['review_suggestion'] = dict(method=method, detail=value, score=0.)
        result.confidence = dict(result.confidence or {}, **extra)
        return result
    d._to_out = out

    def normalize_amount(payload):
        # No float or implicit truncation of fractional cents.
        if payload.amount is None:
            return
        raw = str(payload.amount).strip().replace("’","'").replace('\u202f',' ').replace('\xa0',' ')
        if not re.fullmatch(r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:[' ][0-9]{3})+)(?:[.,][0-9]{1,2})?", raw):
            raise HTTPException(422, "Indiquez le montant avec au maximum deux décimales.")
        value = Decimal(raw.replace("'", "").replace(' ', '').replace(',', '.'))
        if abs(value) >= 10**15:
            raise HTTPException(422, "Vérifiez le montant indiqué.")
        payload.amount = format(value, '.2f')

    def wrap_update(fn):
        @wraps(fn)
        def update(*args, review_request, **kwargs):
            local(review_request)
            session, doc_id, payload = kwargs['session'], kwargs['doc_id'], kwargs['payload']
            normalize_amount(payload)
            ticket = review_request.headers.get("x-docpilot-review")
            with auto.AUTO_FILING_LOCK:
                doc = session.get(d.Document, doc_id)
                if not doc:
                    return fn(*args, **kwargs)
                entry = lookup(doc)
                check = entry.get('field')
                if ticket is not None and (not check or not re.fullmatch('[0-9a-f]{48}', ticket)
                        or not compare_digest(ticket, entry['ticket']) or pending(session, doc)[0] != check):
                    raise HTTPException(409, stale)
                result = fn(*args, **kwargs)
                if doc.status not in d._CORRECTABLE or doc.stored_at:
                    return result
                if ticket is None:
                    if entry.get('checked') and entry['snapshot'][4:] == snapshot(doc)[4:] and not lookup(doc):
                        remember(doc, entry['checked'])
                        with d._company_context(session, doc):
                            return out(session, doc)
                    return result
                # Only carry earlier checks forward if the reviewed values did not change.
                before, after = entry['snapshot'], snapshot(doc)
                done = set(entry['checked']) if before[4:13] == after[4:13] else set()
                values = {'verify_invoice_number': doc.invoice_number, 'verify_amount': doc.amount_minor,
                          'verify_currency': doc.currency, 'verify_supplier': doc.legal_entity_id,
                          'verify_recipient': doc.creditor_id}
                if values[check] not in (None, ''):
                    done.add(check)
                remember(doc, done)
                with d._company_context(session, doc):
                    return out(session, doc)
        return update

    def locked(fn, invalidate):
        @wraps(fn)
        def run(*args, **kwargs):
            with auto.AUTO_FILING_LOCK:
                if invalidate:
                    with mutex:
                        records.pop(kwargs.get('doc_id'), None)
                return fn(*args, **kwargs)
        return run

    # The installed FastAPI app has separate quick and classic validation
    # routes. Wrap both after their company and diagnostics decorators.
    base = '/api/v1/documents/{doc_id}'
    patched = 0
    for route in app.routes:
        endpoint = getattr(route, 'path', '')
        methods = getattr(route, 'methods', ())
        if endpoint == base and 'PUT' in methods:
            assert route.dependant.request_param_name is None
            route.dependant.request_param_name = 'review_request'
            route.dependant.call = wrap_update(route.dependant.call)
            patched += 1
        elif endpoint in (base+'/validate', base+'/quick-filing', base+'/relocation',
                          base+'/archive', base+'/reanalyze', base+'/reject') and (
                              'POST' in methods or 'PATCH' in methods):
            route.dependant.call = locked(route.dependant.call, endpoint.endswith(('/reanalyze','/archive','/reject')))
    if patched != 1:
        raise RuntimeError("Unexpected document correction routes")
