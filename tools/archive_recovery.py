"""Read small on-demand batches in the verified Drive archive, never pin or write a document."""
import hashlib
import logging
import os
import shutil
import stat
import threading
import time
from collections import deque
from importlib import import_module
from logging.handlers import RotatingFileHandler

# Modules included in the packaged Windows application.
filing = import_module("docpilot_local_filing")
workspace = import_module("docpilot_workspace")

WINDOWS = os.name == "nt"
MIB = 1024 * 1024
MAX_BATCH = 32
MAX_FILE = 32 * MIB
MAX_BATCH_BYTES = 128 * MIB
MIN_FREE = 512 * MIB
WINDOW = 300
RECALL_SECONDS = 8
# The probe thread owns this lock until the actual Windows read ends, even after timeout.
_busy = threading.Lock()
_history = deque()
_pause_until = 0.0
_log_lock = threading.Lock()
_log = logging.getLogger("docpilot.archive.local")
_log.propagate = False
_log.setLevel(logging.INFO)
_last_log = {}


def note(event, message):
    """Only fixed messages and counters go here. No invoice name, path or exception."""
    try:
        with _log_lock:
            now = time.monotonic()
            last, stamp = _last_log.get(event, ("", 0))
            if last == message and 0 <= now - stamp < WINDOW:
                return
            if not _log.handlers:
                folder = workspace.data_dir()
                folder.mkdir(parents=True, exist_ok=True)
                handler = RotatingFileHandler(folder / "archive.log", maxBytes=512 * 1024,
                                              backupCount=2, encoding="utf-8")
                handler.setFormatter(logging.Formatter("%(asctime)s | %(message)s", "%Y-%m-%d %H:%M:%S"))
                _log.addHandler(handler)
            _log.info("Archive · %s", message)
            _last_log[event] = message, now
    except (OSError, ValueError):
        pass  # The log is optional, the verification is not.


class Pending(OSError):
    pass


RETRY = "Nouvel essai automatique. Si l’attente persiste, vérifiez la connexion dans Synology Drive Client."
SPACE = "Libérez de l’espace sur le PC. DocPilot réessaiera automatiquement."
VOLUME = ("Pour limiter les téléchargements, DocPilot vérifie en priorité les fichiers liés à votre facture. "
          "Pour tout vérifier, reconnectez le réseau de l’entreprise.")
LARGE = "Fichier volumineux. Reconnectez le réseau de l’entreprise ou rendez le fichier disponible hors connexion."
OTHER = "Rendez le fichier disponible hors connexion puis relancez le contrôle."
BUSY = "Récupération en cours. DocPilot réessaiera automatiquement."
DENIED = "Accès refusé. Vérifiez les droits de lecture dans Synology Drive."
CHANGED = "Le fichier a changé. DocPilot le vérifiera à nouveau après la synchronisation."


def _check_drive(root):
    # A scanner can outlive a change of company or a switch back to SMB.
    if not WINDOWS or not workspace._same_path(root, workspace._drive_archive()):
        raise Pending(OTHER)
    state = dict(workspace._state)
    if not state.get("ready") or not workspace._same_path(root, state.get("root")) or filing.interrupted(root):
        raise Pending(RETRY)


def _read(root, path, before, targeted):
    global _pause_until
    if not _busy.acquire(False):
        raise Pending(BUSY)
    try:
        _check_drive(root)
        now = time.monotonic()
        while _history and now - _history[0][0] >= WINDOW:
            _history.popleft()
        if now < _pause_until:
            raise Pending(RETRY)
        if before.st_size > (MAX_BATCH_BYTES if targeted else MAX_FILE):
            raise Pending(LARGE)
        if not targeted and (len(_history) >= MAX_BATCH or
                             sum(n for _, n in _history) + before.st_size > MAX_BATCH_BYTES):
            raise Pending(VOLUME)
        if shutil.disk_usage(root).free < before.st_size + MIN_FREE:
            raise Pending(SPACE)
        # No path from a remote index is ever opened directly.
        if path.is_symlink() or not path.resolve(strict=True).is_relative_to(root.resolve(strict=True)):
            raise Pending(DENIED)
        if not stat.S_ISREG(before.st_mode):
            raise Pending(DENIED)
        if not targeted:
            _history.append((now, before.st_size))
        # Reading the normal Windows file asks the installed client for its bytes.
        # Re-read once if hydration itself changed creation metadata.
        for _ in range(2):
            _check_drive(root)
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                opened = os.fstat(stream.fileno())
                if (opened.st_size != before.st_size or opened.st_mtime_ns != before.st_mtime_ns
                        or not os.path.samestat(before, opened)):
                    raise Pending(CHANGED)
                remaining = before.st_size
                while remaining:
                    data = stream.read(min(remaining, MIB))
                    if not data:
                        raise Pending(CHANGED)
                    digest.update(data)
                    remaining -= len(data)
                if stream.read(1):
                    raise Pending(CHANGED)
            after = path.stat()
            if (not os.path.samestat(opened, after) or after.st_size != opened.st_size
                    or after.st_mtime_ns != opened.st_mtime_ns):
                raise Pending(CHANGED)
            if before.st_ctime_ns == after.st_ctime_ns:
                _check_drive(root)
                return after, digest.hexdigest()
            before = after
        raise Pending(CHANGED)
    except Pending:
        raise
    except PermissionError:
        raise Pending(DENIED) from None
    except (OSError, ValueError):
        _pause_until = time.monotonic() + 45
        raise Pending(RETRY) from None
    finally:
        _busy.release()


