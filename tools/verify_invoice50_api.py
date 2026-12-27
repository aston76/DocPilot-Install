"""Check an imported legacy invoice using the actual Windows correction endpoint."""
import json
import os
from pathlib import Path
import sqlite3
import sys
import urllib.error
import urllib.request

if not (__debug__ and sys.platform == "win32" and os.getenv("GITHUB_ACTIONS") == "true"
        and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted" and os.getenv("DOCPILOT_SUPPORT_URL") == "disabled"):
    raise SystemExit("Only for isolated Windows CI fixtures")
db = (Path(os.environ["LOCALAPPDATA"]) / "DocPilot/docpilot.db").resolve(strict=True)
assert db.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve(strict=True))
doc_id = int(sys.argv[1])
base = f"http://127.0.0.1:8765/api/v1/documents/{doc_id}"


def api(path="", method="GET", body=None):
    request = urllib.request.Request(base + path, method=method,
        data=json.dumps(body).encode() if body else None, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


assert api()["original_filename"] == "invoice-fixture.pdf"
api("/archive", "PATCH", {"document_type": "invoice", "confirm_type": True})
# Seed only the detector result on the disposable migrated PDF.
with sqlite3.connect(db) as conn:
    record = conn.execute("SELECT confidence FROM documents WHERE id=? AND original_filename=?",
                          (doc_id, "invoice-fixture.pdf")).fetchone()
    data = json.loads(record[0])
    data["invoice2data"] = {"score": 0., "method": "document_conflict", "detail": "QA invoice conflict"}
    conn.execute("UPDATE documents SET invoice_number=?, confidence=? WHERE id=?",
                 ("QA-70004", json.dumps(data), doc_id))
assert api()["confidence"]["naming_review"]["detail"] == "QA invoice conflict"
corrected = {"invoice_number": "QA-70040"}
assert api("", "PUT", corrected)["confidence"]["naming_review"]["detail"] == "QA invoice conflict"
try:
    api("", "PUT", {**corrected, "confirm_invoice_number": "QA-70004"})
except urllib.error.HTTPError as exc:
    assert exc.code == 422, exc.read()
else:
    raise AssertionError("Stale approval was accepted")
api("", "PUT", {**corrected, "confirm_invoice_number": "QA-70040"})
result = api()
assert result["invoice_number"] == "QA-70040" and not result.get("final_path")
assert result["confidence"]["invoice2data_confirmation"]["detail"] == "QA-70040"
assert result["confidence"].get("naming_review", {}).get("detail") != "QA invoice conflict"
assert api("", "PUT", {"invoice_number": "QA-70041"})["confidence"]["naming_review"]["detail"] == "QA invoice conflict"
print("PASS Windows invoice API: mismatch, confirmation, persistence and invalidation after editing")
