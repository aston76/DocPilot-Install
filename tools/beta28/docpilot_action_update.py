"""Check the published desktop version at the time of a local user action."""
import asyncio
import json
import os
import re
import sys
import time
import uuid
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from urllib.request import HTTPRedirectHandler, Request as VersionRequest, build_opener

from fastapi import APIRouter, HTTPException, Request
from starlette.responses import JSONResponse

from docpilot_support import _local
from support_schema import VERSION

CHANNEL = "https://seo-web.ch/docpilot-support/version.php"
ACTION_PATH = "/api/v1/system/action-update"
SAFE_PATHS = {ACTION_PATH, "/api/v1/system/update", "/api/v1/system/quit", "/api/v1/health"}
TIMEOUT = 1.5
RETRY = 15
CHECK_LIMIT = TIMEOUT + 0.15


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def published():
    request = VersionRequest(CHANNEL, headers={"Accept": "application/json", "Cache-Control": "no-cache"})
    with build_opener(NoRedirect()).open(request, timeout=TIMEOUT) as response:
        raw = response.read(1025)
    if len(raw) > 1024:
        raise ValueError("Réponse de version invalide")
    info = json.loads(raw)
    if not isinstance(info, dict) or not isinstance(info.get("version"), str) or not VERSION.fullmatch(info["version"]):
        raise ValueError("Version publiée invalide")
    return info["version"], info.get("stale") is True


def marker():
    from app.core.config import get_settings
    return Path(get_settings().data_dir) / "required-version.json"


def hardware_busy():
    scanner = sys.modules.get("docpilot_scanner")
    lock, state = getattr(scanner, "_lock", None), getattr(scanner, "_state", None)
    if lock is not None and isinstance(state, dict):
        with lock:
            if state.get("running") or state.get("probing"):
                return True
    diagnostics = sys.modules.get("docpilot_diagnostics")
    lock, jobs = getattr(diagnostics, "_lock", None), getattr(diagnostics, "_jobs", None)
    if lock is not None and isinstance(jobs, dict):
        with lock:
            return any(isinstance(job, dict) and job.get("active") for job in jobs.values())
    return False


