"""User-initiated, local-only diagnostics for the configured Windows archive."""
import json
import os
import re
import subprocess
import threading
from datetime import datetime
from pathlib import Path, PureWindowsPath

from fastapi import APIRouter, HTTPException, Request, Response

_busy = threading.Lock()
_SCRIPT = r"""
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$result=[ordered]@{}
try {
  $result.drives=@(Get-PSDrive -PSProvider FileSystem | Where-Object {$_.DisplayRoot} | ForEach-Object {
    [ordered]@{local=($_.Name + ':');remote=$_.DisplayRoot;status=''}
  })
} catch {}
try {
  $routes=@(Get-NetIPConfiguration | Where-Object {$_.IPv4DefaultGateway} |
    ForEach-Object { "$($_.IPv4Address.IPAddress) via $($_.IPv4DefaultGateway.NextHop)" })
  $result.routes=$routes
} catch {}
try {
  $result.mappings=@(Get-SmbMapping | ForEach-Object {
    [ordered]@{local=$_.LocalPath;remote=$_.RemotePath;status=[string]$_.Status}
  })
} catch {}
try {
  $result.shares=@(Get-SmbConnection | ForEach-Object {
    [ordered]@{remote="\\$($_.ServerName)\$($_.ShareName)";status="SMB $($_.Dialect)"}
  })
} catch {}
$result.drive=[bool](Get-Process -ErrorAction SilentlyContinue | Where-Object {$_.Name -match '^(cloud-drive|synology-drive|synologydrive)'})
try { $result.dns=@(Resolve-DnsName ViniServeur -Type A -QuickTimeout | ForEach-Object {$_.IPAddress}) } catch {}
$result | ConvertTo-Json -Depth 4 -Compress
"""


def windows_info():
    if os.name != "nt":
        return {}
    try:
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        proc = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", _SCRIPT],
                              timeout=15, check=False, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        data = json.loads(proc.stdout.decode("utf-8-sig"))
        if not proc.returncode and isinstance(data, dict):
            return data
    except (OSError, KeyError, ValueError, subprocess.TimeoutExpired):
        pass
    return {}


def clean(value):
    text = re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", " ", str(value or ""))
    return re.sub(r"(?i)([\\/]users[\\/])[^\\/]+", r"\1[profil]", text)[:350]


def network_lines(data, roots):
    def values(key):
        if key not in data:
            return "non vérifié"
        return ", ".join(clean(v) for v in data[key] if v) or "aucun résultat"

    lines = ["IP et passerelle : " + values("routes"), "ViniServeur (DNS) : " + values("dns"),
             "Processus Drive : " + {True: "détecté", False: "non détecté"}.get(data.get("drive"), "non vérifié")]
    known = {PureWindowsPath(p).drive.casefold() for p in roots if p}
    for key, label in (("drives", "Lecteurs"), ("mappings", "Montages SMB"), ("shares", "Connexions SMB")):
        rows = []
        for item in data.get(key, []):
            remote = item.get("remote") or ""
            local = item.get("local") or ""
            path = PureWindowsPath(remote)
            if not path.drive.startswith("\\\\"):
                continue
            host, _, share = path.drive[2:].partition("\\")
            if not (host.casefold() in ("viniserveur", "viniserveur.local") or host in data.get("dns", [])
                    or path.drive.casefold() in known or (local and local.casefold() in known)
                    or share.casefold() in ("commun", "viniwine sàrl")):
                continue
            rows.append(clean(local + " " + remote + " " + (item.get("status") or "")).strip())
        lines.append(label + " : " + (" | ".join(rows[:12]) or
                     ("aucun partage associé" if key in data else "non vérifié")))
    return lines


def diagnose(w, connection, gate, version):
    # Workspace checks run asynchronously. Collect local network data while
    # discovery finishes, then take a fresh snapshot instead of the old route.
    network = windows_info()
    checking = getattr(w, "_checking", None)
    pending = False
    if checking is not None:
        if checking.acquire(timeout=8):
            checking.release()
        else:
            pending = True
    state = dict(w._state)
    record = w.read_catalogue() or {}
    company = record.get("company") or state.get("company")
    root = state.get("root") or record.get("root")
    vini = bool(company and w.key(company) == w.key(w.DRIVE_COMPANY))
    drive = str(w._drive_archive()) if vini else None
    smb = record.get("synology_smb") if vini else None
    if root and w._network_archive(root):
        smb = root
    if smb and not w._network_archive(smb):
        smb = None
    results = {}

    def accessible(path):
        if not path:
            return "non configuré"
        if path not in results:
            results[path] = "accessible" if company and w.identity(path, company) else "absent ou non reconnu"
        return results[path]

    valid = accessible(root) == "accessible"
    direct = accessible(smb)
    synced = accessible(drive)
    interrupted = bool(root and connection.interrupted(root))
    update = gate.view() if gate else {}
    ready = False
    if update.get("required"):
        title, message = "Mise à jour requise", "Terminez la mise à jour et relancez DocPilot."
    elif pending:
        title = "Détection en cours"
        message = "La recherche prend plus de temps. Relancez le diagnostic dans quelques instants."
    elif not state.get("ready") or not valid or interrupted:
        title = "Classement en attente"
        if direct == "accessible":
            message = "Le partage répond. Relancez la détection du dossier."
        elif synced == "accessible" and not connection.interrupted(drive):
            message = "La copie Synology Drive est accessible. Relancez la détection du dossier."
        elif vini:
            message = "Vérifiez la connexion dans Synology Drive Client, puis relancez la détection."
        else:
            message = "Ouvrez le dossier de travail dans Windows, puis relancez la détection."
    else:
        ready = True
        if w._same_path(root, drive):
            title = "Dossier Synology Drive accessible"
            message = "Vérifiez la synchronisation dans Drive Client avant de classer."
        elif w._same_path(root, smb):
            title, message = "NAS accessible", "DocPilot peut lire le partage réseau direct."
        else:
            title, message = "Dossier accessible", "DocPilot peut lire le dossier de travail."
    lines = ["DocPilot " + clean(version) + " · " + datetime.now().astimezone().isoformat(timespec="seconds"),
             title, message, "Mise à jour : " + clean(update.get("status") or "non vérifiée") +
             " · dernière version connue " + clean(update.get("latest") or "inconnue"),
             "Dossier de travail : " + clean(root) + " · " + accessible(root),
             "Mode : " + clean(state.get("mode") or state.get("state")),
             "Partage direct : " + clean(smb) + " · " + direct]
    if vini:
        lines.append("Synology Drive : " + clean(drive) + " · " + synced)
        if connection.interrupted(drive):
            lines.append("Interruption récente signalée par Drive Client.")
    lines.extend(network_lines(network, (root, smb)))
    return {"title": title, "message": message, "ready": ready, "report": "\n".join(lines)}


def install(app):
    import docpilot_local_filing as connection
    import docpilot_update as updater
    import docpilot_workspace as workspace
    from docpilot_support import _local

    router = APIRouter()

    @router.get("/api/v1/workspace/diagnostic")
    def diagnostic(request: Request, response: Response):
        if not _local(request):
            raise HTTPException(403, "Accès local uniquement.")
        if not _busy.acquire(blocking=False):
            raise HTTPException(409, "Un diagnostic est déjà en cours.")
        try:
            response.headers["Cache-Control"] = "no-store"
            return diagnose(workspace, connection, getattr(app.state, "docpilot_action_update", None), updater.VERSION)
        finally:
            _busy.release()

    app.router.routes[0:0] = router.routes
