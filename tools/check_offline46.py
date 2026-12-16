"""Regression on a disposable Windows archive, called by the native test harness."""
import json
import time
import urllib.error
import urllib.request


def check_offline(api, base, root, url):
    original = api(url)
    assert original["proposed_path"] and original["destination_absolute"]
    assert not original.get("final_path")
    fields = ("id", "status", "proposed_path", "proposed_filename", "final_path")

    def unchanged(record):
        assert all(record.get(k) == original.get(k) for k in fields)

    invoices = root / "Factures"
    hidden = root / "QA-offline"
    assert invoices.is_dir() and not hidden.exists()

    def wait_ready(expected):
        api("/workspace/check", method="POST")
        for _ in range(60):
            status = api("/workspace")
            if status["ready"] is expected and status.get("state") != "checking":
                return
            time.sleep(0.25)
        raise AssertionError("Unexpected archive availability")

    invoices.rename(hidden)
    try:
        wait_ready(False)
        for _ in range(3):
            listed = next(item for item in api("/documents") if item["id"] == original["id"])
            for item in (listed, api(url)):
                unchanged(item)
                assert item["destination_absolute"] is None
        # Refuse writes to this invalid archive even if a proposal already exists.
        request = urllib.request.Request(base + url + "/validate", method="POST")
        try:
            with urllib.request.urlopen(request, timeout=30):
                raise AssertionError("Unverified archive accepted")
        except urllib.error.HTTPError as exc:
            assert exc.code == 423 and json.load(exc)["detail"]["code"] == "workspace_invalid"
        unchanged(api(url))
        assert not invoices.exists()
    finally:
        hidden.rename(invoices)
    wait_ready(True)
    restored = api(url)
    unchanged(restored)
    assert restored["destination_absolute"] == original["destination_absolute"]
    print("PASS: offline list and details, blocked write, unchanged proposal and restored preview")
