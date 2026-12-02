"""Local, bounded incident history and asynchronous delivery of minimal reports."""
import asyncio
import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager, closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request as OutgoingRequest, build_opener

from fastapi import APIRouter, HTTPException, Request

from support_schema import REFERENCE, VERSION, valid_event, validate_report

LIMIT = 500
LOG = logging.getLogger("docpilot.support")
ROUTES = (
    (re.compile(r"/api/v1/documents/(upload|[0-9]+/reanalyze)"), "import"),
    (re.compile(r"/api/v1/documents/[0-9]+/(quick-filing|validate|reclassify)"), "filing"),
    (re.compile(r"/api/v1/(documents/[0-9]+/(archive-verification|sync)|workspace/(check|select)|storage/(browse|scan))"), "archive"),
    (re.compile(r"/api/v1/scanner(?:/(devices|pdf|preview|printers|escl))?"), "scan"),
)


def _folder():
    from app.core.config import get_settings
    return Path(get_settings().data_dir) / "support"


def _version():
    import docpilot_update
    value = docpilot_update.VERSION
    if not isinstance(value, str) or not VERSION.fullmatch(value):
        raise ValueError("Version DocPilot invalide")
    return value


def new_reference():
    # The all-zero reference is reserved for receiver self-tests.
    while True:
        suffix = uuid.uuid4().hex[:12].upper()
        if suffix != "000000000000":
            return "DP-" + suffix


def destination():
    value = os.environ.get("DOCPILOT_SUPPORT_URL")
    if value is None:
        try:
            from docpilot_support_destination import URL
            value = URL
        except ImportError:
            return ""
    try:
        parts = urlsplit(value)
        if (parts.scheme == "https" and parts.hostname and not parts.username and
                not parts.password and not parts.query and not parts.fragment):
            return value
    except (ValueError, TypeError):
        pass
    return ""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def send(url, report):
    request = OutgoingRequest(url, data=json.dumps(report).encode("ascii"),
                              headers={"Content-Type": "application/json"}, method="POST")
    with build_opener(_NoRedirect()).open(request, timeout=5) as response:
        if not 200 <= response.status < 300:
            return False
        payload = response.read(2049)
        if len(payload) > 2048:
            return False
        receipt = json.loads(payload)
        return (isinstance(receipt, dict) and receipt.get("reference") == report["reference"]
                and receipt.get("event_id") == report["event_id"])


