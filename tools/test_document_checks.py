import unittest
from types import SimpleNamespace as Obj
from datetime import date
import json
import document_checks as dc
import naming42 as naming40

def fc(score,method,detail):
    return Obj(score=score,method=method,detail=detail)

class Checks(unittest.TestCase):
    def test_vat_heading(self):
        body="Office fédéral OFDF\nN° TVA CHE-999.999.999 TVA\nBord. de redevances\n"
        for title in ("Facture de TVA no 6'000'000'123","FACTURE DE TVA N° 6’000’000’123"):
            with self.subTest(title=title):
                doc=self.run_check(body+title)
                self.assertEqual(json.loads(doc.confidence["archive"].detail)["document_subtype"],"customs_vat")
                self.assertEqual(doc.invoice_number,"6'000'000'123")
        for title in ("Facture no 6'000'000'123","Facture de TVA no 12345\nFacture no 65432"):
            self.assertIsNone(dc.vat_number(body+title))

    def test_issuer_evidence(self):
        entities=[Obj(name="Maison Transport"),Obj(name="Maison Transports SA")]
        header="Maison Transports SA\nservice@maison.example\n"
        self.assertIs(dc.confirmed_issuer(header*2,entities,None),entities[1])
        self.assertIsNone(dc.confirmed_issuer(header,entities,None))
        self.assertIsNone(dc.confirmed_issuer(header.replace("maison.example","autre.ch")*2,entities,None))

    def test_localized_dates(self):
        for label in ("27 nov. 2026","27 novembre 2026","27 NOV 2026"):
            self.assertEqual(dc.french_date("Date de facture : "+label+"\nÉchéance : 31 déc. 2026"),"2026-11-27")
        self.assertIsNone(dc.french_date("Date de facture : 31 févr. 2026"))
        self.assertIsNone(dc.french_date("Date de facture : 28 févr. 2026\nDate de facture : 27 févr. 2026"))

    def test_payment_formats(self):
        for amount in ("1'234.50","1’234.50","1 234,50","1\u202f234.50","1,234.50","1.234,50"):
            with self.subTest(amount=amount):
                self.assertEqual(dc.payment("Montant à payer "+amount+"\nSection de paiement\nCHF "+amount+"  CHF "+amount),(123450,"CHF"))
        self.assertNotEqual(dc.payment("Total 1,00.50\nSection paiement\nCHF 1,00.50 CHF 1,00.50"),(10050,"CHF"))
    def test_promotional_payment_slip(self):
        text=("OFFRE SPÉCIALE DU 05/12/2026\nVins\nNo Client: 111 No Cde: 444 No Facture: 999 Date Facture: 05/12/2026\n"
              "Récépissé Section paiement\nQR-IBAN\nMonnaie Montant Monnaie Montant\nCHF 125.25 CHF 125.25")
        self.assertEqual(dc.separate_slip(text),"999")
        for bad in ("Facture n° 111\n"+text,"F A C T U R E\n"+text,text.replace("125.25","125.26",1),
                    text.replace("QR-IBAN",""),text.replace("No Facture:","Référence:")):
            self.assertIsNone(dc.separate_slip(bad))

    def test_slip(self):
        s="Facture n° 12345 Date : 02.11.2026\nA détacher avant le versement\nRécépissé Section de paiement Compte / Payable à\nPayable par\nMonnaie Montant"
        self.assertEqual(dc.separate_slip(s),"12345")
        self.assertIsNone(dc.separate_slip("Articles\nTotal CHF 90.00\n"+s))
        self.assertEqual(naming40.automatic(Obj(invoice_date=None,extracted_text=s),"supplier_document","Cave",".pdf"),
                         "Cave - Bulletin QR - Facture 12345.pdf")

    def test_repeated_column(self):
        line="No de client   No de facture    Date\n 102030   530010 Ville ,02.12.2026/000"
        self.assertEqual(dc.repeated_number(line+"1\n"+line+"2"),"530010")
        self.assertIsNone(dc.repeated_number(line+"1\n"+line+"1"))
        self.assertIsNone(dc.repeated_number(line+"1\n"+line.replace("530010","530011")+"2"))

    def test_title_column(self):
        words=[(400+x*9,30,0,0,c) for x,c in enumerate("FACTURE")]
        words.extend([(390,65,0,0,"99881"),(435,65,0,0,"10/12/2026")])
        s="Total CHF 104.70\nA PAYER AVANT EXPEDITION CHF 104.70"
        self.assertEqual(dc.column_invoice(words,s),("99881","2026-12-10","CHF",10470))
        self.assertIsNone(dc.column_invoice(words,s.replace("104.70","999.00",1)))
        self.assertIsNone(dc.column_invoice(words[:-1],s))

    def run_check(self, text, kind="invoice", amount=10000, currency="CHF", fields=None):
        doc=Obj(amount_minor=amount, currency=currency, invoice_number=None,
                confidence={"archive":fc(.95,"test",json.dumps({"document_type":kind,"route":"Tarifs"}))})
        dc.apply(doc,text,fields or {},fc)
        return doc

    def test_orders(self):
        for title in ["Confirmation de commande", "Auftragsbestätigung", "Order confirmation","Conferma d'ordine"]:
            text=title+" Nr. 98765"
            doc=self.run_check(text+"\n"+text,"reservation_form")
            self.assertIsNone(doc.amount_minor)
            info=json.loads(doc.confidence["archive"].detail)
            self.assertEqual(info["document_type"],"order_confirmation")
            self.assertIsNone(info["route"])
            doc.extracted_text=text
            doc.invoice_date=date(2026,12,14)
            self.assertEqual(naming40.automatic(doc, info["document_type"],"Exemple SA",".pdf"),
                "Exemple SA - Confirmation de commande 98765 - 14.12.2026.pdf")
        self.assertEqual(dc.title("Bon de commande n° 123"),("purchase_order","123"))
        self.assertIsNone(dc.title("Bon de réservation"))
        self.assertIsNone(dc.title("Voir confirmation de commande 123"))

    def test_conflicts(self):
        for extra in ["Facture n° 326", "Confirmation de commande Nr. 2","Bon de commande"]:
            text="Confirmation de commande Nr. 1\n"+extra
            self.assertEqual(dc.title(text),("other",""))
            self.assertIsNone(self.run_check(text).amount_minor)
        self.assertIsNone(dc.title("Ordre N° 4321 - Facture n° 121"))

    def test_amount(self):
        text="Valeur  100.00 CHF                     A payer\nTVA       8.10 CHF                     108.10 CHF\nSection paiement\nCHF 108.10     CHF 108.10"
        d=self.run_check(text)
        self.assertEqual(d.amount_minor,10810)
        self.assertLess(d.confidence["amount"].score,.9)
        self.assertIsNone(self.run_check(text.replace("108.10 CHF","107.50 CHF")).amount_minor)
        self.assertIsNone(self.run_check(text+" CHF 999.00").amount_minor)
        self.assertIsNone(self.run_check(text,currency="EUR").amount_minor)
        self.assertIsNone(dc.payment("Total 10.00\nSection paiement\nCHF 10.00"))
        self.assertEqual(self.run_check(text,"credit_note",-10000).amount_minor,-10000)

    def test_grouped(self):
        self.assertEqual(dc.payment("Montant à payer  2'119.85\nSection paiement\nCHF 2 119.85  CHF 2 119.85"),(211985,"CHF"))

    def test_customs(self):
        s="OFDF\nN° TVA CHE-111.111.111 TVA\nFacture no 123\nBord. de redevances"
        d=self.run_check(s)
        info=json.loads(d.confidence["archive"].detail)
        self.assertEqual(info["document_type"],"customs_invoice")
        self.assertIsNone(info["document_subtype"])
        self.assertIsNone(d.legal_entity_id)
        self.assertNotIn("legal_entity",self.run_check(s+"\nDroits de douane").confidence)

    def test_inclusive_tax(self):
        text="Total 100.00\nTotal CHF inkl. MWST 108.10\nZahlteil\nCHF 108.10 CHF 108.10"
        self.assertEqual(dc.payment(text),(10810,"CHF"))
        self.assertIs(dc.payment(text.replace("MWST 108.10","MWST 110.00")),False)
        self.assertIs(dc.payment("Zahlbetrag 99.00\n"+text),False)

    def test_explicit_vat_invoice_over_tax_notice(self):
        text="OFDF\nFacture de TVA no 6'000'000'123\nTotal en notre faveur 42.00\nSection paiement\nCHF 42.00 CHF 42.00"
        doc=self.run_check(text,"tax_notice",None,None)
        self.assertEqual(doc.amount_minor,4200)
        self.assertEqual(json.loads(doc.confidence["archive"].detail)["document_type"],"customs_invoice")

    def test_evidence(self):
        fields={"requests":[{"page":1,"quote":"Retourner ce formulaire."},{"page":1,"quote":"Faux texte."},
                            {"page":2,"quote":"Retourner ce formulaire."}]}
        self.assertEqual(dc.checked_requests(fields,["Retourner ce formulaire."]),"Page 1 · Retourner ce formulaire.")

    def test_footer(self):
        supplier=Obj(name="Fournisseur fictif SA")
        self.assertIs(dc.known_footer("Fournisseur fictif SA   Tel.\nwww.fournisseurfictif.ch",[supplier]),supplier)
        self.assertIsNone(dc.known_footer("Fournisseur fictif SA\nwww.autre.ch",[supplier]))

    def test_order_invoice(self):
        first="Domaine SA\nClient SA\nOrdre N° 320 - Facture n° 641\nDate\n10.12.2026\n"
        one="Compte / Payable à\nCH00 0000 0000 0000 0000 0\nDomaine SA\nPayable par\nClient SA\nCHF\n123.50\n"
        second="Ordre N° 320 - Facture\n"+one+one
        text="Montant à payer 123.50\nSection paiement\nCHF 123.50   CHF 123.50"
        self.assertEqual(dc.invoice_with_order([first,second],text)["invoice_number"],"641")
        for change in (second.replace("320","321"),second.replace("Client","Autre",1),second+"Facture n° 987\n",
                       second.replace("123.50","123.00",1)):
            self.assertIsNone(dc.invoice_with_order([first,change],text))
        self.assertIsNone(dc.invoice_with_order([first,second,first],text))


if __name__=="__main__":
    unittest.main()
