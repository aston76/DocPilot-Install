import io,unittest,urllib.error
from unittest.mock import patch
from docpilot_recognition import payment_fields,patch_auth

def fixture():
    body="Facture N° 123456\nVille, le 07 12 2026\n1'234.50\nMontant à payer\n"
    slip="Compte / Payable à\nCH26 3000 5228 5220 5704 W\nFOURNISSEUR TEST SA\nAdresse\nPayable par\nClient Test Sarl\nMontant\n1 234.50\nMonnaie\nCHF\n"
    return [body,slip+'//S1/10/123456/11/261207/20/test\n'+slip]

class Tests(unittest.TestCase):
    def test_printed_fields(self):
        value=payment_fields(fixture())
        self.assertEqual(value['supplier'],'FOURNISSEUR TEST SA')
        self.assertEqual(value['total_due'],'1234.50')
        self.assertEqual(value['invoice_date'],'2026-12-07')
    def test_conflicts_and_incomplete_sections(self):
        for edit in (
            lambda p:[p[0],p[1].replace('261207','261208')],
            lambda p:[p[0]+'Facture N° 654321\n',p[1]],
            lambda p:[p[0],p[1].replace('1 234.50','1 234.60',1)],
            lambda p:[p[0],p[1].replace('FOURNISSEUR TEST SA','AUTRE SA',1)],
            lambda p:[p[0].replace("1'234.50","2'345.60"),p[1]],
            lambda p:["1'234.50\nArticle\n"+p[0].replace("1'234.50","2'345.60"),p[1]],
        ):self.assertIsNone(payment_fields(edit(fixture())))
    def test_invalid_grant_is_actionable_without_leaking_response(self):
        ns={'AUTH':'https://auth.example','status':lambda:{'connected':True},'ConnectionError':RuntimeError,'access_token':lambda:'fixture'}
        patch_auth(ns)
        error=urllib.error.HTTPError('https://auth.example/oauth/token',400,'bad',{},io.BytesIO(b'{"error":"invalid_grant","secret":"private"}'))
        with patch('urllib.request.urlopen',side_effect=error):
            with self.assertRaisesRegex(RuntimeError,'Reconnectez') as raised:ns['_http']('https://auth.example/oauth/token',{})
        self.assertNotIn('private',str(raised.exception))
        self.assertFalse(ns['status']()['connected'])
        with self.assertRaisesRegex(RuntimeError,'Reconnectez'):ns['access_token']()

if __name__=='__main__':unittest.main()
