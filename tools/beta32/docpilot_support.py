"""Local, bounded incident history and asynchronous delivery of minimal reports."""
import asyncio
import base64
import binascii
import hashlib
import io
import json
import logging
import os
import re
import sqlite3
import struct
import threading
import time
import unicodedata
import uuid
import zlib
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


ROUTE_FAMILIES = {
    "archive": "archive", "workspace": "archive", "storage": "archive", "sync": "archive",
    "catalogue-directory": "archive", "scanner": "scan", "printers": "scan", "pc-inbox": "import",
    "documents": "filing", "audit": "interface", "chatgpt": "interface", "creditors": "interface",
    "legal-entities": "interface", "processing": "interface", "settings": "interface",
    "stats": "interface", "system": "interface",
}
ACTION_NAMES = {"upload","reanalyze","quick-filing","validate","reclassify","reject","pdf","original",
                "escl","select","check","scan","refresh","remove","browse","archive-verification","sha256",
                "diagnostics","sync","update","quit","devices","preview","file"}
RECEIPT_LIMIT = 10000
ACTIVITY_LIMIT = 250


def valid_id(value):
    if not isinstance(value, str) or len(value) != 36:
        return False
    try:
        parsed = uuid.UUID(value)
        return parsed.version == 4 and str(parsed) == value
    except ValueError:
        return False


def category(fields):
    code, event = fields.get("code"), fields.get("event")
    if code in {"timeout_10060", "network_error"}:
        return "network"
    if (event=="support.manual" and fields.get("source")=="browser" and code=="user_report"
            and fields.get("stage")=="filing" and fields.get("status")=="blocked"):
        return "document"
    if event in {"import.pdf_link", "import.empty_drop"}:
        return "document"
    if fields.get("stage") == "import" and fields.get("http_status") in {413,415}:
        return "document"
    if event == "ui.error" and (fields.get("line") or fields.get("site")):
        return "software"
    return "unknown"


class WrongOccurrence(Exception):
    """The same idempotency key was reused with different evidence."""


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


# These are the opaque product colors of the schematic renderer, never screen-capture colors.
SCREEN_PALETTE = frozenset(bytes.fromhex(c) for c in
    ("F4F6F7","FFFFFF","D5DCE0","B8C4CA","687980","263540","29444F","457987","E2ECEE",
     "75424B","F4E2E3","354F5C"))
SCREEN_LIMIT = 64
SCREEN_BYTES = 65536
SCREEN_SIZE = (800, 500)
SCREEN_PINS = {(0,0):"29444F",(799,25):"29444F",(0,26):"F4F6F7",
               (0,480):"B8C4CA",(799,499):"E2ECEE"}


