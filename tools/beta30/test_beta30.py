import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import docpilot_support as mod
from support_schema import validate_report


class Beta30(unittest.TestCase):
    def test_transport_accepts_safe_details_and_preserves_old_fingerprint(self):
        with TemporaryDirectory() as d, patch.dict(os.environ, DOCPILOT_SUPPORT_URL="disabled"):
            app=FastAPI()
            source={"phase":"partial","scan_errors":4,"last_scan":"fixed",
                    "root":r"Z:\\Secrets\\Client",
                    "scan_error_examples":[
                        "Confidentiel.pdf : Fichier uniquement en ligne : rendez-le disponible hors connexion pour le vérifier.",
                        "Autre-secret.pdf : [WinError 5] Accès refusé"]}
            @app.get("/api/v1/documents/1/archive-verification")
            def archive():
                return source
            @app.post("/api/v1/documents/1/quick-filing")
            def filing():
                raise HTTPException(409, {"code":"archive_verification_incomplete","message":"private.pdf"})
            mod.install(app)
            journal=app.state.docpilot_support
            journal.folder=lambda:Path(d)
            journal.version=lambda:"v0.1.0-beta.30"
            old=journal.record({"event":"api.error","stage":"archive","status":"failed",
                                "source":"backend","code":"archive_incomplete","http_status":200})
            with TestClient(app) as c:
                a=c.get("/api/v1/documents/1/archive-verification")
                b=c.get("/api/v1/documents/1/archive-verification")
                self.assertEqual(a.headers["X-DocPilot-Support-Reference"],old["reference"])
                self.assertEqual(a.headers["X-DocPilot-Support-Event"],b.headers["X-DocPilot-Support-Event"])
                r=c.post("/api/v1/documents/1/quick-filing")
                self.assertEqual(r.status_code,409)
            with journal.db() as db:
                docs=[json.loads(x[0]) for x in db.execute("SELECT payload FROM events ORDER BY id")]
            self.assertEqual(len(docs),3)
            for report in docs:
                self.assertTrue(validate_report(report))
                self.assertNotRegex(json.dumps(report),r"Secrets|Client|Confidentiel|Autre-secret|private.pdf")
            self.assertEqual(docs[1]["count"],4)
            self.assertRegex(docs[1]["site"],r"^d300c[0-9a-f]{7}$")
            self.assertEqual(docs[2]["site"],"d30200000000")

    def test_archive_scope_is_read_only_and_stable(self):
        with TemporaryDirectory() as d:
            path=lambda:Path(d)
            a=mod.beta30_archive_diagnostic(path,{"root":r"C:\\Dossier\\Client","scan_errors":0},"archive_incomplete")
            b=mod.beta30_archive_diagnostic(path,{"root":"c:/dossier/client/","scan_errors":0},"archive_incomplete")
            c=mod.beta30_archive_diagnostic(path,{"root":r"C:\\Dossier\\Autre"},"timeout_10060")
            self.assertEqual(a,b)
            self.assertNotEqual(a["site"][5:],c["site"][5:])
            self.assertNotEqual(a["site"][5:],"0000000")
            self.assertEqual(sorted(x.name for x in Path(d).iterdir()),["archive-diagnostic.key"])
            self.assertEqual(mod.beta30_archive_diagnostic(path,{"scan_message":"Dossier de travail non configuré"},
                                                            "archive_incomplete")["site"],"d30010000000")
            self.assertEqual(mod.beta30_archive_diagnostic(path,{"scan_message":"Vérifiez le dossier de travail pour démarrer le scan SHA-256."},
                                                            "archive_incomplete")["site"],"d30000000000")

if __name__ == "__main__":
    unittest.main()