class Journal:
    def __init__(self, folder=_folder, version=_version):
        self.folder = folder
        self.version = version
        self.wake = threading.Event()
        self.stop = threading.Event()

    @contextmanager
    def db(self):
        directory = self.folder()
        directory.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(directory / "incidents.sqlite3", timeout=1)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("CREATE TABLE IF NOT EXISTS cases("
                       "ref TEXT PRIMARY KEY, fingerprint TEXT UNIQUE, resolved INTEGER NOT NULL, "
                       "latest TEXT, delivered INTEGER NOT NULL DEFAULT 0)")
            db.execute("CREATE TABLE IF NOT EXISTS events("
                       "id INTEGER PRIMARY KEY, ref TEXT NOT NULL, payload TEXT NOT NULL, delivered INTEGER NOT NULL)")
            yield db

    def record(self, fields, resolve=None):
        if not valid_event(fields) or (fields["event"] == "support.retest") != bool(resolve):
            raise ValueError("Événement de diagnostic invalide")
        fingerprint = json.dumps({k: v for k, v in fields.items() if k not in {"count", "site", "line", "column"}}, sort_keys=True)
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if resolve:
                case = db.execute("SELECT * FROM cases WHERE ref=?", (resolve,)).fetchone()
                if case is None:
                    raise KeyError(resolve)
                ref = case["ref"]
                if case["resolved"]:
                    return {"reference": ref, "delivered": bool(case["delivered"])}
            else:
                case = db.execute("SELECT ref FROM cases WHERE fingerprint=?", (fingerprint,)).fetchone()
                ref = case["ref"] if case else new_reference()

            total = db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            if total >= LIMIT:
                # Keep unsent events until their receipts arrive.
                removed = db.execute("DELETE FROM events WHERE id=(SELECT MIN(id) FROM events WHERE delivered=1)")
                if not removed.rowcount:
                    raise BufferError("File de diagnostics pleine")
                db.execute("DELETE FROM cases WHERE resolved=1 AND ref NOT IN (SELECT ref FROM events)")
            if resolve:
                db.execute("UPDATE cases SET resolved=1,fingerprint=NULL WHERE ref=?", (ref,))
            elif not case:
                if db.execute("SELECT COUNT(*) FROM cases").fetchone()[0] >= LIMIT * 2:
                    raise BufferError("Historique des incidents plein")
                db.execute("INSERT INTO cases(ref,fingerprint,resolved) VALUES (?,?,0)", (ref, fingerprint))
            report = dict(schema=1, reference=ref, event_id=str(uuid.uuid4()), version=self.version(),
                          occurred_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **fields)
            if not validate_report(report):
                raise ValueError("Enveloppe de diagnostic invalide")
            payload = json.dumps(report, sort_keys=True)
            db.execute("INSERT INTO events(ref,payload,delivered) VALUES(?,?,0)", (ref, payload))
            db.execute("UPDATE cases SET latest=?, delivered=0 WHERE ref=?", (payload, ref))
        self.wake.set()
        return {"reference": ref, "delivered": False}

    def status(self, ref=None):
        with self.db() as db:
            if ref is None:
                row = db.execute("SELECT ref FROM events ORDER BY id DESC LIMIT 1").fetchone()
                ref = row["ref"] if row else None
            case = db.execute("SELECT resolved,latest,delivered FROM cases WHERE ref=?", (ref,)).fetchone()
            if ref and case is None:
                raise KeyError(ref)
            queued = db.execute("SELECT COUNT(*) FROM events WHERE delivered=0").fetchone()[0]
            payload = json.loads(case["latest"]) if case else {}
            return dict(reference=ref, resolved=bool(case and case["resolved"]),
                        delivered=bool(case and case["delivered"]), queued=queued,
                        configured=bool(destination()), event=payload.get("event"),
                        version=payload.get("version"), occurred_at=payload.get("occurred_at"))

    def deliver_one(self, url):
        with self.db() as db:
            row = db.execute("SELECT id,payload FROM events WHERE delivered=0 ORDER BY id LIMIT 1").fetchone()
        if row is None:
            return False
        report = json.loads(row["payload"])
        if not validate_report(report) or not send(url, report):
            raise OSError("Accusé de réception non confirmé")
        with self.db() as db:
            db.execute("UPDATE events SET delivered=1 WHERE id=? AND payload=?", (row["id"], row["payload"]))
            db.execute("UPDATE cases SET delivered=1 WHERE ref=? AND latest=?", (report["reference"], row["payload"]))
        return True

    def run(self):
        backoff = 2
        while not self.stop.is_set():
            self.wake.clear()
            try:
                url = destination()
                if url and self.deliver_one(url):
                    backoff = 2
                    continue
            except Exception:
                # Network problems, invalid receipts and local locks must never affect an invoice.
                self.stop.wait(backoff)
                backoff = min(300, backoff * 2)
                continue
            self.wake.wait(30)


def _local(request):
    if not request.client or request.client.host not in {"127.0.0.1", "::1", "testclient"}:
        return False
    try:
        if request.url.hostname not in {"127.0.0.1", "::1", "localhost", "testserver"}:
            return False
        if request.headers.get("sec-fetch-site") == "cross-site":
            return False
        origin = request.headers.get("origin")
        if not origin:
            return True
        return origin == str(request.base_url).rstrip("/")
    except ValueError:
        return False


def _require_local(request):
    if not _local(request):
        raise HTTPException(403, "Accès local uniquement")