def clean_png(encoded):
    from PIL import Image
    if not isinstance(encoded,str) or len(encoded)>4*((SCREEN_BYTES+2)//3):
        raise ValueError("Image invalide")
    try:
        raw = base64.b64decode(encoded, validate=True)
        if len(raw)>SCREEN_BYTES or not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("PNG requis")
        cursor, kinds = 8, []
        while cursor < len(raw):
            if cursor+12>len(raw):
                raise ValueError("PNG tronqué")
            size = struct.unpack_from(">I",raw,cursor)[0]
            kind = raw[cursor+4:cursor+8]
            end = cursor+12+size
            if end>len(raw) or len(kinds)>=200 or kind not in {
                b"IHDR",b"IDAT",b"IEND",b"sRGB",b"gAMA",b"cHRM",b"pHYs"}:
                raise ValueError("Structure PNG incorrecte")
            if zlib.crc32(raw[cursor+4:end-4]) != struct.unpack_from(">I",raw,end-4)[0]:
                raise ValueError("PNG altéré")
            if kind==b"IHDR":
                if cursor!=8 or size!=13:
                    raise ValueError("En-tête PNG incorrect")
                width,height,depth,color,compression,filter_kind,interlace=struct.unpack_from(">IIBBBBB",raw,cursor+8)
                if ((width,height)!=SCREEN_SIZE or depth!=8 or color not in (2,6)
                        or compression or filter_kind or interlace):
                    raise ValueError("Vue de diagnostic non reconnue")
            if kind==b"IEND" and (size!=0 or end!=len(raw)):
                raise ValueError("Fin de PNG incorrecte")
            kinds.append(kind)
            cursor=end
        if not kinds or kinds[0]!=b"IHDR" or kinds[-1]!=b"IEND" or b"IDAT" not in kinds:
            raise ValueError("Vue de diagnostic incomplète")
        with Image.open(io.BytesIO(raw)) as image:
            image.load()
            colors=image.getcolors(maxcolors=len(SCREEN_PALETTE))
            if not colors or any(bytes(pixel[:3]) not in SCREEN_PALETTE or
                                 (len(pixel)==4 and pixel[3]!=255) for count,pixel in colors):
                raise ValueError("Seules les vues schématiques DocPilot sont acceptées")
            if any(bytes(image.getpixel(point)[:3])!=bytes.fromhex(rgb) for point,rgb in SCREEN_PINS.items()):
                raise ValueError("Gabarit de diagnostic absent")
            clean=Image.frombytes("RGB",SCREEN_SIZE,image.convert("RGB").tobytes())
        output=io.BytesIO()
        clean.save(output,format="PNG",optimize=True)
        if output.tell()>SCREEN_BYTES:
            raise ValueError("Image trop grande")
        return base64.b64encode(output.getvalue()).decode("ascii")
    except (OSError,binascii.Error,struct.error,zlib.error,SyntaxError) as error:
        raise ValueError("Vue de diagnostic non reconnue") from error


def clean_frames(frames):
    if not isinstance(frames,list) or not 1<=len(frames)<=3:
        raise ValueError("Une à trois vues sont requises")
    safe=[]
    for frame in frames:
        if (not isinstance(frame,dict) or frame.keys()!={"age_ms","image"}
                or type(frame["age_ms"]) is not int or not 0<=frame["age_ms"]<=120000):
            raise ValueError("Vue de diagnostic invalide")
        safe.append({"age_ms":frame["age_ms"],"image":clean_png(frame["image"])})
    return safe


def screen_destination():
    events_url=destination()
    if not events_url:
        return ""
    parts=urlsplit(events_url)
    return parts._replace(path=parts.path.rsplit("/",1)[0]+"/screens.php").geturl()


def send_screens(url, report):
    request=OutgoingRequest(url,data=json.dumps(report,separators=(",",":")).encode("ascii"),
                            headers={"Content-Type":"application/json"},method="POST")
    with build_opener(_NoRedirect()).open(request,timeout=5) as response:
        if not 200<=response.status<300:
            return False
        body=response.read(2049)
        if len(body)>2048:
            return False
        receipt=json.loads(body)
        return (isinstance(receipt,dict) and receipt.get("stored") is True
                and receipt.get("reference")==report["reference"] and receipt.get("event_id")==report["event_id"])


class Journal:
    def __init__(self, folder=_folder, version=_version):
        self.folder = folder
        self.version = version
        self.wake = threading.Event()
        self.screen_wake = threading.Event()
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
            db.execute("CREATE TABLE IF NOT EXISTS receipts("
                       "uid TEXT PRIMARY KEY, ref TEXT NOT NULL, payload TEXT NOT NULL, delivered INTEGER NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS screen_queue("
                       "uid TEXT PRIMARY KEY, ref TEXT NOT NULL, digest TEXT NOT NULL, "
                       "frames TEXT, ready INTEGER NOT NULL, delivered INTEGER NOT NULL DEFAULT 0, "
                       "attempts INTEGER NOT NULL DEFAULT 0, retry_at INTEGER NOT NULL DEFAULT 0)")
            db.execute("CREATE TABLE IF NOT EXISTS schema_meta(name TEXT PRIMARY KEY)")
            db.execute("CREATE TABLE IF NOT EXISTS activity("
                       "id INTEGER PRIMARY KEY, at TEXT NOT NULL, operation TEXT NOT NULL, method TEXT NOT NULL, "
                       "http_status INTEGER NOT NULL, failed INTEGER NOT NULL)")
            if not db.execute("SELECT 1 FROM schema_meta WHERE name='legacy_receipts'").fetchone():
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    for row in db.execute("SELECT payload,delivered FROM events"):
                        value = json.loads(row["payload"])
                        if validate_report(value):
                            db.execute("INSERT OR IGNORE INTO receipts VALUES(?,?,?,?)",
                                       (value["event_id"],value["reference"],row["payload"],row["delivered"]))
                    db.execute("INSERT OR IGNORE INTO schema_meta VALUES('legacy_receipts')")
            yield db

    def record(self, fields, resolve=None, uid=None):
        if not valid_event(fields) or (fields["event"] == "support.retest") != bool(resolve):
            raise ValueError("Événement de diagnostic invalide")
        if uid is not None and not valid_id(uid):
            raise ValueError("Identifiant de diagnostic invalide")
        fingerprint = json.dumps({k: v for k, v in fields.items() if k not in {"count", "site", "line", "column"}}, sort_keys=True)
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if uid:
                previous = db.execute("SELECT * FROM receipts WHERE uid=?", (uid,)).fetchone()
                if previous:
                    existing = json.loads(previous["payload"])
                    evidence = {k:v for k,v in existing.items()
                                if k not in {"schema","reference","event_id","version","occurred_at"}}
                    if evidence != fields or (resolve and resolve != previous["ref"]):
                        raise WrongOccurrence
                    return {"reference":previous["ref"], "event_id":uid, "delivered":bool(previous["delivered"])}
            if resolve:
                case = db.execute("SELECT * FROM cases WHERE ref=?", (resolve,)).fetchone()
                if case is None:
                    raise KeyError(resolve)
                ref = case["ref"]
                if case["resolved"]:
                    return {"reference":ref, "event_id":json.loads(case["latest"])["event_id"], "delivered":bool(case["delivered"])}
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
            report = dict(schema=1, reference=ref, event_id=uid or str(uuid.uuid4()), version=self.version(),
                          occurred_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **fields)
            if not validate_report(report):
                raise ValueError("Enveloppe de diagnostic invalide")
            payload = json.dumps(report, sort_keys=True)
            db.execute("INSERT INTO events(ref,payload,delivered) VALUES(?,?,0)", (ref, payload))
            db.execute("INSERT INTO receipts VALUES(?,?,?,0)", (report["event_id"],ref,payload))
            db.execute("DELETE FROM receipts WHERE rowid IN (SELECT rowid FROM receipts WHERE delivered=1 "
                       "ORDER BY rowid LIMIT (SELECT MAX(COUNT(*)-?,0) FROM receipts))", (RECEIPT_LIMIT,))
            db.execute("UPDATE cases SET latest=?, delivered=0 WHERE ref=?", (payload, ref))
        self.wake.set()
        return {"reference":ref, "event_id":report["event_id"], "delivered":False}

    def status(self, ref=None, uid=None):
        with self.db() as db:
            receipt = None
            if uid:
                receipt = db.execute("SELECT * FROM receipts WHERE uid=?", (uid,)).fetchone()
                if not receipt or (ref and receipt["ref"] != ref):
                    raise KeyError(uid)
                ref = receipt["ref"]
            if ref is None:
                row = db.execute("SELECT ref FROM events ORDER BY id DESC LIMIT 1").fetchone()
                ref = row["ref"] if row else None
            case = db.execute("SELECT resolved,latest,delivered FROM cases WHERE ref=?", (ref,)).fetchone()
            if ref and not case and not receipt:
                raise KeyError(ref)
            queued = db.execute("SELECT COUNT(*) FROM events WHERE delivered=0").fetchone()[0]
            payload = json.loads(receipt["payload"] if receipt else case["latest"]) if (receipt or case) else {}
            return dict(reference=ref, event_id=payload.get("event_id"), resolved=bool(not case or case["resolved"]) if ref else False,
                        delivered=bool((receipt or case)["delivered"]) if (receipt or case) else False, queued=queued,
                        configured=bool(destination()), event=payload.get("event"), stage=payload.get("stage"),
                        code=payload.get("code"), http_status=payload.get("http_status"), category=category(payload),
                        version=payload.get("version"), occurred_at=payload.get("occurred_at"))

    def action(self, operation, method, http_status, failed):
        with self.db() as db:
            db.execute("INSERT INTO activity(at,operation,method,http_status,failed) VALUES(?,?,?,?,?)",
                       (datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), operation, method,
                        http_status, int(failed)))
            db.execute("DELETE FROM activity WHERE id <= (SELECT MAX(id)-? FROM activity)", (ACTIVITY_LIMIT,))

    def actions(self):
        with self.db() as db:
            return [dict(row) for row in db.execute("SELECT at,operation,method,http_status,failed "
                                                    "FROM activity ORDER BY id DESC LIMIT 50")]

    def deliver_one(self, url):
        with self.db() as db:
            row = db.execute("SELECT id,payload FROM events WHERE delivered=0 ORDER BY id LIMIT 1").fetchone()
        if row is None:
            return False
        report = json.loads(row["payload"])
        if not validate_report(report) or not send(url, report):
            raise OSError("Accusé de réception non confirmé")
        with self.db() as db:
            db.execute("UPDATE screen_queue SET ready=1 WHERE uid=?", (report["event_id"],))
            db.execute("UPDATE receipts SET delivered=1 WHERE uid=?", (report["event_id"],))
            db.execute("UPDATE events SET delivered=1 WHERE id=? AND payload=?", (row["id"], row["payload"]))
            db.execute("UPDATE cases SET delivered=1 WHERE ref=? AND latest=?", (report["reference"], row["payload"]))
        self.screen_wake.set()
        return True

    def store_screens(self, uid, frames):
        with self.db() as db:
            if not db.execute("SELECT 1 FROM receipts WHERE uid=? UNION ALL SELECT 1 FROM screen_queue WHERE uid=? LIMIT 1",
                              (uid,uid)).fetchone():
                raise KeyError(uid)
        frames=clean_frames(frames)
        raw=json.dumps(frames,sort_keys=True,separators=(",",":"))
        digest=hashlib.sha256(raw.encode("ascii")).hexdigest()
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT digest,delivered FROM screen_queue WHERE uid=?",(uid,)).fetchone()
            if row:
                if row["digest"]!=digest:
                    raise WrongOccurrence
                return {"event_id":uid,"stored":True,"delivered":bool(row["delivered"])}
            event=db.execute("SELECT ref,delivered FROM receipts WHERE uid=?",(uid,)).fetchone()
            if event is None:
                raise KeyError(uid)
            if db.execute("SELECT COUNT(*) FROM screen_queue WHERE delivered=0").fetchone()[0]>=SCREEN_LIMIT:
                raise BufferError("File des vues de diagnostic pleine")
            db.execute("INSERT INTO screen_queue(uid,ref,digest,frames,ready) VALUES(?,?,?,?,?)",
                       (uid,event["ref"],digest,raw,event["delivered"]))
            db.execute("DELETE FROM screen_queue WHERE rowid IN (SELECT rowid FROM screen_queue WHERE delivered=1 "
                       "ORDER BY rowid LIMIT (SELECT MAX(COUNT(*)-?,0) FROM screen_queue))",(RECEIPT_LIMIT,))
        self.screen_wake.set()
        return {"event_id":uid,"stored":True,"delivered":False}

    def deliver_screen_one(self,url):
        with self.db() as db:
            row=db.execute("SELECT uid,ref,digest,frames,attempts FROM screen_queue WHERE ready=1 AND delivered=0 "
                           "AND retry_at<=? ORDER BY rowid LIMIT 1",(int(time.time()),)).fetchone()
        if row is None:
            return False
        report={"reference":row["ref"],"event_id":row["uid"],"frames":json.loads(row["frames"])}
        try:
            if not send_screens(url,report):
                raise OSError("Réception des vues non confirmée")
        except Exception:
            # Retry this occurrence independently; a rejected attachment must not block the following ones.
            delay=min(300,2**min(row["attempts"]+1,9))
            with self.db() as db:
                db.execute("UPDATE screen_queue SET attempts=attempts+1,retry_at=? WHERE uid=? AND delivered=0",
                           (int(time.time())+delay,row["uid"]))
            raise
        with self.db() as db:
            db.execute("UPDATE screen_queue SET delivered=1,frames=NULL WHERE uid=? AND digest=?",
                       (row["uid"],row["digest"]))
        return True

    def run_screens(self):
        # Images have an independent transport and backoff. A slow upload cannot delay event delivery.
        while not self.stop.is_set():
            self.screen_wake.clear()
            try:
                url=screen_destination()
                if url and self.deliver_screen_one(url):
                    continue
            except Exception:
                self.stop.wait(1)
                continue
            self.screen_wake.wait(30)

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


