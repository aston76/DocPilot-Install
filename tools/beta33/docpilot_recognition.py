"""Corroborated native PDF payment fields; no filing or document mutations."""
import json
import re
import unicodedata
from datetime import date
from decimal import Decimal
from functools import wraps


def key(value):
    return re.sub(r'[^a-z0-9]', '', ''.join(c for c in unicodedata.normalize('NFKD', value.lower()) if not unicodedata.combining(c)))


def payment_fields(pages):
    """Require one invoice, a repeated payment amount and a matching /S1 reference."""
    text='\n'.join(pages)
    if re.search(r'^\s*(?:avoir|note\s+de\s+cr[ée]dit|pro\s*forma|rappel|devis|credit\s+note)\b',text,re.I|re.M):return None
    numbers=set(re.findall(r'Facture\s+N[°ºo.]?\s*[:#]?\s*([A-Za-z0-9-]+)',text,re.I))
    if len(numbers)!=1:return None
    number=next(iter(numbers))
    dates=set()
    for day,month,year in re.findall(r'^[^\n\d]{1,60},\s*le\s+(\d{1,2})[ ./-]+(\d{1,2})[ ./-]+(\d{4})\s*$',text,re.M|re.I):
        try:dates.add(date(int(year),int(month),int(day)))
        except ValueError:return None
    if len(dates)!=1:return None
    issued=next(iter(dates))
    references=set(re.findall(r'//S1/10/([^/\s]+)/11/(\d{6})(?:/|\s)',text))
    if references!={(number,issued.strftime('%y%m%d'))}:return None
    # Only printed Swiss payment sections, never the item table or a filename.
    blocks=re.findall(r'Compte\s*/\s*Payable\s+[àa]\s*\n([^\n]+)\n([^\n]+).*?Payable\s+par\s*\n([^\n]+)',text,re.I|re.S)
    parties={(key(supplier),key(recipient)) for iban,supplier,recipient in blocks if re.fullmatch(r'CH[0-9A-Z ]{15,32}',iban.strip())}
    if len(parties)!=1:return None
    valid=[(supplier.strip(),recipient.strip()) for iban,supplier,recipient in blocks if re.fullmatch(r'CH[0-9A-Z ]{15,32}',iban.strip())]
    if not valid:return None
    amounts=re.findall(r'Montant\s*\n([0-9][0-9 \u00a0\u202f\x27’.,]*)\s*\nMonnaie\s*\n(CHF|EUR)\b',text,re.I)
    values=[]
    for amount,currency in amounts:
        cleaned=re.sub(r'[ \u00a0\u202f\x27’]','',amount).replace(',','.')
        if not re.fullmatch(r'\d{1,12}\.\d{2}',cleaned):return None
        values.append((str(Decimal(cleaned)),currency.upper()))
    if len(values)<2 or len(set(values))!=1:return None
    total,currency=values[0]
    # Independently corroborate payment amount on the invoice body, before its QR slip.
    body=pages[0].split('Compte / Payable')[0]
    amount_pattern=r'([0-9][0-9 \u00a0\u202f\x27’]*[.,][0-9]{2})'
    label=r'Montant[ \t]+[àa][ \t]+payer'
    adjacent=re.findall(r'^[ \t]*'+amount_pattern+r'[ \t]*\n[ \t]*'+label+r'[ \t]*$',body,re.M|re.I)
    adjacent+=re.findall(r'^[ \t]*'+label+r'[ \t]*\n[ \t]*'+amount_pattern+r'[ \t]*$',body,re.M|re.I)
    body_totals={re.sub(r'[ \u00a0\u202f\x27’]','',m).replace(',','.') for m in adjacent}
    if body_totals!={total}:return None
    return dict(supplier=valid[0][0],creditor=valid[0][1],invoice_number=number,
                invoice_date=issued.isoformat(),total_due=total,currency=currency,
                invoice_count=1,document_type='invoice',uncertain_fields=[])