async def _body(request):
    _require_local(request)
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "Objet JSON requis")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 1500:
            raise HTTPException(413, "Rapport trop volumineux")
        data.extend(chunk)
    try:
        value = json.loads(data)
    except (ValueError, RecursionError):
        raise HTTPException(422, "Événement non reconnu")
    return value


def _stage(path):
    return next((stage for pattern, stage in ROUTES if pattern.fullmatch(path)), None)


_ERROR_CODES = (
    ("0x80210005", "wia_offline"),
    ("0x8021000a", "wia_communication"), ("0x80210006", "wia_busy"),
    ("0x8021000d", "wia_busy"), ("0x80210007", "wia_warmup"),
    ("0x80210003", "wia_empty"), ("scanneradfempty", "wia_empty"),
    ("0x80210002", "wia_jam"), ("0x80210016", "wia_cover"),
    ("0x80210017", "wia_lamp"), ("0x80210064", "wia_driver"),
    ("database is locked", "sqlite_busy"), ("database table is locked", "sqlite_busy"),
    ("permission denied", "permission_denied"), ("access is denied", "permission_denied"),
    ("accès refusé", "permission_denied"), ("copie possible", "archive_unreadable"),
)


def classify(message, default_code):
    text = message[:3072].lower() if isinstance(message, str) else ""
    if text == "10060" or re.search(r"\b(?:winerror|wsaetimedout|erreur windows)[\s:=]*10060\b", text):
        return "timeout_10060"
    return next((code for marker, code in _ERROR_CODES if marker in text), default_code)


def exception_fields(error):
    extra = {"code": "internal_error"}
    for _ in range(6):
        if error is None:
            break
        if getattr(error, "winerror", None) == 10060:
            extra["code"] = "timeout_10060"
        elif isinstance(error, sqlite3.Error):
            extra["code"] = classify(str(error), "sqlite_error")
        elif isinstance(error, PermissionError):
            extra["code"] = "permission_denied"
        else:
            extra["code"] = classify(str(error), extra["code"])
        tb = error.__traceback__
        while tb is not None:
            module = tb.tb_frame.f_globals.get("__name__", "")
            if module != __name__ and module.startswith(("app.", "docpilot_")):
                point = f"{module}:{tb.tb_frame.f_code.co_name}:{tb.tb_lineno}"
                extra["site"] = hashlib.sha256(point.encode()).hexdigest()[:12]
            tb = tb.tb_next
        error = error.__cause__ or error.__context__
    return extra