async def _body(request, limit=1500):
    _require_local(request)
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "Objet JSON requis")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > limit:
            raise HTTPException(413, "Rapport trop volumineux")
        data.extend(chunk)
    try:
        value = json.loads(data)
    except (ValueError, RecursionError):
        raise HTTPException(422, "Événement non reconnu")
    return value


def _stage(path):
    if not path.startswith("/api/v1/") or path == "/api/v1/system/action-update":
        return None
    return next((stage for pattern, stage in ROUTES if pattern.fullmatch(path)), ROUTE_FAMILIES.get(path.split("/")[3]))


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



_ARCHIVE_WINERROR = {
    53: ("network_error", 2), 64: ("network_error", 2),
    67: ("network_error", 2), 1231: ("network_error", 2),
    5: ("permission_denied", 4), 65: ("permission_denied", 4),
    86: ("permission_denied", 4), 1326: ("permission_denied", 4),
    121: ("timeout_10060", 16), 10060: ("timeout_10060", 16),
}
_WINERROR_PREFIX = re.compile(r"^\[winerror ([0-9]{1,6})\](?:\s|$)")


def exception_fields(error, stage="archive"):
    extra = {"code": "internal_error"}
    for _ in range(6):
        if error is None:
            break
        winerror = getattr(error, "winerror", None)
        if winerror == 10060:
            extra["code"] = "timeout_10060"
        elif stage in {"archive", "filing"} and type(winerror) is int and winerror in _ARCHIVE_WINERROR:
            extra["code"] = _ARCHIVE_WINERROR[winerror][0]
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