def patch_auth(namespace):
    import urllib.request,urllib.parse,urllib.error
    namespace['_reauth_required']=False
    def http(url,payload=None,form=False,token=None,timeout=30):
        headers={'Accept':'application/json','User-Agent':'DocPilot/ChatGPT'}
        if token:headers['Authorization']='Bearer '+token
        body=None
        if payload is not None:
            headers['Content-Type']='application/x-www-form-urlencoded' if form else 'application/json'
            body=(urllib.parse.urlencode(payload) if form else json.dumps(payload)).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(url,data=body,headers=headers),timeout=timeout) as response:
                raw=response.read();value=json.loads(raw) if raw else {}
                if url==namespace['AUTH']+'/oauth/token' and value.get('access_token'):
                    namespace['_reauth_required']=False;namespace['_last_error']=None
                return value
        except urllib.error.HTTPError as error:
            code=None
            if url==namespace['AUTH']+'/oauth/token':
                try:
                    detail=json.loads(error.read(16384)).get('error')
                    code=detail.get('code') if isinstance(detail,dict) else detail
                except (ValueError,OSError):pass
            if code=='invalid_grant':
                namespace['_reauth_required']=True
                message='La connexion ChatGPT a expiré ou a été révoquée. Reconnectez le compte dans Intelligence artificielle ; les documents sont conservés.'
                namespace['_last_error']=message
            elif error.code in (401,403):message='Connexion ou autorisation refusée. Reconnectez le compte ChatGPT.'
            elif error.code==429:message='Limite ChatGPT atteinte. Réessayez plus tard.'
            else:message='Le service ChatGPT a refusé la demande (HTTP %s).'%error.code
            raise namespace['ConnectionError'](message) from None
        except (urllib.error.URLError,TimeoutError,OSError):
            raise namespace['ConnectionError']('Le service ChatGPT est injoignable. Vérifiez la connexion internet.') from None
    old_status=namespace['status']
    @wraps(old_status)
    def status():
        value=old_status();value['requires_reconnect']=namespace['_reauth_required']
        if value['requires_reconnect']:value['connected']=False
        return value
    namespace['_http']=http;namespace['status']=status
    old_access=namespace['access_token']
    @wraps(old_access)
    def access():
        if namespace['_reauth_required']:raise namespace['ConnectionError'](namespace['_last_error'])
        return old_access()
    namespace['access_token']=access


def install(app):
    from app.api import documents as d
    from app.pipeline.decide import heuristics as h
    original_extract=d.extract_pdf
    @wraps(original_extract)
    def extract(path):
        result=original_extract(path)
        try:
            import fitz
            with fitz.open(path) as pdf:
                if len(pdf)<=50:fields=payment_fields([p.get_text() for p in pdf])
                else:fields=None
            if fields:result.metadata['verified_payment_fields']=fields
        except (ValueError,RuntimeError,OSError):pass
        return result
    d.extract_pdf=extract
    original_classify=h.classify
    @wraps(original_classify)
    def classify(session,text,layout=None):
        result=original_classify(session,text,layout)
        fields=(layout or {}).get('verified_payment_fields')
        if not fields or getattr(result.confidence.get('ai'),'method','')=='document_ambiguous':return result
        ai=(layout or {}).get('chatgpt_fields') or {}
        for field in ('supplier','creditor','invoice_number','invoice_date','total_due','currency'):
            if ai.get(field) is not None and key(str(ai[field]))!=key(str(fields[field])):
                return result
        h._apply_chatgpt_fields(result,session,fields)
        for field in ('legal_entity','creditor','invoice_number','invoice_date','amount','currency'):
            result.confidence[field]=h.FieldConfidence(.98,'verified_payment_document','Texte natif : facture, date /S1 et section de paiement recoupés ; aucune déduction depuis le nom du fichier.')
        return result
    h.classify=d.classify=classify
    old_duplicate=d._duplicate_document
    @wraps(old_duplicate)
    def duplicate(session,existing,filename,source_sha=None):
        confidence=existing.confidence or {}
        stale=(getattr(existing.status,'value',existing.status) in ('TO_VALIDATE','ERROR')
               and not existing.stored_at and not existing.final_path
               and confidence.get('ai',{}).get('method')=='chatgpt_error'
               and not any(str(v.get('method','')).startswith(('manual','user')) for v in confidence.values() if isinstance(v,dict))
               and any(getattr(existing,field,None) is None for field in ('invoice_date','amount_minor','currency')))
        if stale:
            # User explicitly resubmitted this identical source. Refresh its failed
            # pending reading; normal reanalysis still verifies archive duplicates.
            return d.reanalyze_document(doc_id=existing.id,session=session)
        return old_duplicate(session,existing,filename,source_sha)
    d._duplicate_document=duplicate