def recover(root, path, before, targeted=False):
    try:
        _check_drive(root)
        if _busy.locked():
            raise Pending(BUSY)
        return workspace.bounded(lambda: _read(root, path, before, targeted), RECALL_SECONDS)
    except Pending:
        raise
    except (OSError, ValueError):
        raise Pending(RETRY) from None


def candidate(root, path, before):
    try:
        _, digest = recover(root, path, before, targeted=True)
    except Pending as error:
        note("candidate", "Classement en attente. Une copie possible reste à vérifier. " + str(error))
        raise
    note("candidate", "Copie possible récupérée. Comparaison du contenu avec la facture.")
    return digest


class Batch:
    def __init__(self):
        self.recovered = 0
        self.pending = 0
        self.manual = 0
        self.reason = ""
        self.items = []
        self.failed = 0

    def process(self, root, saved, found, errors):
        if not self.items:
            return
        note("start", f"Fichiers en ligne détectés · {len(self.items)}. Vérification automatique en cours.")
        deadline = time.monotonic() + 45
        # Do not turn a large, intentionally online-only library into a local mirror.
        large = len(self.items) > MAX_BATCH or sum(item[1].st_size for item in self.items) > MAX_BATCH_BYTES
        waits = []
        for path, before in self.items:
            relative = path.relative_to(root).as_posix()
            try:
                _check_drive(root)
                if large:
                    raise Pending(VOLUME)
                if time.monotonic() >= deadline:
                    raise Pending(RETRY)
                after, digest = recover(root, path, before)
            except Pending as error:
                cause = str(error)
                if cause in (DENIED, OTHER):
                    errors.append(relative + ": " + cause)
                    self.failed += 1
                else:
                    self.pending += 1
                    if cause in (VOLUME, LARGE, SPACE):
                        self.manual += 1
                    if not self.reason or cause in (SPACE, LARGE, VOLUME):
                        self.reason = cause
                    waits.append(relative + ": " + cause)
                continue
            found.setdefault(digest, []).append(relative)
            saved[relative] = [after.st_size, after.st_mtime_ns, after.st_ctime_ns, digest]
            self.recovered += 1
        errors.extend(waits)  # Keep actual read errors first when the UI truncates the list.

    def summary(self, errors, count):
        parts = []
        if not errors:
            parts.append(f"Archive vérifiée. Fichiers contrôlés · {count}.")
        if self.recovered:
            parts.append("1 fichier récupéré automatiquement." if self.recovered == 1
                         else f"{self.recovered} fichiers récupérés automatiquement.")
        if self.pending:
            parts.append(("1 fichier en attente. " if self.pending == 1
                          else f"{self.pending} fichiers en attente. ") + self.reason)
        other = len(errors) - self.pending
        if other:
            parts.append(f"Erreurs de lecture · {other}. Consultez le détail du contrôle.")
            if self.failed:
                parts.append("Vérifiez la disponibilité des fichiers et vos droits de lecture.")
            elif any(isinstance(x, str) and "timeout" in x.lower() for x in errors):
                parts.append("Vérifiez le réseau.")
        message = " ".join(parts)
        note("result", message)
        return message

def filing_failure(status, code, detail):
    # Backend detail may include filenames or invoice values. Log only known causes.
    cause = detail.get("code", "") if isinstance(detail, dict) else ""
    advice = {
        "archive_duplicate": "Ce document existe déjà. Vérifiez la copie avant de poursuivre.",
        "file_exists": "Ce nom est déjà utilisé. Choisissez un autre nom.",
        "archive_verification_incomplete": "Une copie possible reste à vérifier. Cliquez sur « Vérifier à nouveau ».",
        "workspace_invalid": "Dossier de travail inaccessible. Vérifiez la connexion à l’archive.",
        "permission_denied": "Accès refusé. Faites vérifier vos droits sur le dossier.",
        "network_error": RETRY,
        "timeout_10060": RETRY,
        "archive_unreadable": RETRY,
    }
    reason = advice.get(cause) if isinstance(cause, str) else None
    if not reason:
        reason = advice.get(code)
    if not reason and status == 422:
        reason = "Ouvrez la fiche et complétez les informations manquantes."
    if not reason and status == 423:
        reason = "Opération momentanément indisponible. Vérifiez l’état de DocPilot et du dossier."
    note("filing", "Classement en attente. " + (reason or "Vérifiez la fiche. Si le problème persiste, demandez de l’aide."))
