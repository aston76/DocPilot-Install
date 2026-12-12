"""Local outage indications. No log lines, credentials or server addresses leave this module."""
from datetime import datetime
from functools import lru_cache, wraps
from pathlib import Path, PureWindowsPath
import os
import time


def recent_failures(text, now):
    """A running client or a single transient error does not establish connectivity."""
    failures = set()
    for line in text.splitlines():
        if len(line) < 20:
            continue
        try:
            age = (now - datetime.fromisoformat(line[:19])).total_seconds()
        except ValueError:
            continue
        if not 0 <= age <= 120:
            continue
        if ("Failed to find connection for server" in line or
                "Failed to send/recv query user request" in line or
                "Failed to establish a new channel" in line):
            failures.add(line[:19])
    return len(failures) >= 2


@lru_cache(maxsize=1)
def outage(bucket):
    home = os.getenv("LOCALAPPDATA")
    if not home:
        return False
    try:
        with (Path(home) / "SynologyDrive" / "log" / "daemon.log").open("rb") as handle:
            handle.seek(max(0, os.fstat(handle.fileno()).st_size - 131072))
            return recent_failures(handle.read(131072).decode("utf-8", "replace"), datetime.now())
    except OSError:
        return False


def interrupted(root):
    return ("synologydrive" in PureWindowsPath(str(root).lower()).parts
            and outage(int(time.monotonic() // 5)))


def install(app):
    from fastapi import APIRouter, Depends, HTTPException, Request
    from app.api import documents as d

    def current_root():
        try:
            return (d._archive.catalogue() or {}).get("root", "")
        except (OSError, ValueError, HTTPException):
            return ""

    # Import and reanalysis both read this preference before automatic filing.
    # Never change the saved preference or affect extraction and duplicate checks.
    original = d._get_setting

    @wraps(original)
    def setting(session, key, *args, **kwargs):
        if key == "auto_classify_enabled" and interrupted(current_root()):
            return "false"
        return original(session, key, *args, **kwargs)

    d._get_setting = setting
    router = APIRouter(dependency_overrides_provider=app)

    @router.get("/api/v1/local-filing/status")
    def status(request: Request, document_id: int = None, session=Depends(d.get_session)):
        if not request.client or request.client.host not in ("127.0.0.1", "::1", "testclient"):
            raise HTTPException(403, "Accès local uniquement")
        if request.headers.get("sec-fetch-site") == "cross-site":
            raise HTTPException(403, "Origine refusée")
        if document_id is None:
            root = current_root()
        else:
            doc = session.get(d.Document, document_id)
            if doc is None:
                raise HTTPException(404, "Document introuvable")
            with d._company_context(session, doc):
                root = current_root()
        return {"interrupted": interrupted(root), "configured": bool(root)}

    app.router.routes[0:0] = router.routes
