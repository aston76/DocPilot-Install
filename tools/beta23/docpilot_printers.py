"""Detect Windows print queues and remember a local DocPilot preference."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import threading
from time import monotonic
import uuid


_PREFERENCE_FILE = "printer-preferences.json"
_DISCOVERY = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$printers = @(Get-CimInstance -ClassName Win32_Printer -OperationTimeoutSec 5 |
    Select-Object Name, DeviceID, PortName, PNPDeviceID, Default, ExtendedPrinterStatus, PrinterStatus, DetectedErrorState)
ConvertTo-Json -InputObject $printers -Compress
"""


def supported():
    return os.name == "nt"


def _id(kind, value):
    return kind + ":" + hashlib.sha256(value.casefold().encode("utf-8")).hexdigest()


def _enumerate_windows_queues():
    system = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    powershell = system / "System32" / "WindowsPowerShell" / "v1.0"
    env = dict(os.environ, PSModulePath=str(powershell / "Modules"))
    completed = subprocess.run(
        [str(powershell / "powershell.exe"), "-NoProfile", "-NonInteractive", "-Command", _DISCOVERY],
        capture_output=True, env=env, timeout=10,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if completed.returncode:
        raise OSError("The Windows printer inventory failed")
    values = json.loads(completed.stdout.decode("utf-8-sig"))
    if not isinstance(values, list):
        raise ValueError("Invalid Windows printer inventory")

    queues = {}
    for item in values:
        if not isinstance(item, dict) or not isinstance(item.get("Name"), str) or not item["Name"]:
            continue
        name = item["Name"]
        device = item.get("DeviceID") or name
        if not isinstance(device, str):
            continue
        queue_id = _id("queue", device)
        port = item.get("PortName")
        hardware = item.get("PNPDeviceID")
        # A WSD UUID identifies the network device independently of its IP.
        # Queue ports and model names may be reused for unrelated devices.
        hardware_id = None
        wsd_prefix = r"swd\dafwsdprovider\urn:uuid:"
        if isinstance(hardware, str) and hardware.casefold().startswith(wsd_prefix):
            try:
                hardware_id = "wsd:" + str(uuid.UUID(hardware[len(wsd_prefix):].partition("/")[0]))
            except ValueError:
                pass
        offline = (
            item.get("ExtendedPrinterStatus") == 7
            or item.get("PrinterStatus") == 7
            or item.get("DetectedErrorState") == 9
        )
        queues.setdefault(queue_id, {
            "id": queue_id,
            "name": name,
            "label": f"{name} · {port}" if isinstance(port, str) and port else name,
            "windows_default": item.get("Default") is True,
            "offline": True if offline else None,
            "hardware_id": hardware_id,
        })
    return sorted(queues.values(), key=lambda queue: (queue["name"].casefold(), queue["id"]))


def _preference(path):
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(record, dict) and isinstance(record.get("id"), str) and isinstance(record.get("name"), str):
        return record
    return None


def _save_preference(path, queue):
    if queue is None:
        path.unlink(missing_ok=True)
        return
    record = {field: queue.get(field) for field in ("id", "name", "hardware_id")}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.stem}-{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _state(path, queues, detected):
    preferred = _preference(path)
    selected = None
    if not detected:
        message = "Windows ne répond pas à la recherche d’imprimantes. Actualisez pour réessayer."
    elif preferred:
        selected = next((queue for queue in queues if queue["id"] == preferred["id"]), None)
        message = "Imprimante détectée par Windows." if selected else (
            "Imprimante mémorisée introuvable dans Windows. Sélectionnez une imprimante détectée."
        )
        if selected is None and preferred.get("hardware_id"):
            matches = [queue for queue in queues if queue["hardware_id"] == preferred["hardware_id"]]
            if len(matches) == 1:
                try:
                    _save_preference(path, matches[0])
                except OSError:
                    message = "Imprimante retrouvée. Le choix enregistré n’a pas pu être mis à jour."
                else:
                    selected = preferred = matches[0]
                    message = "Imprimante retrouvée. Le choix enregistré a été mis à jour."
    else:
        defaults = [queue for queue in queues if queue["windows_default"]]
        if len(defaults) == 1:
            selected = defaults[0]
        elif len(queues) == 1:
            selected = queues[0]
        message = "Imprimante détectée par Windows." if selected else (
            "Choisissez une imprimante détectée par Windows." if queues else "Aucune imprimante détectée par Windows."
        )
    if selected and selected["offline"]:
        message = "Imprimante signalée hors ligne par Windows."
    return {
        "supported": True,
        "detected": detected,
        "devices": [
            {key: value for key, value in queue.items() if key != "hardware_id"}
            for queue in queues
        ],
        "selected_device_id": selected["id"] if selected else None,
        "preferred_device_id": preferred["id"] if preferred else None,
        "preferred_device_name": (selected or preferred)["name"] if preferred else None,
        "message": message,
    }


def install(router, local, data_dir):
    from fastapi import Body, HTTPException, Request

    lock = threading.RLock()
    queues = []
    detected = False
    expires = float("-inf")

    def refresh_inventory(force=False):
        nonlocal queues, detected, expires
        if force or monotonic() >= expires:
            try:
                queues = _enumerate_windows_queues()
                detected = True
            except (OSError, ValueError, subprocess.TimeoutExpired):
                queues = []
                detected = False
            expires = monotonic() + (15 if detected else 4)

    @router.get("/api/v1/printers")
    def listing(request: Request, refresh: bool = False):
        local(request)
        if not supported():
            return {
                "supported": False, "detected": False, "devices": [],
                "selected_device_id": None, "preferred_device_id": None, "preferred_device_name": None,
                "message": "La détection des imprimantes est disponible sur le poste Windows.",
            }
        with lock:
            refresh_inventory(refresh)
            return _state(data_dir() / _PREFERENCE_FILE, queues, detected)

    @router.post("/api/v1/printers")
    def select(request: Request, body: dict = Body(...)):
        local(request)
        if not supported():
            raise HTTPException(409, "Choix de l’imprimante disponible uniquement sur Windows.")
        if set(body) != {"device"} or (body["device"] is not None and not isinstance(body["device"], str)):
            raise HTTPException(422, "Choisissez une imprimante détectée.")
        device = body["device"]
        path = data_dir() / _PREFERENCE_FILE
        with lock:
            refresh_inventory()
            selected = None
            if device is not None:
                if not detected:
                    raise HTTPException(503, "Inventaire des imprimantes indisponible. Actualisez pour réessayer.")
                selected = next((queue for queue in queues if queue["id"] == device), None)
                if selected is None:
                    raise HTTPException(409, "Cette imprimante n’est plus détectée. Actualisez la liste.")
            try:
                _save_preference(path, selected)
            except OSError:
                raise HTTPException(503, "Impossible d’enregistrer le choix de l’imprimante.") from None
            return _state(path, queues, detected)