class TrackOperations:
    """Observe known failures without touching request data or changing response streaming."""
    def __init__(self, app, journal):
        self.app = app
        self.journal = journal
        self.last_poll = OrderedDict()

    async def record(self, fields):
        try:
            return await asyncio.to_thread(self.journal.record, fields)
        except Exception:
            LOG.warning("Enregistrement du diagnostic local indisponible")

    async def __call__(self, scope, receive, send_response):
        path = scope.get("path", "")
        stage = _stage(path)
        if scope["type"] != "http" or not stage or not _local(Request(scope)):
            return await self.app(scope, receive, send_response)
        poll = scope["method"] == "GET" and (
            path == "/api/v1/scanner" or path.endswith("/archive-verification"))
        base = {"event": "api.error", "stage": stage, "status": "failed", "source": "backend"}
        async def diagnose(status, payload):
            code = None
            if 400 <= status <= 599:
                code = classify(payload.get("detail"), "http_error")
            elif stage == "scan" and (payload.get("status") in ("error", "empty") or payload.get("available") is False):
                code = classify(payload.get("message"), "device_unavailable")
            elif stage == "archive" and payload.get("phase") in ("error", "blocked", "partial"):
                code = classify(payload.get("message"), "archive_incomplete")
            old = self.last_poll.pop(path, None) if poll else None
            if not code:
                return None
            if old and old[:2] == (code, status):
                result = old[2]
            else:
                result = await self.record(dict(base, code=code, http_status=status))
            if poll and result:
                self.last_poll[path] = (code, status, result)
                if len(self.last_poll) > 128:
                    self.last_poll.popitem(last=False)
            return result

        start = None
        buffered = bytearray()

        async def headers(message, result):
            if result:
                message = dict(message, headers=[*message.get("headers", []),
                               (b"x-docpilot-support-reference", result["reference"].encode("ascii"))])
            await send_response(message)

        async def observe(message):
            nonlocal start
            if message["type"] == "http.response.start":
                status = message["status"]
                response_headers = dict(message.get("headers", []))
                length = response_headers.get(b"content-length", b"")
                inspectable = (length.isdigit() and len(length) <= 5 and int(length) <= 32768
                               and response_headers.get(b"content-type", b"").startswith(b"application/json"))
                if inspectable and (status >= 400 or poll or path == "/api/v1/scanner"):
                    start = message
                    return
                await headers(message, await diagnose(status, {}))
            elif start is not None and message["type"] == "http.response.body":
                chunk = message.get("body", b"")
                if len(buffered) + len(chunk) > 32768:
                    await headers(start, await diagnose(start["status"], {}))
                    start = None
                    if buffered:
                        await send_response({"type":"http.response.body", "body":bytes(buffered), "more_body":True})
                    await send_response(message)
                    return
                buffered.extend(chunk)
                if message.get("more_body", False):
                    return
                try:
                    parsed = json.loads(buffered)
                except (ValueError, RecursionError):
                    parsed = None
                result = await diagnose(start["status"], parsed if isinstance(parsed, dict) else {})
                await headers(start, result)
                start = None
                await send_response(dict(message, body=bytes(buffered)))
            else:
                await send_response(message)

        try:
            await self.app(scope, receive, observe)
        except Exception as error:
            await self.record(dict(base, http_status=500, **exception_fields(error)))
            raise


def install(app):
    if getattr(app.state, "docpilot_support", None) is not None:
        return
    journal = Journal()
    app.state.docpilot_support = journal
    router = APIRouter()

    async def save(fields, ref=None):
        try:
            return await asyncio.to_thread(journal.record, fields, ref)
        except KeyError:
            raise HTTPException(404, "Référence inconnue")
        except (OSError, sqlite3.Error, BufferError):
            raise HTTPException(503, "Journal de diagnostic indisponible")

    @router.post("/api/v1/support/events")
    async def event(request: Request):
        value = await _body(request)
        if not valid_event(value) or value["event"] in {"api.error", "support.retest"}:
            raise HTTPException(422, "Événement non reconnu")
        return await save(value)

    @router.post("/api/v1/support/resolve")
    async def resolve(request: Request):
        value = await _body(request)
        if (not isinstance(value, dict) or value.keys() != {"reference"}
                or not isinstance(value["reference"], str) or not REFERENCE.fullmatch(value["reference"])):
            raise HTTPException(422, "Référence invalide")
        return await save({"event": "support.retest", "stage": "support", "status": "resolved",
                           "source": "manual", "code": "user_confirmed"}, value["reference"])

    @router.get("/api/v1/support/status")
    async def status(request: Request, reference: str = None):
        _require_local(request)
        if reference is not None and not REFERENCE.fullmatch(reference):
            raise HTTPException(422, "Référence invalide")
        try:
            return await asyncio.to_thread(journal.status, reference)
        except KeyError:
            raise HTTPException(404, "Référence inconnue")
        except (OSError, sqlite3.Error):
            raise HTTPException(503, "Journal de diagnostic indisponible")

    app.add_middleware(TrackOperations, journal=journal)

    original = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application):
        async with original(application) as state:
            journal.stop.clear()
            worker = threading.Thread(target=journal.run, daemon=True, name="docpilot-support")
            worker.start()
            try:
                yield state
            finally:
                journal.stop.set()
                journal.wake.set()
                await asyncio.to_thread(worker.join, 6)

    app.router.lifespan_context = lifespan
    app.router.routes[0:0] = router.routes
