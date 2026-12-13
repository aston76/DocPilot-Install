"""Windows archive routing, compiled with the existing workspace manager."""
import hashlib
import uuid
from ipaddress import IPv4Address
from pathlib import PureWindowsPath

DRIVE_COMPANY = "ViniWine Sàrl"
DRIVE_HOST = "ViniServeur"
_active_operations = 0
_mapping_lock = threading.Lock()
_mapping_stamp = 0
_mapping_roots = ()
_verified_mapping = None


def _shared_indexes(root):
    folder = Path(root) / "DocPilot-Partage" / "v1"
    if not folder.is_dir() or not folder.resolve().is_relative_to(Path(root).resolve()):
        return {}
    result = {}
    remaining = 64 * 1024 * 1024
    for path in sorted(folder.glob("*.json"))[:128]:
        try:
            if str(uuid.UUID(path.stem)) != path.stem or path.is_symlink():
                continue
            if path.stat().st_size > min(remaining, 32 * 1024 * 1024):
                continue
            content = path.read_bytes()
            remaining -= len(content)
            data = json.loads(content)
            if isinstance(data, dict) and isinstance(data.get("files"), dict) and data["files"]:
                result[path.name] = hashlib.sha256(content).digest()
        except (OSError, ValueError):
            continue
    return result


def _paired_mapping(paths, local):
    # The same per-device UUID and byte-identical populated index are required.
    matches = []
    for path in paths:
        if not local:
            break
        try:
            remote = bounded(lambda path=path: _shared_indexes(path), 2)
        except (OSError, ValueError):
            continue
        if any(remote.get(name) == digest for name, digest in local.items()):
            matches.append(path)
    if len(matches) == 1:
        return matches[0]
    return None


def _drive_archive():
    return Path.home() / "SynologyDrive" / DRIVE_COMPANY / LEAF


def _same_path(left, right):
    return bool(left and right and PureWindowsPath(left) == PureWindowsPath(right))


def _company_archive(path):
    parts = PureWindowsPath(path).parts
    return len(parts) >= 3 and key(parts[-1]) == key(LEAF) and parts[-2].casefold() == DRIVE_COMPANY.casefold()


def _network_archive(path):
    value = PureWindowsPath(path)
    if not value.drive.startswith("\\\\") or not _company_archive(path) or ".." in value.parts:
        return False
    host = value.drive.split("\\")[2]
    if host.casefold() == DRIVE_HOST.casefold():
        return True
    try:
        ip = IPv4Address(host)
        return ip.is_private and not (ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified)
    except ValueError:
        return False


def _refresh_mappings():
    """Use only existing Windows mappings. Never enumerate unconfigured servers."""
    global _mapping_roots, _mapping_stamp, _verified_mapping
    try:
        bases = [base for base in search_roots() if PureWindowsPath(base).drive.startswith("\\\\")]
        matches = set()
        for base in bases:
            for scope in (base, base / "Commun"):
                for candidate in (scope, scope / LEAF, scope / DRIVE_COMPANY / LEAF):
                    if _network_archive(candidate) and identity(candidate, DRIVE_COMPANY):
                        matches.add(str(candidate))
        _mapping_roots = tuple(sorted(matches))
        _verified_mapping = _paired_mapping(_mapping_roots, _shared_indexes(_drive_archive()))
    except (OSError, ValueError):
        _mapping_roots = ()
        _verified_mapping = None
    finally:
        _mapping_stamp = time.monotonic()
        _mapping_lock.release()


def _mapped_choices():
    if os.name == "nt" and (not _mapping_stamp or time.monotonic() - _mapping_stamp > 60):
        if _mapping_lock.acquire(False):
            threading.Thread(target=_refresh_mappings, daemon=True, name="workspace-mappings").start()
    return [{"root": path, "company": "Associer ce partage à ViniServeur"} for path in _mapping_roots]


def _route(session, d, catalogue):
    """Select one root before a transaction. Never retry a write on a second root."""
    from docpilot_local_filing import interrupted
    current = catalogue["root"]
    company = catalogue["company"]
    local_root = str(_drive_archive())
    preferred = catalogue.get("synology_smb")
    if _network_archive(current):
        preferred = current
    if not isinstance(preferred, str) or not _network_archive(preferred):
        preferred = None
    choices = [] if preferred else _mapped_choices()
    if not preferred and _verified_mapping and _verified_mapping in _mapping_roots:
        preferred = _verified_mapping
        choices = []
    if preferred and identity(preferred, company):
        selected, mode = preferred, "Réseau direct"
    elif identity(local_root, company) and not interrupted(local_root):
        selected, mode = local_root, "Synology Drive · synchronisation à vérifier dans Drive Client"
    else:
        _state.update(state="missing", ready=False, root=None, company=company, choices=choices,
                      synology=True, mode="Indisponible",
                      message="Partage inaccessible et Synology Drive indisponible. Gardez la facture en attente.")
        return dict(_state)
    if not (_state.get("ready") and _same_path(_state.get("root"), selected)
            and _same_path(current, selected)):
        record = dict(catalogue, synology_smb=preferred)
        apply_root(session, d, selected, company, record)
    _state.update(mode=mode, synology=True, message=mode + " · " + str(selected), choices=choices)
    return dict(_state)


_standard_check = check


def check(session, d, roots=None, force=False):
    global _checked
    with _lock:
        if _active_operations:
            return dict(_state)
        catalogue = read_catalogue() or {}
        current = catalogue.get("root") or ""
        if (key(catalogue.get("company", "")) == key(DRIVE_COMPANY)
                and (_same_path(current, _drive_archive()) or _network_archive(current))):
            if force or time.monotonic() - _checked >= 10:
                _checked = time.monotonic()
                return _route(session, d, catalogue)
            return dict(_state)
        _state.pop("synology", None)
        _state.pop("mode", None)
        return _standard_check(session, d, roots, force)


def _begin_operation(d):
    global _active_operations
    from app.core.db import get_session
    with _lock:
        if not _active_operations and _state.get("synology"):
            sessions = get_session()
            try:
                session = next(sessions)
                catalogue = read_catalogue()
                if not catalogue or key(catalogue.get("company", "")) != key(DRIVE_COMPANY):
                    return False
                _route(session, d, catalogue)
            except (OSError, ValueError, KeyError, TypeError):
                return False
            finally:
                sessions.close()
        if not _state.get("ready") or not identity(_state["root"], _state.get("company")):
            return False
        _active_operations += 1
        return True


def _end_operation():
    global _active_operations
    with _lock:
        _active_operations -= 1