# Diagnostics d'archive beta.30: format compatible avec l'enveloppe de support existante.
# site=d30 + deux chiffres hexadécimaux (motifs) + sept (archive opaque).
_ARCHIVE_HINTS = {
    "not_configured": 1, "archive_inaccessible": 2, "access_denied": 4,
    "online_only": 8, "timeout": 16, "verification_incomplete": 32,
    "duplicate": 64, "naming_or_missing_information": 128,
}
_ARCHIVE_DETAIL_CODES = {"archive_verification_incomplete": 32, "archive_duplicate": 64}


def beta30_archive_diagnostic(folder, payload, code):
    # Inspect locally; never include messages, paths, names, or document bytes in the report.
    flags = 0
    raw_detail = payload.get("detail")
    if isinstance(raw_detail, dict):
        detail_code = raw_detail.get("code")
        flags |= _ARCHIVE_DETAIL_CODES.get(detail_code, 0) if isinstance(detail_code, str) else 0
        if detail_code == "workspace_invalid":
            flags |= _ARCHIVE_HINTS["archive_inaccessible"]
    if code == "archive_unreadable" and payload.get("state") in ("missing", "error"):
        flags |= _ARCHIVE_HINTS["archive_inaccessible"]
    values = [payload.get("scan_message"), payload.get("message")]
    if isinstance(raw_detail, str):
        values.append(raw_detail)
    markers = (
        ("dossier de travail non configuré", 1),
        ("dossier de travail inaccessible", 2), ("archive incorrecte ou inaccessible", 2),
        ("accès refusé", 4), ("access is denied", 4), ("permission denied", 4),
        ("fichier uniquement en ligne : rendez-le disponible hors connexion pour le vérifier.", 8),
        ("scan arrêté : plusieurs fichiers ne répondent pas", 16),
        ("la vérification des doublons", 32),
        ("le nom du fichier reste à confirmer.", 128), ("la date, le montant et la devise restent à compléter.", 128),
        ("confirmez le fournisseur et la société", 128),
    )
    for value in values:
        if isinstance(value, str):
            value = value[:2048].lower()
            for start, bit in markers:
                if value.startswith(start) or (bit == 2 and value.startswith("scan sha-256 interrompu : " + start)):
                    flags |= bit
    if code == "timeout_10060":
        flags |= 16
    if code == "permission_denied":
        flags |= 4
    examples = payload.get("scan_error_examples")
    if isinstance(examples, list):
        for example in examples[:30]:
            if not isinstance(example, str):
                continue
            tail = example[-2048:].lower()
            # The scanner records a terminal line or a relative path plus a Windows error.
            head = example[:2048].lower()
            _, separator, error_text = head.partition(": ")
            if head == "scan arrêté : plusieurs fichiers ne répondent pas. vérifiez le réseau puis relancez le scan.":
                flags |= _ARCHIVE_HINTS["timeout"]
            if separator:
                match = _WINERROR_PREFIX.match(error_text)
                if match:
                    flags |= _ARCHIVE_WINERROR.get(int(match[1]), ("", 0))[1]
            if tail.endswith("fichier uniquement en ligne : rendez-le disponible hors connexion pour le vérifier."):
                flags |= 8
            if "winerror 5]" in tail or tail.endswith(("accès refusé", "access is denied", "permission denied")):
                flags |= 4
    count = payload.get("scan_errors")
    extra = {"count": min(count, 1000)} if type(count) is int and count >= 0 else {}
    root = payload.get("root")
    archive = "0000000"
    if isinstance(root, str) and 0 < len(root) <= 2048:
        try:
            import ntpath
            drive, tail = ntpath.splitdrive(root)
            if drive and (tail.startswith(("\\", "/")) or drive.startswith("\\\\")):
                directory = folder()
                directory.mkdir(parents=True, exist_ok=True)
                file = directory / "archive-diagnostic.key"
                try:
                    with os.fdopen(os.open(file, os.O_CREAT|os.O_EXCL|os.O_WRONLY, 0o600), "wb") as stream:
                        stream.write(os.urandom(32))
                except FileExistsError:
                    pass
                with file.open("rb") as stream:
                    key = stream.read(33)
                if len(key) == 32:
                    normalized = ntpath.normcase(ntpath.normpath(root)).encode("utf-8")
                    archive = hashlib.blake2s(normalized, key=key, digest_size=8).hexdigest()[:7]
        except (OSError, ValueError, TypeError, AttributeError):
            pass
    return dict(extra, site=f"d30{flags:02x}{archive}")


