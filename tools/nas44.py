"""Local archive diagnostics. Never copy PowerShell errors or unrelated shares into the report."""
import json
import os
import re
import subprocess
import threading
from datetime import datetime
from pathlib import Path, PureWindowsPath

from fastapi import APIRouter, HTTPException, Request, Response

_busy = threading.Lock()
_PREFIX = r"""
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
$WarningPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$result=[ordered]@{}
function Measure-LocalItem($key, [scriptblock]$probe) {
  try {
    $values=@(& $probe)
    if ($key -eq 'drive') { $result[$key]=[bool]$values.Count }
    else { $result[$key]=$values }
  } catch [System.UnauthorizedAccessException] { $result[$key]='denied' }
    catch [System.Management.Automation.CommandNotFoundException] { $result[$key]='missing' }
    catch { $result[$key]='failed' }
}
"""
# Keep local checks independent of stalled network providers and DNS.
_GROUPS = (
    (("drive", "routes"), r"""
Measure-LocalItem drive {
  Get-Process | Where-Object {$_.Name -match '^(cloud-drive|synology-drive|synologydrive)'}
}
Measure-LocalItem routes {
  foreach ($adapter in [Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()) {
    if ($adapter.OperationalStatus -ne 'Up') { continue }
    $info=$adapter.GetIPProperties()
    foreach ($gateway in $info.GatewayAddresses) {
      if ($gateway.Address.AddressFamily -ne 'InterNetwork') { continue }
      foreach ($ip in $info.UnicastAddresses) {
        if ($ip.Address.AddressFamily -eq 'InterNetwork') { "$($ip.Address) via $($gateway.Address)" }
      }
    }
  }
}
"""),
    (("dns", "drives"), r"""
Measure-LocalItem dns {
  Resolve-DnsName ViniServeur -Type A -QuickTimeout | ForEach-Object {$_.IPAddress}
}
Measure-LocalItem drives {
  Get-PSDrive -PSProvider FileSystem | Where-Object {$_.DisplayRoot} | ForEach-Object {
    [ordered]@{local=($_.Name + ':');remote=$_.DisplayRoot;status=''}
  }
}
"""),
    (("mappings", "shares"), r"""
Measure-LocalItem mappings {
  Get-SmbMapping | ForEach-Object {
    [ordered]@{local=$_.LocalPath;remote=$_.RemotePath;status=[string]$_.Status}
  }
}
Measure-LocalItem shares {
  Get-SmbConnection | ForEach-Object {
    [ordered]@{remote="\\$($_.ServerName)\$($_.ShareName)";status="SMB $($_.Dialect)"}
  }
}
"""),
)
_ERRORS = {"denied": "accès refusé", "missing": "commande indisponible",
           "failed": "échec du contrôle Windows", "timeout": "délai dépassé",
           "shell": "PowerShell indisponible", "invalid": "réponse Windows illisible"}


def _collect(shell, keys, script, result):
    try:
        proc = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command",
                               _PREFIX + script + "\n$result | ConvertTo-Json -Depth 4 -Compress"],
                              timeout=9, check=False, capture_output=True,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if proc.returncode:
            failure = "failed"
        else:
            data = json.loads(proc.stdout.decode("utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError
            for key in keys:
                value = data.get(key)
                if isinstance(value, bool if key == "drive" else list) or isinstance(value, str) and value in _ERRORS:
                    result[key] = value
                else:
                    result[key] = "invalid"
            return
    except subprocess.TimeoutExpired:
        failure = "timeout"
    except PermissionError:
        failure = "denied"
    except OSError:
        failure = "shell"
    except ValueError:
        failure = "invalid"
    result.update(dict.fromkeys(keys, failure))


def windows_info():
    if os.name != "nt" or not os.environ.get("SystemRoot"):
        return {key: "shell" for keys, _ in _GROUPS for key in keys}
    shell = str(Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe")
    result = {}
    workers = [threading.Thread(target=_collect, args=(shell, keys, script, result))
               for keys, script in _GROUPS]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    return result


def clean(value):
    text = re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", " ", str(value or ""))
    return re.sub(r"(?i)([\\/]users[\\/])[^\\/]+", r"\1[profil]", text)[:350]


def network_lines(data, roots):
    def reason(key):
        code = data.get(key)
        return "non vérifié · " + _ERRORS.get(code if isinstance(code, str) else "", "résultat indisponible")

    def values(key):
        items = data.get(key)
        if not isinstance(items, list):
            return reason(key)
        return ", ".join(clean(v) for v in items[:12] if isinstance(v, str) and v) or "aucun résultat"

    drive = data.get("drive")
    process = ("détecté" if drive else "non détecté") if isinstance(drive, bool) else reason("drive")
    lines = ["IP et passerelle : " + values("routes"), "ViniServeur (DNS) : " + values("dns"),
             "Processus Drive : " + process]
    known = {PureWindowsPath(p).drive.casefold() for p in roots if p}
    for key, label in (("drives", "Lecteurs"), ("mappings", "Montages SMB"), ("shares", "Connexions SMB")):
        rows = []
        items = data.get(key)
        if not isinstance(items, list):
            lines.append(label + " : " + reason(key))
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            path = PureWindowsPath(str(item.get("remote") or ""))
            if not path.drive.startswith("\\\\"):
                continue
            share = path.drive.rsplit("\\", 1)[-1].casefold()
            if path.drive.casefold() not in known and share not in ("commun", "viniwine sàrl"):
                continue
            local = str(item.get("local") or "")
            letter = local if re.fullmatch(r"[A-Za-z]:", local) else ""
            rows.append(clean(letter + " " + path.drive + " " + str(item.get("status") or "")).strip())
        lines.append(label + " : " + (" | ".join(rows[:12]) or "aucun partage associé"))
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
    elif (state.get("ready") and valid and w._same_path(root, drive)
          and connection.local_fallback(root)):
        ready = True
        title = "Classement local disponible"
        message = "Vous pouvez classer sur ce PC. Vérifiez ensuite la synchronisation dans Synology Drive Client."
    elif not state.get("ready") or not valid or interrupted:
        title = "Classement en attente"
        if direct == "accessible":
            message = "Le partage répond. Relancez la détection du dossier."
        elif synced == "accessible":
            message = "Relancez la détection. Si le blocage persiste, vérifiez les droits d’écriture du dossier Synology Drive."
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
             "Partage direct : " + (clean(smb) + " · " if smb else "") + direct]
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
