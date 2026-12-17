"""Local directory index. Never open invoices or use the index as write authority."""
from contextvars import ContextVar
from functools import lru_cache
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
import unicodedata

LOCK = threading.RLock()
TTL = 30
LOG = logging.getLogger(__name__)
_connection = None
_file = None
_warned = False


def database():
    return Path(os.environ["LOCALAPPDATA"]) / "DocPilot" / "fournisseurs-v1.sqlite3"


def connect():
    # All callers hold LOCK. Workers are short-lived, so keep one connection.
    global _connection, _file
    file = database()
    if _connection is not None and _file == file:
        return _connection
    if _connection is not None:
        _connection.close()
        _connection = None
    db = sqlite3.connect(file, timeout=.15, check_same_thread=False)
    try:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS snapshots(
            root TEXT PRIMARY KEY, stamp TEXT NOT NULL, updated REAL NOT NULL, paths TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS suppliers(
            root TEXT NOT NULL, name TEXT NOT NULL, path TEXT NOT NULL,
            PRIMARY KEY(root,name,path)) WITHOUT ROWID;
        """)
    except sqlite3.Error:
        db.close()
        raise
    _connection, _file = db, file
    return db


@lru_cache(maxsize=4096)
def key(name):
    text = unicodedata.normalize("NFKD", name.casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    words = re.findall(r"[^\W_]+", text)
    while len(words)>1 and words[-1] in {"sa","sarl","ag","gmbh","srl","ltd"}:
        words.pop()
    return " ".join(words)


def mappings(paths):
    for path in paths:
        category, _, name = path.partition("/")
        if category != "Factures" or not name or "/" in name:
            continue
        yield key(name), path
        prefix, sep, _ = name.partition(" - ")
        if sep and len(key(prefix)) >= 4 and key(prefix) not in {
            "cave","domaine","chateau","maison","vins","wine","factures","divers"}:
            yield key(prefix), path


def signature(root, folders):
    # Directory metadata, no file contents. Preserve the original reparse-point checks.
    parts = []
    for path in [root.parent, root] + [root/c for c in sorted(folders._CATEGORIES)]:
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            if path in (root, root.parent, root/"Factures"):
                return None
            continue
        if not folders._folder(info):
            return None
        parts.append((path.name,info.st_ino,info.st_mtime_ns))
    return json.dumps(parts)


def fallback(error):
    global _warned
    if not _warned:
        LOG.warning("Index fournisseurs indisponible, lecture directe (%s)", type(error).__name__)
        _warned = True


@lru_cache(maxsize=8)
def checked_paths(payload, folders):
    paths = json.loads(payload)
    if isinstance(paths,list) and all(isinstance(p,str) and p.count("/")<=1
            and p.split("/")[0] in folders._CATEGORIES
            and all(folders._valid(n) for n in p.split("/")) for p in paths):
        return tuple(paths)
    return None


def indexed_walk(root, folders, walk):
    # Called AFTER DocPilot's company guard, inside its existing bounded worker.
    scope = os.path.normcase(str(root))
    try:
        stamp = signature(root, folders)
        if stamp is None:
            return walk()
        with LOCK:
            db=connect()
            row = db.execute("SELECT paths,updated FROM snapshots WHERE root=? AND stamp=?",
                             (scope,stamp)).fetchone()
            if row and 0 <= time.time()-row[1] < TTL:
                cached=checked_paths(row[0],folders)
                if cached is not None:
                    return list(cached), True
        paths, complete = walk()
        if not complete or stamp != signature(root, folders):
            return paths, False
        with LOCK, db:
            if not row or json.loads(row[0]) != paths:
                db.execute("DELETE FROM suppliers WHERE root=?", (scope,))
                db.executemany("INSERT OR IGNORE INTO suppliers VALUES(?,?,?)",
                               ((scope,k,p) for k,p in mappings(paths) if k))
            db.execute("INSERT OR REPLACE INTO snapshots VALUES(?,?,?,?)",
                       (scope,stamp,time.time(),json.dumps(paths)))
        return paths, True
    except (OSError, sqlite3.Error, ValueError, KeyError) as error:
        fallback(error)
        return walk()


def lookup(record, supplier):
    scope = os.path.normcase(str(record["root"]))
    with LOCK:
        db=connect()
        rows = db.execute("SELECT path FROM suppliers WHERE root=? AND name=? LIMIT 2",
                          (scope,key(supplier))).fetchall()
    if len(rows) > 1:
        return False  # ambiguous, do not fall through to a less specific comparison
    if not rows:
        return None
    path = rows[0][0]
    entry = next((item for item in record["entries"] if item["path"]==path
                  and item["category"]=="Factures"), None)
    if not entry or (key(supplier),path) not in set(mappings([path])):
        return None
    return entry


def install(folders, archive):
    from functools import wraps
    if getattr(archive,"_indexed_suppliers",False):
        return
    original_walk = folders._walk
    resolve = archive.resolve
    catalogue, attach = archive.catalogue, archive.attach
    evaluation = ContextVar("supplier_evaluation",default=None)

    @wraps(attach)
    def classify_document(*args, **kw):
        # Reuse the freshly prepared prompt's snapshot for this classification.
        token=evaluation.set({})
        try:
            return attach(*args,**kw)
        finally:
            evaluation.reset(token)

    def current():
        cache=evaluation.get()
        if cache is None:
            return catalogue()
        import docpilot_companies
        company=docpilot_companies._company.get()
        if company not in cache:
            cache[company]=catalogue()
        return cache[company]

    def walk(root, deep, terms):
        if deep:
            return original_walk(root,deep,terms)
        return indexed_walk(root,folders,lambda: original_walk(root,False,terms))

    original_words = folders._words
    cached_words = lru_cache(maxsize=4096)(original_words)

    def words(value):
        # Cache short labels only, never the extracted invoice body.
        return cached_words(value) if len(value)<128 else original_words(value)

    @wraps(resolve)
    def indexed(supplier, kind, route=None, subtype=None):
        if kind != "invoice" or subtype or not isinstance(supplier,str) or not supplier.strip():
            return resolve(supplier,kind,route,subtype)
        record = archive.catalogue()
        if not record:
            return None
        try:
            match = lookup(record,supplier)
        except (OSError,sqlite3.Error,ValueError,KeyError) as error:
            fallback(error)
            return resolve(supplier,kind,route,subtype)
        if match is False:
            return None
        # Respect explicit aliases and never override a conflicting route.
        if match and (not route or route==match["path"]):
            normalized = key(supplier)
            if any(e["path"]!=match["path"] and e["category"]=="Factures"
                   and any(key(a)==normalized for a in e.get("aliases",()))
                   for e in record["entries"]):
                return None
            try:
                root = Path(record["root"])
                if all(folders._folder(os.lstat(p)) for p in
                       (root.parent, root, root/"Factures", root/match["path"])):
                    return match
            except OSError:
                return None
            return None
        return resolve(supplier,kind,route,subtype)

    folders._walk, folders._words = walk, words
    archive.attach, archive.catalogue = classify_document, current
    archive.resolve = indexed
    archive._indexed_suppliers = True