class TrackOperations:
    """Observe known failures without touching request data or changing response streaming."""
    def __init__(self, app, journal):
        self.app = app
        self.journal = journal
        self.last_poll = OrderedDict()
        self.poll_lock = asyncio.Lock()

    async def record(self, fields, uid=None):
        try:
            return await asyncio.to_thread(self.journal.record, fields, None, uid)
        except WrongOccurrence:
            try:
                return await asyncio.to_thread(self.journal.status, None, uid)
            except Exception:
                return None
        except Exception:
            LOG.warning("Enregistrement du diagnostic local indisponible")

    async def __call__(self, scope, receive, send_response):
        path = scope.get("path", "")
        stage = _stage(path)
        if scope["type"] != "http" or not stage or not _local(Request(scope)):
            return await self.app(scope, receive, send_response)
        request = Request(scope)
        op_uid = request.headers.get("x-docpilot-operation")
        op_uid = op_uid if valid_id(op_uid) else None
        method = scope["method"]
        if method not in {"GET","HEAD","POST","PATCH","PUT","DELETE"}:
            return await self.app(scope, receive, send_response)
        poll = method == "GET" and (path in {"/api/v1/scanner","/api/v1/archive/sha256","/api/v1/pc-inbox"}
                                    or path == "/api/v1/workspace" or path.endswith("/archive-verification"))
        parts = path.rstrip("/").split("/")
        operation = parts[3] + ("/"+parts[-1] if len(parts)>4 and parts[-1] in ACTION_NAMES else "")
        async def activity(status, failed):
            # Periodic reads are observations; keep explicit mutations, disconnected failures and document openings.
            if failed or method in {"POST","PUT","PATCH","DELETE"} or operation in {"documents/pdf","documents/original"}:
                try:
                    await asyncio.to_thread(self.journal.action, operation, method, status, failed)
                except Exception:
                    LOG.warning("Journal local des actions indisponible")
        base = {"event": "api.error", "stage": stage, "status": "failed", "source": "backend"}
        async def diagnose(status, payload):
            code = None
            if 400 <= status <= 599:
                code = classify(payload.get("detail"), "http_error")
            elif stage == "scan" and (payload.get("status") in ("error", "empty") or payload.get("available") is False):
                code = classify(payload.get("message"), "device_unavailable")
            elif stage == "import" and path == "/api/v1/pc-inbox" and payload.get("phase") == "error":
                code = classify(payload.get("message"), "internal_error")
            elif (path in {"/api/v1/workspace", "/api/v1/workspace/check"} and payload.get("ready") is False
                  and payload.get("state") in ("missing", "error")):
                code = "archive_unreadable"
            elif stage == "archive" and payload.get("phase") in ("error", "blocked", "partial"):
                code = classify(payload.get("message"), "archive_incomplete")
            # Do not change the existing incident fingerprint or fire a new file operation.
            # The archive/root context is read from the already completed action response.
            extra = {}
            if code and (stage == "archive" or (stage == "filing" and path.endswith(("/quick-filing", "/validate", "/reclassify")))):
                extra = await asyncio.to_thread(beta30_archive_diagnostic, self.journal.folder, payload, code)
            if not poll:
                result = await self.record(dict(base,code=code,http_status=status,**extra), op_uid) if code else None
                await activity(status, bool(code))
                return result
            async with self.poll_lock:
                if path == "/api/v1/workspace" and payload.get("state") == "checking" and not code:
                    return None
                old = self.last_poll.pop(path, None)
                if not code:
                    return None
                signature = (code, status, payload.get("preview_version"), payload.get("last_scan"), extra.get("site"), extra.get("count"))
                if old and old[0] == signature:
                    result = old[1]
                else:
                    result = await self.record(dict(base,code=code,http_status=status,**extra), op_uid)
                    await activity(status, True)
                if result:
                    self.last_poll[path] = (signature, result)
                    if len(self.last_poll) > 128:
                        self.last_poll.popitem(last=False)
                return result

        start = None
        buffered = bytearray()

        async def headers(message, result):
            if result:
                message = dict(message, headers=[*message.get("headers", []),
                               (b"x-docpilot-support-reference", result["reference"].encode("ascii")),
                               (b"x-docpilot-support-event", result["event_id"].encode("ascii"))])
            await send_response(message)

        async def observe(message):
            nonlocal start
            if message["type"] == "http.response.start":
                status = message["status"]
                response_headers = dict(message.get("headers", []))
                length = response_headers.get(b"content-length", b"")
                inspectable = (length.isdigit() and len(length) <= 5 and int(length) <= 32768
                               and response_headers.get(b"content-type", b"").startswith(b"application/json"))
                if inspectable and (status >= 400 or poll or path in {"/api/v1/scanner", "/api/v1/workspace/check"}):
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
            await self.record(dict(base, http_status=500, **exception_fields(error, stage)), op_uid)
            await activity(500, True)
            raise


