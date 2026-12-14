"""Cross-check printed invoice fields without referring to the source filename."""
import re
import json
from datetime import date
from decimal import Decimal
from document_checks import norm, cents, MONEY, french_date

def one(items):
    values=set(items)
    return values.pop() if len(values)==1 else None

def dates(text):
    clean=norm(text)
    pattern=r"\b(?:date de facturation echeance date de livraison(?: source reference)?|belegdatum|date facture)\s*:?\s*(\d{1,2})[./](\d{1,2})[./](\d{4})\b"
    values=[]
    for d,m,y in re.findall(pattern,clean):
        if 1900<=int(y)<=date.today().year+1:
            try:
                values.append(date(int(y),int(m),int(d)).isoformat())
            except ValueError:
                continue
    if "duedate" in clean and re.search(r"\bfacture nr\.",clean):
        for d,m,y in re.findall(r"\bdate (\d\d)\.(\d\d)\.(\d\d)\b",clean):
            try:
                val=date(2000+int(y),int(m),int(d))
                if val.year<=date.today().year+1:
                    values.append(val.isoformat())
            except ValueError:
                continue
    for when in re.findall(r"\b(?:date|, le) (\d\d? [a-z]+\.? \d{4})\b",clean):
        parsed=french_date("date de facture : "+when)
        if parsed:values.append(parsed)
    return one(values)

def reference(text):
    lines=[" ".join(l.split()) for l in text.splitlines()]
    ref=[]
    for line in lines:
        for pattern in (r"^Numéro de facture\s*[:.]?\s*(\d{6,24})\b",r"\bn[°ºo]\s*(FACT-\d{4}-\d+)\b",
                        r"\bfacture\s*no\s*:?\s*(\d{4,20})\b",r"^Numéro\s+(\d{4,15})\b",
                        r"^Rechnung\s+(\d{4,20})\b"):
            m=re.search(pattern,line,re.I)
            if m:ref.append(m[1])
    combined=re.findall(r"(?im)^ *NUMERO FACTURE[. :]+(\d{1,4} +\d{4,14})\s*$",text)
    for value in combined:
        if re.search(r"(?im)^ *FACTURE N[°ºo] +"+r" +".join(value.split())+r" +\d{2}/\d{2}/\d{4}",text):
            ref.append(" ".join(value.split()))
    return one(ref)

def printed_balance(text):
    candidates=[]
    clean=norm(text)
    for line in text.splitlines():
        s=" ".join(line.split())
        for pattern in (r"\btotal factur[ée] CHF ("+MONEY+r")$",
                        r"^Total (?:in )?CHF (?:inkl\. MWST )?("+MONEY+r")$",
                        r"^Total ("+MONEY+r") *CHF$",
                        r"^MONTANT DE LA FACTURE[. :]+("+MONEY+r") CHF$",
                        r"^A PAYER AVANT EXPEDITION .*CHF ("+MONEY+r")$"):
            m=re.search(pattern,s,re.I)
            if m:candidates.append((cents(m[1]),"CHF"))
        if 'exonere de tva' in clean:
            m=re.search(r"\bTOTAL FACTURE HT ("+MONEY+r") *€$",s,re.I)
            if m:candidates.append((cents(m[1]),"EUR"))
        m=re.search(r"\bTotal T\.T\.C\. [*% ]*("+MONEY+r") EUR$",s,re.I)
        if m and "net a payer" in norm(text) and text.count(m[1])>=2:
            candidates.append((cents(m[1]),"EUR"))
    if re.search(r"\b(?:acompte|deja paye|solde du|gutschrift|avoir|rabais conditionnel)\b",norm(text)):
        return
    return one(candidates)

def corroborate(r,text,confidence):
    data=r.confidence
    mark=data.get("archive")
    if not mark or getattr(data.get("ai"),"method","")=="document_ambiguous":return
    info=json.loads(mark.detail)
    if info.get("document_type") not in ("invoice","other"):return
    clean=norm(text)
    if re.search(r"\b(?:avoir|note de credit|pro[ -]?forma|devis|gutschrift|rappel de paiement)\b",clean):return
    if not re.search(r"\b(?:facture|factureno|rechnung|fattura|f a c t u r e)\b",clean):return
    def note(field,detail):
        data[field]=confidence(.8,"printed_review",detail+" Vérifier avant classement.")
    day=dates(text)
    if r.invoice_date and not 1900<=int(str(r.invoice_date)[:4])<=date.today().year+1:
        r.invoice_date=None
        note('invoice_date','Année hors plage.')
    if day and not r.invoice_date and getattr(data.get("invoice_date"),"method","")!="document_conflict":
        r.invoice_date=day
        note('invoice_date',"Date d’émission imprimée : "+day+".")
    number=reference(text)
    if number and getattr(data.get("invoice_number"),"method","")!="document_conflict" and (not r.invoice_number or number.startswith(str(r.invoice_number)+" ")):
        r.invoice_number=number
        note('invoice_number',"Numéro imprimé : "+number+".")
    balance=printed_balance(text)
    if balance and getattr(data.get("amount"),"method","")!="document_conflict":
        minor,cur=balance
        tax=re.search(r"(?i)TVA totale\s+("+MONEY+r")",text)
        if ((r.amount_minor in (None,minor) or (tax and r.amount_minor==cents(tax[1])))
            and r.currency in (cur,None) and (r.amount_minor,r.currency)!=balance):
            r.amount_minor,r.currency=balance
            r.amount_raw=str(Decimal(minor).scaleb(-2))
            note("amount","Total imprimé : "+cur+" "+r.amount_raw+".")
            note("currency",cur+".")
    if info.get("document_type")=="other" and r.invoice_number and r.invoice_date and balance and (
            re.search(r"\brechnung \d+",clean) or re.search(r"\bfacture nr\.",clean)
            or "f a c t u r e" in clean and "date facture" in clean):
        info.update(document_type="invoice",category="Factures",route=None,filename_label=None)
        data["archive"]=confidence(.8,"printed_review",json.dumps(info,ensure_ascii=False))
        note("invoice_number","Titre et numéro de facture recoupés.")
    if "facture valant" in clean and "total ht" in clean and "t.v" in clean:
        r.amount_minor=r.amount_raw=None
        r.currency="EUR"
        data["amount"]=confidence(0.,"document_conflict","HT et TTC distincts sur pièce d’exportation. Vérifier le solde réellement dû.")