def write_atomic(path, value):
    temp = path.with_name("." + path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with temp.open("w", encoding="ascii") as handle:
            json.dump(value, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        with suppress(OSError):
            temp.unlink()


def scan_checkpoint(restore=False):
    scanner = sys.modules.get("docpilot_scanner")
    lock, state = getattr(scanner, "_lock", None), getattr(scanner, "_state", None)
    if lock is None or not isinstance(state, dict) or not callable(getattr(scanner, "data_dir", None)):
        return True
    try:
        with lock:
            if state.get("running") or state.get("probing"):
                return False
            folder = scanner.data_dir()
            checkpoint = folder / "update-preview.json"
            if restore:
                if state.get("session") or not checkpoint.is_file():
                    return True
                value = json.loads(checkpoint.read_text(encoding="ascii"))
            else:
                if not state.get("pages"):
                    return True
                value = {"session": state.get("session"), "pages": state.get("pages")}
            session, pages = value["session"], value["pages"]
            if (not isinstance(session, str) or not re.fullmatch("[a-f0-9]{32}", session)
                    or type(pages) is not int or not 1 <= pages <= 50):
                return False
            if not (folder / session / "facture.pdf").is_file():
                return False
            if restore:
                state.update(session=session, pages=pages, status="ready", preview_pending=False,
                             preview_version=state.get("preview_version", 0) + 1,
                             message="Les pages numérisées avant la mise à jour sont prêtes.")
                checkpoint.unlink(missing_ok=True)
            else:
                write_atomic(checkpoint, value)
            return True
    except (OSError, ValueError, KeyError, TypeError):
        return False


class Gate:
    def __init__(self, updater, begin=None, path=marker, lookup=published, busy=hardware_busy):
        self.updater = updater
        self.begin = begin or updater.begin
        self.path = path
        self.lookup = lookup
        self.busy = busy
        self.current = updater.VERSION
        self.latest = self.current
        self.active = 0
        self.offline = False
        self.loaded = False
        self.probe = None
        self.last_attempt = float("-inf")
        self.install_status = "waiting"
        self.loop = None
        self.closing = False

    def remember(self, version):
        if self.updater.version_key(version) <= self.updater.version_key(self.latest):
            return
        self.latest = version
        self.persist()

    def persist(self):
        try:
            write_atomic(self.path(), {"version": self.latest})
        except OSError:
            # The pending version still blocks actions in this process.
            pass

    def load(self):
        if self.loaded:
            return
        self.loaded = True
        try:
            path = self.path()
            version = json.loads(path.read_text(encoding="ascii"))["version"]
            if not isinstance(version, str) or not VERSION.fullmatch(version):
                return
            if self.updater.version_key(version) > self.updater.version_key(self.current):
                self.latest = version
            else:
                path.unlink(missing_ok=True)
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def required(self):
        return self.updater.version_key(self.latest) > self.updater.version_key(self.current)

    async def read_channel(self):
        try:
            version, stale = await asyncio.to_thread(self.lookup)
            self.remember(version)
            self.offline = stale
        except (OSError, ValueError, RecursionError, TimeoutError):
            self.offline = True

    async def check(self):
        self.load()
        if self.probe is None or self.probe.done():
            self.probe = asyncio.create_task(self.read_channel())
        try:
            await asyncio.wait_for(asyncio.shield(self.probe), timeout=CHECK_LIMIT)
        except asyncio.TimeoutError:
            self.offline = True
        self.update_if_safe()
        return self.view()

    def view(self):
        self.load()
        return {"required": self.required(), "current": self.current, "latest": self.latest,
                "status": self.install_status if self.required() else ("offline" if self.offline else "current")}

    def update_if_safe(self):
        if self.closing:
            return
        state = self.updater.update_status()
        official = state.get("latest")
        if isinstance(official, str) and VERSION.fullmatch(official):
            self.remember(official)
        if not self.required():
            return
        now = time.monotonic()
        if state.get("status") == "installing":
            self.install_status = "installing"
            return
        if self.active or self.busy():
            self.install_status = "waiting"
            return
        if state.get("status") == "checking" or now - self.last_attempt < RETRY:
            self.install_status = "retry" if state.get("status") == "error" else "starting"
            return
        if not scan_checkpoint():
            self.install_status = "waiting"
            return
        self.last_attempt = now
        try:
            state = self.begin(True)
            self.install_status = "installing" if state.get("status") == "installing" else "starting"
        except (RuntimeError, OSError):
            self.install_status = "retry"

    async def maintain(self):
        while True:
            self.update_if_safe()
            await asyncio.sleep(1)

    def route_existing_begin(self, install):
        # The historical lifespan and the manual installer use this same entry point.
        if not install:
            return self.begin(False)
        # Preserve the independent official GitHub check on startup/manual install.
        # It only discovers the version. This gate admits installation once work is safe.
        known = self.begin(False)
        loop = self.loop
        if loop and loop.is_running() and not self.closing:
            asyncio.run_coroutine_threadsafe(self.check(), loop)
        return known


def guarded(method, path):
    return (method in {"POST", "PUT", "PATCH", "DELETE"} and path.startswith("/api/v1/")
            and path not in SAFE_PATHS and not path.startswith("/api/v1/support/"))


class RequireCurrent:
    def __init__(self, app, gate):
        self.app, self.gate = app, gate

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not guarded(scope["method"], scope["path"]):
            return await self.app(scope, receive, send)
        if not _local(Request(scope)):
            return await JSONResponse({"detail": "Origine refusée"}, status_code=403)(scope, receive, send)
        state = await self.gate.check()
        if state["required"]:
            return await JSONResponse(state, status_code=423)(scope, receive, send)
        self.gate.active += 1
        try:
            await self.app(scope, receive, send)
        finally:
            self.gate.active -= 1
            self.gate.update_if_safe()


def install(app):
    if getattr(app.state, "docpilot_action_update", None) is not None:
        return
    import docpilot_update
    gate = Gate(docpilot_update)
    app.state.docpilot_action_update = gate
    router = APIRouter()

    @router.post(ACTION_PATH)
    async def action(request: Request):
        if not _local(request):
            raise HTTPException(403, "Origine refusée")
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise HTTPException(415, "Objet JSON requis")
        body = bytearray()
        async for part in request.stream():
            if len(body) + len(part) > 64:
                raise HTTPException(413, "Demande trop volumineuse")
            body.extend(part)
        try:
            if json.loads(body) != {}:
                raise ValueError
        except ValueError:
            raise HTTPException(422, "Action invalide")
        state = await gate.check()
        return JSONResponse(state, status_code=423 if state["required"] else 200, headers={"Cache-Control":"no-store"})

    app.router.routes[0:0] = router.routes
    app.add_middleware(RequireCurrent, gate=gate)
    original = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application):
        gate.loop = asyncio.get_running_loop()
        gate.closing = False
        gate.load()
        scan_checkpoint(restore=True)
        original_begin = docpilot_update.begin
        docpilot_update.begin = gate.route_existing_begin
        runner = asyncio.create_task(gate.maintain())
        try:
            async with original(application) as state:
                yield state
        finally:
            gate.closing = True
            docpilot_update.begin = original_begin
            runner.cancel()
            with suppress(asyncio.CancelledError):
                await runner
            if gate.probe and not gate.probe.done():
                gate.probe.cancel()
                with suppress(asyncio.CancelledError):
                    await gate.probe
            gate.loop = None
    app.router.lifespan_context = lifespan