def install(app):
    if getattr(app.state, "docpilot_support", None) is not None:
        return
    journal = Journal()
    app.state.docpilot_support = journal
    router = APIRouter()

    async def save(fields, ref=None, uid=None):
        try:
            return await asyncio.to_thread(journal.record, fields, ref, uid)
        except WrongOccurrence:
            raise HTTPException(409, "Cet identifiant désigne déjà un autre événement")
        except KeyError:
            raise HTTPException(404, "Référence inconnue")
        except (OSError, sqlite3.Error, BufferError):
            raise HTTPException(503, "Journal de diagnostic indisponible")

    @router.post("/api/v1/support/events")
    async def event(request: Request):
        value = await _body(request)
        body_uid = value.pop("event_id", None) if isinstance(value, dict) else None
        key = request.headers.get("idempotency-key")
        if ((key is not None and not valid_id(key)) or (body_uid is not None and not valid_id(body_uid))
                or (body_uid and key and body_uid != key)):
            raise HTTPException(422, "Identifiant invalide")
        if not valid_event(value) or value["event"] in {"api.error", "support.retest"}:
            raise HTTPException(422, "Événement non reconnu")
        return await save(value, uid=key or body_uid)

    @router.post("/api/v1/support/resolve")
    async def resolve(request: Request):
        value = await _body(request)
        if (not isinstance(value, dict) or value.keys() != {"reference"}
                or not isinstance(value["reference"], str) or not REFERENCE.fullmatch(value["reference"])):
            raise HTTPException(422, "Référence invalide")
        return await save({"event": "support.retest", "stage": "support", "status": "resolved",
                           "source": "manual", "code": "user_confirmed"}, value["reference"])

    async def lookup(reference, event_id):
        if reference is not None and (not isinstance(reference,str) or not REFERENCE.fullmatch(reference)):
            raise HTTPException(422, "Référence invalide")
        if event_id is not None and not valid_id(event_id):
            raise HTTPException(422, "Identifiant invalide")
        try:
            return await asyncio.to_thread(journal.status, reference, event_id)
        except KeyError:
            raise HTTPException(404, "Référence inconnue")
        except (OSError, sqlite3.Error):
            raise HTTPException(503, "Journal de diagnostic indisponible")

    @router.get("/api/v1/support/status")
    async def status(request: Request, reference: str = None, event_id: str = None):
        _require_local(request)
        return await lookup(reference, event_id)

    @router.get("/api/v1/support/activity")
    async def activity(request: Request):
        _require_local(request)
        try:
            return {"actions": await asyncio.to_thread(journal.actions)}
        except (OSError, sqlite3.Error):
            raise HTTPException(503, "Journal de diagnostic indisponible")

    @router.post("/api/v1/support/screens")
    async def screens(request: Request):
        value=await _body(request,limit=265*1024)
        if not isinstance(value,dict) or value.keys()!={"event_id","frames"} or not valid_id(value.get("event_id")):
            raise HTTPException(422,"Vues de diagnostic invalides")
        try:
            return await asyncio.to_thread(journal.store_screens,value["event_id"],value["frames"])
        except ValueError:
            raise HTTPException(422,"Vue schématique non reconnue")
        except KeyError:
            raise HTTPException(404,"L’occurrence n’est pas encore enregistrée")
        except WrongOccurrence:
            raise HTTPException(409,"Des vues différentes sont déjà liées à cette occurrence")
        except (OSError,sqlite3.Error,BufferError):
            raise HTTPException(503,"File des vues de diagnostic indisponible")

    @router.post("/api/v1/support/help")
    async def help_chat(request: Request):
        value = await _body(request, limit=4096)
        if not isinstance(value,dict) or value.keys() - {"reference","event_id","topic","step","choice","text"}:
            raise HTTPException(422, "Question non reconnue")
        for key, allowed in (("topic",TOPICS),("step",STEPS),("choice",LABELS)):
            if key in value and (not isinstance(value[key],str) or value[key] not in allowed):
                raise HTTPException(422, "Choix non reconnu")
        if "text" in value and (not isinstance(value["text"],str) or len(value["text"])>400):
            raise HTTPException(422, "La question doit contenir au maximum 400 caractères")
        ref, uid = value.get("reference"), value.get("event_id")
        signal = await lookup(ref,uid) if ref is not None or uid is not None else {}
        return guidance(value, signal)

    app.add_middleware(TrackOperations, journal=journal)

    original = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application):
        async with original(application) as state:
            journal.stop.clear()
            worker = threading.Thread(target=journal.run, daemon=True, name="docpilot-support")
            images=threading.Thread(target=journal.run_screens,daemon=True,name="docpilot-support-screens")
            worker.start()
            images.start()
            try:
                yield state
            finally:
                journal.stop.set()
                journal.wake.set()
                journal.screen_wake.set()
                await asyncio.gather(asyncio.to_thread(worker.join,6),asyncio.to_thread(images.join,6))

    app.router.lifespan_context = lifespan
    app.router.routes[0:0] = router.routes


TOPICS = {"unknown","import","document","scan","archive","filing","network","interface","support"}
STEPS = {"intro","file_source","file_scope","scanner_check","network_check","filing_check","interface_check",
         "retry","support","done","handoff","worked"}
