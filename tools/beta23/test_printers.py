import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.testclient import TestClient

import docpilot_printers as printers


URL = "/api/v1/printers"
WSD = r"SWD\DAFWSDProvider\urn:uuid:a31bf8ff-8bf3-40e0-bb15-107deed612a2/http://device/PrintService"


def client_for(folder):
    app = FastAPI()
    router = APIRouter()

    def local(request):
        if request.headers.get("origin"):
            raise HTTPException(403, "Origine refusée")

    printers.install(router, local, lambda: folder)
    app.include_router(router)
    return TestClient(app)


def queue(name, port, *, identity=None, hardware=None, default=False, status=3):
    return {
        "Name": name,
        "DeviceID": identity or name,
        "PortName": port,
        "PNPDeviceID": hardware,
        "Default": default,
        "PrinterStatus": status,
    }


with TemporaryDirectory() as tmp, patch.object(printers, "supported", return_value=True):
    folder = Path(tmp)
    scanner_preference = folder / "preferences.json"
    scanner_preference.write_text('{"default_device_id":"scanner-1"}', encoding="utf-8")
    inventory = [
        queue("Imprimer en PDF", "PORTPROMPT:", default=True),
        queue("Kyocera bureau", "IP_192.0.2.10", hardware=WSD, status=7),
    ]
    calls = []
    discovery_failure = False
    now = 100

    def powershell(command, **options):
        calls.append(command)
        assert options["timeout"] == 10
        assert "Get-CimInstance -ClassName Win32_Printer" in command[-1]
        assert "Set-Printer" not in command[-1]
        if discovery_failure:
            raise subprocess.TimeoutExpired(command, options["timeout"])
        output = json.dumps(inventory, ensure_ascii=False).encode("utf-8")
        return subprocess.CompletedProcess(command, 0, output, b"")

    with patch.object(printers.subprocess, "run", side_effect=powershell), patch.object(
        printers, "monotonic", side_effect=lambda: now
    ):
        client = client_for(folder)
        initial = client.get(URL).json()
        assert initial["supported"] and initial["detected"]
        assert initial["preferred_device_id"] is None
        default, kyocera = initial["devices"]
        assert default["name"] == "Imprimer en PDF"
        assert default["offline"] is None
        assert initial["selected_device_id"] == default["id"]
        assert kyocera["offline"] is True
        assert "192.0.2.10" in kyocera["label"]
        assert "hardware_id" not in kyocera

        selected = client.post(URL, json={"device": kyocera["id"]}).json()
        assert len(calls) == 1
        assert selected["selected_device_id"] == selected["preferred_device_id"] == kyocera["id"]
        assert "hors ligne" in selected["message"]
        assert json.loads(scanner_preference.read_text()) == {"default_device_id": "scanner-1"}
        assert client.post(URL, json={"device": "other"}).status_code == 409
        assert client.post(URL, json={"device": 4}).status_code == 422
        assert client.post(URL, json={"device": None, "extra": True}).status_code == 422
        cross_site = {"origin": "https://bad.invalid"}
        assert client.get(URL, headers=cross_site).status_code == 403
        assert client.post(URL, json={"device": None}, headers=cross_site).status_code == 403

        inventory[1] = queue("Kyocera bureau", "IP_192.0.2.11", hardware=WSD)
        refreshed = client.get(URL + "?refresh=true").json()
        assert len(calls) == 2
        assert refreshed["selected_device_id"] == kyocera["id"]
        assert "192.0.2.11" in refreshed["devices"][1]["label"]
        assert "détectée" in refreshed["message"]

        inventory[1] = queue("Kyocera nouveau nom", "IP_192.0.2.11", hardware=WSD)
        now += 16  # An ordinary request refreshes the inventory after its short TTL.
        rediscovered = client.get(URL).json()
        assert len(calls) == 3
        assert rediscovered["selected_device_id"] != kyocera["id"]
        assert rediscovered["selected_device_id"] == rediscovered["preferred_device_id"]
        assert rediscovered["preferred_device_name"] == "Kyocera nouveau nom"
        assert "retrouvée" in rediscovered["message"]
        preferred_id = rediscovered["preferred_device_id"]
        assert client_for(folder).get(URL).json()["preferred_device_id"] == preferred_id

        inventory[1:] = [
            queue("Kyocera A", "WSD-A", hardware=WSD),
            queue("Kyocera B", "WSD-B", hardware=WSD),
        ]
        ambiguous = client.get(URL + "?refresh=true").json()
        assert ambiguous["selected_device_id"] is None
        assert ambiguous["preferred_device_id"] == preferred_id
        assert "introuvable" in ambiguous["message"]

        inventory[1:] = [queue("Kyocera nouveau nom", "IP_192.0.2.12", identity="Autre file")]
        similar = client.get(URL + "?refresh=true").json()
        assert similar["selected_device_id"] is None
        assert similar["preferred_device_id"] == preferred_id

        discovery_failure = True
        unavailable = client.get(URL + "?refresh=true").json()
        assert not unavailable["detected"] and not unavailable["devices"]
        assert unavailable["preferred_device_id"] == preferred_id
        assert client.post(URL, json={"device": default["id"]}).status_code == 503
        cleared = client.post(URL, json={"device": None}).json()
        assert cleared["preferred_device_id"] is None

        discovery_failure = False
        recovered = client.get(URL + "?refresh=true").json()
        assert recovered["selected_device_id"] == default["id"]
        assert recovered["preferred_device_id"] is None
        inventory.clear()
        empty = client.get(URL + "?refresh=true").json()
        assert empty["detected"] and not empty["devices"] and empty["selected_device_id"] is None
        assert "Aucune imprimante" in empty["message"]

with TemporaryDirectory() as tmp, patch.object(printers, "supported", return_value=False):
    client = client_for(Path(tmp))
    assert client.get(URL).json()["supported"] is False
    assert client.post(URL, json={"device": None}).status_code == 409

print("PASS: Windows printer inventory, offline status, independent choice, port changes, unambiguous WSD recovery and refresh.")
