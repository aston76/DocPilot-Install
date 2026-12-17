"""Extend docpilot_archive_recovery with actionable Windows errors and fair retries."""
from collections import OrderedDict as _DriveOrder
from contextvars import ContextVar as _DriveContext


_drive_messages = {
    388: "Synology Drive ne peut pas joindre le NAS. Vérifiez le réseau et la connexion dans Synology Drive Client.",
    362: "Synology Drive est arrêté. Ouvrez Synology Drive Client et reprenez la synchronisation.",
    395: DENIED,
    426: "Synology Drive met trop de temps à répondre. Vérifiez la synchronisation ou rendez ce fichier disponible hors connexion.",
}
_drive_batch = _DriveContext("docpilot_drive_batch", default=None)
_drive_heads = _DriveOrder()
_drive_lock = threading.Lock()
_drive_recover = recover
_drive_original_check = _check_drive
_drive_process = Batch.process
_drive_summary = Batch.summary


def _check_drive(root):
    try:
        return _drive_original_check(root)
    except Pending as error:
        if (str(error) == RETRY and workspace._state.get('ready')
                and workspace._same_path(root, workspace._state.get('root'))
                and filing.interrupted(root)):
            raise Pending("Synology Drive signale une interruption. Vérifiez sa connexion au NAS. "
                          "DocPilot réessaiera automatiquement.") from None
        raise


def _drive_cause(error):
    # The Windows reader translates the raw exception with "from None".
    # Use only its numeric code, never the path, user or underlying error text.
    cause = error.__context__
    if not isinstance(cause, OSError):
        return None
    if isinstance(cause, TimeoutError):
        return 426
    return getattr(cause, "winerror", None) or cause.errno


def recover(root, path, before, targeted=False):
    # Targeted invoice checks retain their priority, timeout and independent
    # byte limit. A background retry must not consume their place in the queue.
    state = None if targeted else _drive_batch.get()
    if state is not None and time.monotonic() < _pause_until:
        # Batch.process already checked the selected Drive. Avoid starting
        # one probe thread per remaining file while Windows is cooling down.
        raise Pending(RETRY)
    try:
        result = _drive_recover(root, path, before, targeted)
    except Pending as error:
        code = _drive_cause(error)
        message = _drive_messages.get(code)
        if state is not None and isinstance(error.__context__, (OSError, ValueError)):
            state["last"] = path
            if message:
                state.setdefault("issue", message)
        if message:
            raise Pending(message) from None
        raise
    if state is not None:
        state["last"] = path
    return result


def _drive_process_batch(self, root, saved, found, errors):
    items = self.items
    if not items or len(items) > MAX_BATCH or sum(s.st_size for _, s in items) > MAX_BATCH_BYTES:
        return _drive_process(self, root, saved, found, errors)
    # Never remove or add candidates. Resume after the last file that actually
    # reached the reader. Preflight, offline, busy and pause-only retries must
    # not move this position. Keep only a few local roots in process memory.
    with _drive_lock:
        previous = _drive_heads.get(root)
    if previous:
        for index, (path, _) in enumerate(items):
            if path == previous:
                self.items = items[index + 1:] + items[:index + 1]
                break
    state = {}
    token = _drive_batch.set(state)
    try:
        _drive_process(self, root, saved, found, errors)
    finally:
        self.items = items
        _drive_batch.reset(token)
    self._drive_issue = state.get("issue")
    with _drive_lock:
        if not self.pending and not self.failed:
            _drive_heads.pop(root, None)
        elif "last" in state:
            _drive_heads[root] = state["last"]
            _drive_heads.move_to_end(root)
            if len(_drive_heads) > 8:
                _drive_heads.popitem(last=False)


def _drive_batch_summary(self, errors, count):
    message = _drive_summary(self, errors, count)
    if getattr(self, "_drive_issue", None) == DENIED and DENIED not in message:
        return message.replace("Vérifiez la disponibilité des fichiers et vos droits de lecture.", DENIED)
    return message


Batch.process = _drive_process_batch
Batch.summary = _drive_batch_summary
