"""Independent OCR check of the two stacked amount lines in a Muller scan."""
from decimal import Decimal, InvalidOperation
import json
import re


def identify(text):
    compact = " ".join(text.lower().split())
    ref = re.search(r"\bfacture\s+([0-9]{6,9})\b",compact[:480])
    if not ref or "transport-muller.com" not in compact or "j. muller" not in compact:
        return None
    if re.search(r"\b(?:avoir|annulée|acompte|pro.forma)\b",compact):
        return None
    found = re.findall(r"total\s+t\.?\s*t\.?\s*c\.?\s*[*x]*\s*(\d{1,6}[,.]\d{2})\s+(EUR|CHF)\s+net\s+[àa]\s+payer\b",compact,re.I)
    if len(found)!=1:
        return None
    amount,cur=found[0]
    return ref[1],amount.replace(",","."),cur.upper()


def compare(header, panel):
    if not header:
        return None
    ref,amount,currency=header
    pattern=r"[* ]*(\d{1,6}[.,]\d{2})"
    m=re.fullmatch(pattern+r"\s+(EUR|CHF)\s+"+pattern,panel.strip())
    if not m or m[2]!=currency or Decimal(amount)<=0:
        return None
    if any(value.replace(",",".")!=amount for value in (m[1],m[3])):
        return None
    return dict(ref=ref,amount=amount,currency=currency)


def read(page,text):
    header=identify(text)
    if not header:
        return None
    import pymupdf as fitz
    w,h=page.rect.width,page.rect.height
    if not .69 < w/h < .73:
        return None
    try:
        box=fitz.Rect(.86*w,.863*h,.965*w,.897*h)
        pix=page.get_pixmap(matrix=fitz.Matrix(4,4),clip=box,alpha=False)
        pix.set_dpi(300,300)
        with fitz.open("pdf",pix.pdfocr_tobytes(language="eng")) as cropped:
            return compare(header,cropped[0].get_text())
    except (RuntimeError, ValueError, OSError):
        return None


def apply(result, evidence, fields, confidence):
    if not evidence or fields.get("invoice_count") not in (None,1):
        return
    data=result.confidence
    method=getattr(data.get("amount"),"method","")
    # The consistency pass also labels two identical local guesses text_and_ai
    # when no model response was supplied. A bare VAT rate is not a payable total.
    weak = method=="heuristic" or (method=="text_and_ai" and not fields)
    if result.amount_minor is not None and (not weak or result.currency):
        return
    if not data.get("archive") or getattr(data.get("ai"),"method","")=="document_ambiguous":
        return
    info=json.loads(data["archive"].detail)
    if info.get("document_type")!="invoice" or info.get("document_subtype"):
        return
    if result.invoice_number and str(result.invoice_number)!=evidence["ref"]:
        return
    if result.currency not in (None,evidence["currency"]) or fields.get("currency") not in (None,evidence["currency"]):
        return
    if fields.get("document_type") not in (None,"invoice") or fields.get("invoice_number") not in (None,evidence["ref"]):
        return
    if fields.get("total_due") is not None:
        try:
            if Decimal(str(fields["total_due"]).replace(",","."))!=Decimal(evidence["amount"]):
                return
        except InvalidOperation:
            return
    if method=="document_conflict" and (fields.get("total_due") is None or
            "bulletin" in data["amount"].detail.lower()):
        return
    if not result.invoice_number:
        result.invoice_number=evidence["ref"]
        data["invoice_number"]=confidence(.8,"panel_review","Numéro imprimé à vérifier sur la première page.")
    result.amount_raw=evidence["amount"]
    result.amount_minor=int(Decimal(result.amount_raw)*100)
    result.currency=evidence["currency"]
    message="À vérifier sur la page 1. Total TTC et net à payer concordants après seconde lecture : "+result.amount_raw+" "+result.currency+"."
    for k in ("amount","currency"):
        data[k]=confidence(.8,"panel_review",message)
