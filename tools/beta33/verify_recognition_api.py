"""Synthetic invoice only, on a disposable Windows CI profile."""
import json,os,urllib.request,urllib.error,uuid,sqlite3
from pathlib import Path
import pymupdf

assert os.environ.get('GITHUB_ACTIONS')=='true'
assert Path(os.environ['LOCALAPPDATA']).resolve().is_relative_to(Path(os.environ['RUNNER_TEMP']).resolve())
base='http://127.0.0.1:8765/api/v1'
def request(path,body=None,method=None):
    data=json.dumps(body).encode() if body is not None else None
    try:
        with urllib.request.urlopen(urllib.request.Request(base+path,data=data,method=method,headers={'Content-Type':'application/json'}),timeout=120) as response:return json.load(response)
    except urllib.error.HTTPError as error:
        print(path,error.code,error.read().decode('utf-8','replace'));raise
request('/settings',{'auto_classify_enabled':False},'PUT')
archive=Path(os.environ['LOCALAPPDATA'])/'ViniWine Sàrl/Fournisseurs-Créanciers'
for name in ('Factures/FOURNISSEUR TEST SA/2026','Contrats'):(archive/name).mkdir(parents=True,exist_ok=True)
request('/workspace/select',{'root':str(archive)})
if not any(x['name']=='FOURNISSEUR TEST SA' for x in request('/legal-entities')):request('/legal-entities',{'name':'FOURNISSEUR TEST SA','identifiers':[]})
companies=request('/creditors')
if not any(x['name']=='ViniWine Sàrl' for x in companies):request('/creditors',{'name':'ViniWine Sàrl','identifiers':[]})
body="Facture N° 123456\nVille, le 07 12 2026\n1'234.50\nMontant à payer\n"
slip="Compte / Payable à\nCH26 3000 5228 5220 5704 W\nFOURNISSEUR TEST SA\nAdresse\nPayable par\nViniWine SARL\nMontant\n1 234.50\nMonnaie\nCHF\n"
with pymupdf.open() as pdf:
    pdf.new_page().insert_text((40,40),body,fontsize=11)
    pdf.new_page().insert_text((40,40),slip+'//S1/10/123456/11/261207/20/test\n'+slip,fontsize=11)
    data=pdf.tobytes()
boundary='DocPilotTest'+uuid.uuid4().hex
multipart=('--'+boundary+'\r\nContent-Disposition: form-data; name="file"; filename="synthetic.pdf"\r\nContent-Type: application/pdf\r\n\r\n').encode()+data+('\r\n--'+boundary+'--\r\n').encode()
with urllib.request.urlopen(urllib.request.Request(base+'/documents/upload',data=multipart,headers={'Content-Type':'multipart/form-data; boundary='+boundary}),timeout=120) as response:result=json.load(response)
assert result['legal_entity_name']=='FOURNISSEUR TEST SA',result
assert result['creditor_name']=='ViniWine Sàrl',result
assert result['invoice_date']=='2026-12-07',result
assert result['amount_minor']==123450 and result['currency']=='CHF',result
assert result['status']=='TO_VALIDATE' and not result['stored_at'],result
assert result['confidence']['legal_entity']['method']=='verified_payment_document',result
database=Path(os.environ['LOCALAPPDATA'])/'DocPilot/docpilot.db'
with sqlite3.connect(database) as connection:
    count=connection.execute('select count(*) from documents').fetchone()[0]
    confidence=dict(result['confidence']);confidence['ai']={'score':0,'method':'chatgpt_error','detail':'Synthetic expired authorization'}
    connection.execute('update documents set invoice_date=NULL, amount_minor=NULL, currency=NULL, confidence=? where id=?',(json.dumps(confidence),result['id']))
with urllib.request.urlopen(urllib.request.Request(base+'/documents/upload',data=multipart,headers={'Content-Type':'multipart/form-data; boundary='+boundary}),timeout=120) as response:retried=json.load(response)
assert retried['id']==result['id'] and retried['amount_minor']==123450 and retried['invoice_date']=='2026-12-07',retried
with sqlite3.connect(database) as connection:assert connection.execute('select count(*) from documents').fetchone()[0]==count
print('PASS: compiled Windows import uses corroborated native PDF fields, without filing')
print('PASS: explicitly reimporting a failed pending invoice refreshes it without another document entry')