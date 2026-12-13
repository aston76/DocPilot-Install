"""Offline document naming tests. All examples are synthetic."""
import unittest
from datetime import date
from types import SimpleNamespace

from naming40 import LABELS, automatic, dated_price_list, manual, review, suffix_for


def sample(text, day=None, original="RS Nr. 1234567 vom 10.10.2026.pdf"):
    return SimpleNamespace(extracted_text=text, confidence={}, invoice_date=day, original_filename=original)


class Naming(unittest.TestCase):
    def test_price_list_without_date_never_uses_mail_name(self):
        doc = sample("Liste de prix\nArticle A CHF 12.00\nArticle B CHF 25.00")
        self.assertFalse(review(doc, "price_list"))
        self.assertEqual(automatic(doc, "price_list", "Atelier Fictif SA", ".pdf"), "Atelier Fictif SA - Liste de prix.pdf")
        self.assertTrue(review(doc, "invoice"))

    def test_french_and_german_validity(self):
        for text in ("Tarifs du 09.11.2026", "Liste de prix au 9/11/2026", "Preisliste\nGültig ab 09.11.2026"):
            self.assertEqual(dated_price_list(text), date(2026, 11, 9))
        self.assertIsNone(dated_price_list("Liste de prix\nRécolte 2020\nÉchéance 05.01.2027"))
        self.assertIsNone(dated_price_list("Tarif du 29.02.2025"))
        self.assertIsNone(dated_price_list("Tarif du 01.02.2026\nTarif du 01.06.2026"))

    def test_invoice_disguised_as_price_list(self):
        doc = sample("Rechnung Nr. 12456\nRechnungsdatum 01.01.2026\nRechnungsbetrag CHF 45.00", original="Tarifs.pdf")
        self.assertIn("facture", review(doc, "price_list"))
        self.assertFalse(review(doc, "invoice"))
        doc.confidence["naming_type"] = {"detail": "contract"}
        self.assertTrue(review(doc, "price_list"))
        doc.confidence["naming_type"] = {"detail": "price_list"}
        self.assertFalse(review(doc, "price_list"))

    def test_empty_or_ambiguous(self):
        doc = sample("")
        self.assertTrue(review(doc, "price_list"))
        doc.confidence["ai"] = {"method": "document_ambiguous"}
        self.assertTrue(review(doc, "invoice"))

    def test_supplier_and_manually_corrected_date(self):
        doc = sample("Liste de prix", date(2026, 11, 9), original="Catalogue.xlsx")
        source = SimpleNamespace(converted=True)
        self.assertEqual(suffix_for(doc, source, False), ".xlsx")
        self.assertEqual(suffix_for(doc, source, True), ".pdf")
        self.assertEqual(automatic(doc, "price_list", "Société/Exemple", ".xlsx"),
                         "Société Exemple - Liste de prix - 09.11.2026.xlsx")
        self.assertEqual(manual("Mon classeur.xlsx", ".xlsx"), "Mon classeur.xlsx")

    def test_file_safety(self):
        for value in ("../x.pdf", "aux.txt.pdf", "con.pdf", "a\\b.pdf", "a:stream", ".", ".pdf", "x" * 121):
            with self.assertRaises(ValueError):
                manual(value, ".pdf")
        for kind in LABELS:
            name = automatic(sample(""), kind, "Nom sans fin " * 40, ".pdf")
            self.assertLessEqual(len(name), 124)
            self.assertIn(LABELS[kind], name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