LABELS = {
    "start":"Recommencer", "import":"Importer un PDF", "scan":"Scanner une facture",
    "archive":"Ouvrir l’archive", "filing":"Classer une facture", "interface":"Utiliser DocPilot",
    "worked":"Le nouvel essai a réussi", "persists":"L’erreur persiste", "human":"Contacter le support",
    "one_document":"Un seul PDF", "all_documents":"Plusieurs PDF",
    "network_ok":"La connexion fonctionne", "network_down":"La connexion échoue aussi",
    "saved_file":"Le fichier est enregistré sur le PC", "needs_file":"C’est un lien ou une pièce jointe",
    "other":"Décrire une autre situation", "date_missing":"La date manque",
    "amount_missing":"Le montant manque", "several_dates":"Plusieurs dates sont indiquées",
}
TOPIC_QUESTIONS = {
    "unknown": ("intro", "À quel moment DocPilot vous bloque-t-il ? Vous pouvez choisir une action ou décrire ce que vous faisiez.",
                ["import","scan","archive","filing","interface"]),
    "import": ("file_source", "Le PDF se trouve-t-il déjà dans un dossier de ce PC, ou s’ouvre-t-il depuis un lien ou une pièce jointe ?",
               ["saved_file","needs_file","human"]),
    "document": ("file_scope", "Est-ce que ce PDF est le seul à poser problème ? Un autre PDF que vous pouvez utiliser pour ce test permet de le vérifier.",
                 ["one_document","all_documents","human"]),
    "network": ("network_check", "Avec le même PC, pouvez-vous accéder à la destination concernée depuis Windows ? Pour une archive réseau, ouvrez son dossier habituel dans l’Explorateur.",
                ["network_ok","network_down","human"]),
    "archive": ("network_check", "L’Explorateur Windows ouvre-t-il le même dossier d’archive ? Cela aide à localiser l’étape qui échoue.",
                ["network_ok","network_down","human"]),
    "scan": ("scanner_check", "Réveillez le scanner depuis son panneau. Pouvez-vous le voir dans l’outil de numérisation Windows ? Vérifiez sa présence sans relancer une page déjà acquise.",
             ["network_ok","network_down","human"]),
    "filing": ("filing_check", "Le blocage survient-il sur une seule facture ou sur plusieurs ? Regardez si DocPilot indique un champ à compléter ou une vérification d’archive incomplète.",
               ["one_document","all_documents","human"]),
    "interface": ("interface_check", "Quel geste dans DocPilot déclenche l’erreur ? Si une facture est ouverte, conservez-la et vérifiez dans Documents si l’opération a déjà abouti.",
                  ["import","scan","filing","persists","human"]),
    "support": ("intro", "Que faisiez-vous dans DocPilot quand le problème est apparu ?",
                ["import","scan","archive","filing","interface"]),
}


def _plain(text):
    return "".join(ch for ch in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(ch))


def _intent(text, step):
    # The words select a local troubleshooting branch. No text is executed, stored, echoed or sent.
    text = _plain(text)
    if re.search(r"plusieurs dates|deux dates|quelle date|date d.echeance|dates? differentes",text):
        return "several_dates"
    if re.search(r"\bdate\b",text) and re.search(r"manqu|absen|pas de|introuv|saisir|renseigner",text):
        return "date_missing"
    if re.search(r"\b(?:montant|total)\b",text) and re.search(r"manqu|absen|pas de|introuv|saisir|renseigner",text):
        return "amount_missing"
    if re.search(r"ne (?:veux|souhaite) pas.{0,35}(?:support|assistance)|ne contacte[rz]? pas",text):
        return None
    rules = (
        (r"^(?:support|assistance|humain|technicien)[.! ]*$|(?:je (?:veux|voudrais|souhaite)|contacte[rz]?|parler|demander|joindre|transmettre|appeler)[^.?!]{0,42}\b(?:humain|technicien|support|assistance)\b","human"),
        (r"(?:toujours (?:la meme|bloque|pas|une erreur)|persiste|ne (?:marche|fonctionne) (?:toujours )?pas|rien ne marche|pas (?:marche|resolu))","persists"),
        (r"(?:ca (?:re)?marche|a fonctionne|a reussi|tout fonctionne|probleme (?:est )?resolu|c.est (?:regle|resolu))","worked"),
        (r"(?:un seul|uniquement ce|seulement ce|juste celui)","one_document"),
        (r"(?:plusieurs|tou(?:s|tes) (?:les|mes) (?:pdf|documents|fichiers|factures))","all_documents"),
        (r"(?:piece jointe|depuis (?:un |le )?lien|webmail|courriel|whatsapp|lien (?:du|vers|pdf))","needs_file"),
        (r"(?:telechargements|deja enregistre|sur (?:le|mon) (?:bureau|pc|disque))","saved_file"),
    )
    for pattern, result in rules:
        if re.search(pattern,text):
            return result
    if step in {"network_check","scanner_check"}:
        if re.search(r"\b(?:non|introuvable|absent|hors ligne|inaccessible|invisible)\b", text):
            return "network_down"
        if re.search(r"\b(?:oui|accessible|visible|fonctionne)\b",text):
            return "network_ok"
    return _topic_in_text(text)


def _topic_in_text(text):
    for pattern,topic in ((r"\b(?:scanner|numeris\w*|kyocera)\b","scan"),
                          (r"\b(?:archive|nas|synology|routeur|reseau)\b","archive"),
                          (r"\b(?:classer|classement|valider)\b","filing"),
                          (r"\b(?:pdf|import\w*|depos\w*|glisser)\b","import"),
                          (r"\b(?:docpilot|interface|fenetre)\b","interface")):
        if re.search(pattern,text):
            return topic
    return None


