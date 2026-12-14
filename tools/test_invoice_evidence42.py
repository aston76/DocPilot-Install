"""Synthetic invoice cross-checks."""
from unittest import TestCase, main
from invoice_evidence42 import reference, dates, printed_balance, corroborate
from types import SimpleNamespace as Item

class Evidence(TestCase):
    def test_date(self):
        self.assertEqual(dates("Date de facturation Échéance Date de livraison Source Référence\n12/02/2024 03/03/2024"),"2024-02-12")
        self.assertIsNone(dates("Belegdatum 30.02.2024"))
        self.assertIsNone(dates("Belegdatum 04.12.9000"))
        self.assertIsNone(dates("Belegdatum 01.12.2024\nBelegdatum 02.12.2024"))

    def test_reference(self):
        self.assertEqual(reference("FACTURE N° 12 123456   01/10/2024\nNUMERO FACTURE....: 12  123456"),"12 123456")
        self.assertIsNone(reference("Rechnung 12345\nRechnung 23456"))

    def test_balance(self):
        self.assertEqual(printed_balance("TVA totale 7.10\nTotal facturé CHF 107.10"),(10710,"CHF"))
        for extra in ["Acompte 15.00","Total CHF 108.10","Déjà payé"]:
            self.assertIsNone(printed_balance("Total CHF 107.10\n"+extra))
        self.assertIsNone(printed_balance("TOTAL FACTURE HT 120,00 €"))
        self.assertEqual(printed_balance("Exonéré de TVA\nTOTAL FACTURE HT 120,00 €"),(12000,"EUR"))

    def test_preserve_conflict(self):
        doc=Item(invoice_number=None,invoice_date=None,amount_minor=None,currency=None,
                 confidence={"archive":Item(detail='{"document_type":"invoice"}'),"amount":Item(method="document_conflict")})
        corroborate(doc,"Facture\nTotal CHF 107.10",Item)
        self.assertIsNone(doc.amount_minor)

if __name__=="__main__":
    main()
