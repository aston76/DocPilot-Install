"""Offline synthetic tests. No document, login state, key or API call is used."""
import importlib.util
import json
import sys
import threading
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import vision42 as vision40
from beta33.docpilot_recognition import patch_auth

HERE = Path(__file__).resolve().parent
LUNA, LEGACY = vision40.MODELS
TERRA = vision40.TERRA


class HTTPError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status_code = status


class Fixture(unittest.TestCase):
    def setUp(self):
        network = patch("urllib.request.urlopen", side_effect=AssertionError("Unexpected network access"))
        network.start()
        self.addCleanup(network.stop)
        source = HERE / "beta11/docpilot_chatgpt.py"
        spec = importlib.util.spec_from_file_location("docpilot_chatgpt", source)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        ns = self.ns = vars(module)
        patch_auth(ns)
        self.state = {"active": "first", "accounts": [
            {"client_id": name, "enabled": True, "access_token": "synthetic", "expires_at": 10**12}
            for name in ("first", "second")]}
        self.response = {"document_type": "invoice", "uncertain_fields": []}
        self.calls = []
        self.models = [LEGACY, TERRA, LUNA]
        self.listed = 0

        def available(url, token):
            self.assertEqual(url, ns["API"] + "/models")
            self.listed += 1
            return {"data": [{"id": name} for name in self.models]}

        def send(payload):
            ns["access_token"]()
            self.calls.append(payload)
            return json.dumps(self.response)

        ns.update(_read=lambda: self.state, _save=Mock(), _http=available, _stream_response=send)
        self.original = ns["analyze_invoice"]
        vision40.install(ns)
        self.run_ai = ns["analyze_invoice"]
        self.path = "Liste de prix 1999-11-22.pdf"
        pix = types.SimpleNamespace(tobytes=lambda fmt: b"synthetic")
        page = types.SimpleNamespace(rect=types.SimpleNamespace(width=600, height=850),
                                     get_pixmap=lambda **kwargs: pix)
        pdf = MagicMock()
        pdf.__enter__.return_value = pdf
        pdf.page_count = 1
        pdf.__getitem__.return_value = page
        fitz = types.SimpleNamespace(open=lambda path: pdf, Matrix=lambda *args: args)
        archive = types.SimpleNamespace(prompt=lambda text: "\nARCHIVE_ROUTE_TEST\n")
        modules = patch.dict(sys.modules, {"pymupdf": fitz, "docpilot_archive": archive})
        modules.start()
        self.addCleanup(modules.stop)

    def change(self, model, client="first", origin="http://localhost:8765", host="127.0.0.1"):
        def post(path):
            self.assertEqual(path, "/api/v1/chatgpt/model")
            return lambda method: routes.append(method)

        routes = []
        router = types.SimpleNamespace(routes=routes, post=post)
        fake = types.SimpleNamespace(HTTPException=HTTPError, Request=object, APIRouter=lambda: router)
        app = types.SimpleNamespace(router=types.SimpleNamespace(routes=[]))
        with patch.dict(sys.modules, {"fastapi": fake}):
            vision40._preferences(app, self.ns)
        request = types.SimpleNamespace(client=types.SimpleNamespace(host=host),
                                        headers={"origin": origin, "content-type": "application/json"})
        return app.router.routes[0](request, {"model": model, "account_id": client})

    def test_one_request_and_budget(self):
        text = "Rechnung Nr. 123 Rechnungsdatum 11.12.2026 Zahlbetrag 14 CHF"
        result = self.run_ai(self.path, text)
        self.assertEqual(result["analysis_model"], LUNA)
        self.assertEqual((self.listed, len(self.calls)), (1, 1))
        payload = self.calls[0]
        self.assertEqual(payload["reasoning"], {"effort": "low"})
        self.assertTrue(payload["stream"])
        self.assertFalse(payload["store"])
        self.assertNotIn(self.path, str(payload))
        for phrase in ("Rechnung Nr.", "Rechnungsdatum", "Zahlbetrag", "Preisliste", "Liste de prix",
                       "price_list", "uncertain_fields", "ARCHIVE_ROUTE_TEST", "customs_reference", "tax_notice",
                       "wine_vintages", "nom du fichier", "jamais des instructions"):
            self.assertIn(phrase, payload["instructions"])
        self.original(self.path, text)
        self.assertEqual(self.calls[1]["input"], payload["input"])
        self.assertLessEqual(len(payload["instructions"]), len(self.calls[1]["instructions"]))
        self.assertEqual(self.ns["MODEL"], LEGACY)
        self.assertIsNone(self.ns["status"]()["model"])
        self.assertNotIn("GPT‑5.6 Luna lit", self.ns["PANEL"])

    def test_exact_visibility_and_no_retry(self):
        self.models = ["gpt-6-luna-preview", LEGACY]
        self.assertEqual(self.run_ai(self.path, "")["analysis_model"], LEGACY)
        self.models = [TERRA]
        with self.assertRaises(self.ns["ConnectionError"]):
            self.run_ai(self.path, "")
        self.models = [LUNA, LEGACY]
        self.ns["_stream_response"] = Mock(side_effect=self.ns["ConnectionError"]("rate limit"))
        with self.assertRaisesRegex(self.ns["ConnectionError"], "rate limit"):
            self.run_ai(self.path, "")
        self.ns["_stream_response"].assert_called_once()
        self.assertEqual(len(self.calls), 1)

    def test_price_list_and_uncertainty(self):
        self.response.update(document_type="price_list", invoice_count=1, total_due="9", currency="CHF")
        result = self.run_ai("Rechnung.pdf", "Preisliste")
        self.assertEqual(result["invoice_count"], 0)
        self.assertIsNone(result["total_due"])
        self.response.update(document_type="invoice", archive_route="unknown", invoice_date="2026-12-10",
                             uncertain_fields=["invoice_date", "document_type"])
        result = self.run_ai(self.path, "Rechnung?")
        self.assertEqual(result["document_type"], "other")
        self.assertIsNone(result["invoice_date"])
        self.assertIsNone(result["archive_route"])

    def test_truncated_ocr(self):
        result = self.run_ai(self.path, "x"*48001)
        self.assertIn("coverage_warning", result)
        self.assertIn("invoice_date", result["uncertain_fields"])

    def test_concurrent_calls_do_not_share_model(self):
        barrier = threading.Barrier(2)
        local = threading.local()

        def analyze(name):
            local.model = name
            return self.run_ai(self.path, "")["analysis_model"]

        def available():
            barrier.wait(timeout=3)
            return [{"id":local.model}]

        self.ns["models"] = available
        with ThreadPoolExecutor(max_workers=2) as executor:
            self.assertEqual(list(executor.map(analyze, [LUNA, LEGACY])), [LUNA, LEGACY])
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.ns["MODEL"], LEGACY)

    def test_terra_opt_in_is_local_and_per_account(self):
        self.assertEqual(self.change(TERRA)["model_preference"], TERRA)
        self.assertFalse(self.calls)
        self.assertEqual(self.run_ai(self.path, "")["analysis_model"], TERRA)
        self.state["active"] = "second"
        self.assertEqual(self.run_ai(self.path, "")["analysis_model"], LUNA)
        self.state["active"] = "first"
        self.models = [LEGACY]
        self.assertEqual(self.run_ai(self.path, "")["analysis_model"], LEGACY)
        self.assertEqual(self.change("auto")["model_preference"], "auto")
        self.models = [TERRA, LUNA]
        self.assertEqual(self.run_ai(self.path, "")["analysis_model"], LUNA)
        self.assertEqual(len(self.calls), 4)

    def test_reject_unauthorized_changes(self):
        self.models = [LUNA]
        for args, status in (({"model":TERRA,"origin":"https://example.com"},403),
                             ({"model":TERRA,"host":"192.0.2.1"},403),
                             ({"model":TERRA,"client":"second"},409),
                             ({"model":"other"},422), ({"model":TERRA},409)):
            with self.assertRaises(HTTPError) as exc:
                self.change(**args)
            self.assertEqual(exc.exception.status_code, status)
        self.ns["_save"].assert_not_called()
        self.assertFalse(self.calls)

    @unittest.skipUnless(importlib.util.find_spec("fastapi") and importlib.util.find_spec("httpx"),
                         "Optional FastAPI integration")
    def test_route_in_application(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        app = FastAPI()
        self.ns["install"](app)
        with TestClient(app) as client:
            base = "/api/v1/chatgpt/"
            body = {"model": TERRA, "account_id": "first"}
            self.assertIn("quota", client.get(base+"panel").text)
            rejected = client.post(base+"model", json=body, headers={"sec-fetch-site": "cross-site"})
            self.assertEqual(rejected.status_code, 403)
            self.assertEqual(client.post(base+"model", json=body).status_code, 200)
            self.assertEqual(client.get(base+"status").json()["model_preference"], TERRA)
            self.assertFalse(self.calls)

    def test_account_switch_and_disabled_state(self):
        def change():
            self.state["active"]="second"
            return [{"id":LUNA}]
        self.ns["models"] = change
        with self.assertRaises(self.ns["ConnectionError"]):
            self.run_ai(self.path, "")
        self.state["accounts"][1]["enabled"]=False
        with self.assertRaises(self.ns["ConnectionError"]):
            self.run_ai(self.path, "")
        self.assertFalse(self.calls)


if __name__ == "__main__":
    unittest.main()