def guidance(request, signal):
    topic = request.get("topic") or signal.get("stage") or "unknown"
    kind = signal.get("category") or "unknown"
    if topic == "unknown" and kind in {"document","network"}:
        topic = kind
    step = request.get("step","intro")
    choice = request.get("choice","start")
    context = {"reference":signal.get("reference"),"event_id":signal.get("event_id"),
               "delivered":signal.get("delivered"), "category":kind}
    def reply(next_step, message, choices, support=False, resolve=False):
        return dict(context, topic=topic, step=next_step, message=message,
                    choices=[{"id":item,"label":LABELS[item]} for item in choices],
                    offer_support=support, offer_resolve=resolve)
    if request.get("text","").strip():
        choice = _intent(request["text"],step)
        if step=="intro" and choice=="persists":
            choice = _topic_in_text(_plain(request["text"])) or "start"
        if not choice:
            _, question, options = TOPIC_QUESTIONS[topic]
            return reply(step, "Je peux vous guider sur l’utilisation et les erreurs de DocPilot. "+question, options)
    if choice in {"import","scan","archive","filing","interface"}:
        topic = choice
        choice = "start"
    if choice == "other":
        topic = "unknown"
    if choice in {"start","other"}:
        next_step, message, choices = TOPIC_QUESTIONS[topic]
        event, code = signal.get("event"), signal.get("code")
        if kind=="document" and signal.get("stage")=="filing":
            return reply("filing_check","La fiche signale qu’une information nécessaire au classement reste à renseigner. Quel champ DocPilot vous demande-t-il de vérifier ?",
                         ["date_missing","several_dates","amount_missing","other","human"])
        if event == "import.pdf_link":
            message = "DocPilot a reçu un lien. Enregistrez le PDF dans Téléchargements, puis utilisez « Importer un fichier » et « Choisir un document ». La facture apparaît-elle dans Documents ?"
            return reply("retry",message,["worked","persists","human"])
        if code == "wia_empty":
            return reply("retry","Le pilote indique que le chargeur est vide. Vérifiez la source sélectionnée et le papier. Si la page figure déjà dans l’aperçu, poursuivez avec cette page.",["worked","persists","human"])
        if signal.get("http_status") in {413,415} and signal.get("stage")=="import":
            message = ("L’import a refusé la taille du fichier. " if signal["http_status"]==413
                       else "L’import a refusé le format du fichier. ") + TOPIC_QUESTIONS["document"][1]
            return reply("file_scope",message,["one_document","all_documents","human"])
        if kind == "network" and topic == "import":
            return reply("retry","DocPilot a perdu la connexion pendant l’import. Ouvrez Documents pour vérifier si le PDF est déjà présent avant de refaire un essai.",["worked","persists","human"])
        if kind == "software":
            message = "Une erreur interne a été relevée dans DocPilot. "+message
        return reply(next_step,message,choices)
    if choice == "worked":
        return reply("worked","Le nouvel essai a réussi. Si ce problème a une référence, vous pouvez confirmer sa résolution.",["other","human"],
                     resolve=bool(signal.get("reference")))
    if choice in {"human","persists"}:
        message = ("Vous pouvez demander au support de reprendre cette erreur." if choice=="human"
                   else "L’erreur se reproduit après l’essai. Le support peut examiner ce cas.")
        message += (" La référence de l’erreur est déjà enregistrée." if signal.get("reference")
                    else "Le bouton de signalement permet de créer une référence.")
        return reply("handoff" if choice=="human" else "support", message+" Le texte de cette conversation reste sur ce poste.",["other","worked"],support=True)
    if choice in {"date_missing","several_dates","amount_missing"}:
        topic="filing"
        messages = {
            "date_missing":"Dans Documents, ouvrez la facture et repérez la date d’émission dans l’aperçu. Renseignez la date de facture dans la fiche puis préparez à nouveau le classement. Si aucune date d’émission n’est lisible, laissez ce champ à vérifier.",
            "several_dates":"Dans la fiche de la facture, comparez les dates proposées avec les mentions de l’aperçu. Choisissez la date d’émission de la facture. L’échéance correspond à la date limite de paiement. Si vous ne pouvez pas identifier la date d’émission, gardez la facture à vérifier.",
            "amount_missing":"Dans Documents, ouvrez cette facture et vérifiez le montant facturé et sa devise dans l’aperçu. Renseignez le montant correspondant dans la fiche, puis préparez le classement. Si le total est illisible ou ambigu, gardez la facture à vérifier.",
        }
        return reply("retry",messages[choice],["worked","persists","human"])
    if choice == "needs_file":
        topic = "import"
        message = "Enregistrez le PDF de la pièce jointe ou du lien dans Téléchargements. Dans DocPilot, ouvrez « Importer un fichier », cliquez sur « Choisir un document », puis sélectionnez ce fichier."
    elif choice == "saved_file":
        topic = "import"
        return reply("file_scope","Sélectionnez ce PDF via « Importer un fichier » puis « Choisir un document ». Si l’import échoue, un autre PDF que vous pouvez utiliser pour ce test rencontre-t-il la même erreur ?",["one_document","all_documents","worked","human"])
    elif choice == "one_document":
        message = ("Ouvrez la fiche de cette facture dans Documents, puis vérifiez les champs et le dossier proposé avant de valider." if topic=="filing"
                   else "Ouvrez le PDF depuis l’Explorateur. Vérifiez que ses pages sont lisibles et qu’il s’ouvre sans demander de mot de passe. Essayez ensuite de le choisir depuis DocPilot.")
    elif choice == "all_documents":
        message = ("Ouvrez le dossier d’archive configuré depuis l’Explorateur Windows. Le PC y accède-t-il ?" if topic=="filing"
                   else "Plusieurs fichiers sont concernés. Fermez le lecteur PDF, gardez DocPilot ouvert et sélectionnez un seul fichier depuis « Importer un fichier ». Vérifiez ensuite la liste Documents.")
        if topic=="filing":
            return reply("network_check", message, ["network_ok","network_down","human"])
    elif choice == "network_ok":
        message = ("Dans « Scanner et classer », actualisez la liste et comparez la connexion sélectionnée au scanner visible dans Windows. Vérifiez l’aperçu avant toute nouvelle acquisition." if topic=="scan"
                   else "Dans DocPilot, comparez le dossier configuré au dossier que Windows ouvre. Depuis la facture, relancez la vérification de l’archive après avoir vérifié sa disponibilité.")
    else:  # network_down
        message = ("Windows ne voit pas non plus le scanner. Vérifiez son état au panneau et sa connexion sur ce poste avant de réessayer." if topic=="scan"
                   else "Windows ne parvient pas non plus à ouvrir la destination. Vérifiez le chemin et la connexion du poste à l’archive. Gardez le PDF d’origine sur le PC.")
    return reply("retry",message,["worked","persists","human"])
