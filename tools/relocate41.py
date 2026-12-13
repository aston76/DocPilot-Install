"""One verified archive file, one explicitly confirmed move, one filing record."""
import logging
import re
import secrets
import sqlite3
import sys
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

import docpilot_folders41 as folders
import docpilot_local_filing as connection
import docpilot_naming40 as naming
import docpilot_relocate_files41 as files
import docpilot_startup_sha as index
import docpilot_workspace as workspace
from app.domain.system import AuditEvent
from docpilot_inline_filing import local
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select, update

_log = logging.getLogger(__name__)
_previews = OrderedDict()
_lock = threading.Lock()
_moving = threading.Lock()
_CHANGED = "Le classement a changé. Vérifiez à nouveau les deux emplacements."
_UNAVAILABLE = "Archive inaccessible. Vérifiez la connexion au dossier de travail et réessayez."
_NO_MATCH = "Aucune copie identique vérifiée. Ouvrez le document pour comparer les deux versions."


def _token(state):
    with _lock:
        now = time.monotonic()
        while _previews and (len(_previews) >= 128 or next(iter(_previews.values()))[0] < now):
            _previews.popitem(last=False)
        key = secrets.token_urlsafe(32)
        _previews[key] = (now + 300, state)
        return key


def _take(value):
    with _lock:
        expires, state = _previews.pop(value, (0, None)) if isinstance(value, str) else (0, None)
    if expires < time.monotonic():
        raise HTTPException(409, "Cette confirmation a expiré. Vérifiez à nouveau les emplacements.")
    return state


def _relative(path):
    return (path or "").replace("\\", "/")


def _identity(doc):
    return (doc.id, doc.status, doc.sha256, doc.stored_sha256, doc.final_path, doc.creditor_id,
            doc.updated_at, doc.legal_entity_id, doc.proposed_path, doc.proposed_filename)


def _resolve(session, d, item, result):
    if item.status != "DUPLICATE":
        return item
    # Import records point at the original. An invoice number or a similar name
    # is never evidence of byte equality. Check the actual ingest event too.
    event = session.scalar(select(AuditEvent).where(
        AuditEvent.document_id == item.id, AuditEvent.action == "duplicate_detected"
    ).order_by(AuditEvent.id.desc()))
    detail = event.detail if event and isinstance(event.detail, dict) else {}
    ref = re.fullmatch(r"Doublon du document #(\d+)", item.error_message or "")
    if not ref or detail.get("original_id") != int(ref[1]):
        raise HTTPException(409, _NO_MATCH)
    doc = session.get(d.Document, int(ref[1]))
    if (not doc or doc.id == item.id or doc.sha256 != item.sha256
            or (item.creditor_id and doc.creditor_id != item.creditor_id)):
        raise HTTPException(409, _NO_MATCH)
    result["original_id"] = doc.id
    src = session.get(d.DocumentSource, doc.id)
    if detail.get("source_sha256") not in {doc.sha256, src.source_sha256 if src else doc.sha256}:
        raise HTTPException(409, _NO_MATCH)
    return doc


def _ready():
    if getattr(sys.modules.get("docpilot_update"), "_state", {}).get("status") == "installing":
        raise HTTPException(423, "Mise à jour en cours. Attendez le redémarrage.")


@contextmanager
def _operation(d, write):
    _ready()
    if write:
        if not _moving.acquire(blocking=False):
            raise HTTPException(409, "Un déplacement est en cours. Réessayez dans un instant.")
        try:
            if not workspace._begin_operation(d):
                raise HTTPException(409, _UNAVAILABLE)
            try:
                yield
            finally:
                workspace._end_operation()
        finally:
            _moving.release()
    else:
        yield


def _root(session, d, doc):
    _ready()
    if d._dry_run(session) or doc.dry_run:
        raise HTTPException(409, "Mode simulation actif. Désactivez-le pour déplacer un fichier.")
    catalogue = d._archive.catalogue() or {}
    company = session.get(d.Creditor, doc.creditor_id) if doc.creditor_id else None
    if not company or workspace.key(company.name) != workspace.key(catalogue.get("company") or ""):
        raise HTTPException(409, "Vérifiez la société du document et son dossier de travail.")
    root = Path(d._filing_root(session))
    if (not root.is_absolute() or index.root_key(root) != index.root_key(catalogue.get("root") or "")
            or not workspace.identity(root, company.name) or connection.interrupted(root)):
        raise HTTPException(409, _UNAVAILABLE)
    return root


def _other_record(session, d, doc, *paths):
    # SQLite's NOCASE does not fold accented letters like Windows.
    keys = {_relative(path).casefold() for path in paths}
    rows = session.execute(select(d.Document.id, d.Document.final_path).where(
        d.Document.id != doc.id, d.Document.creditor_id == doc.creditor_id,
        d.Document.status.in_(("FILED", "STORED")), d.Document.final_path.is_not(None)))
    return next((key for key, path in rows if _relative(path).casefold() in keys), None)


def _located(session, d, root, doc, result):
    source = session.get(d.DocumentSource, doc.id)
    filed = doc.status in ("FILED", "STORED")
    if filed:
        path = _relative(doc.final_path)
        digest = doc.stored_sha256 or doc.sha256
        if not path or digest not in {doc.sha256, getattr(source, "source_sha256", None)} or not digest:
            raise HTTPException(409, _NO_MATCH)
        result["current_paths"] = [path]
        sizes = {digest: workspace.bounded(lambda: files.source_size(root, path), 5)}
    elif doc.status == "TO_VALIDATE" and not doc.final_path:
        sizes = index.document_sizes(doc, source, Path(d._inbox_path(doc)))
        if not sizes or not all(sizes):
            raise HTTPException(409, _NO_MATCH)
    else:
        raise HTTPException(409, "Ce document n’est pas classé. Ouvrez sa fiche pour continuer.")
    matches = index.targeted_archive_check(root, sizes)
    result["current_paths"] = matches
    if len(matches) > 1:
        raise HTTPException(409, "Plusieurs copies identiques existent. Vérifiez les emplacements avant de poursuivre.")
    if not matches:
        raise HTTPException(409, _NO_MATCH)
    current = matches[0]
    if filed:
        if current != path:
            raise HTTPException(409, _CHANGED)
        snap = files.inspect_source(root, path, digest, sizes[digest])
    else:
        # A converted document has separate PDF and native representations.
        digest = doc.sha256 if current.lower().endswith(".pdf") else getattr(source, "source_sha256", None)
        if digest not in sizes:
            raise HTTPException(409, _NO_MATCH)
        snap = files.inspect_source(root, current, digest, sizes[digest])
        incoming = d._inbox_path(doc) if digest == doc.sha256 else d._original_path(doc, source)
        stat = Path(incoming).stat()
        if stat.st_size != snap.size or index.read_hash(Path(incoming), stat) != digest:
            raise HTTPException(409, _CHANGED)
    if not filed:
        if doc.error_message or not doc.legal_entity_id or not session.get(d.LegalEntity, doc.legal_entity_id):
            raise HTTPException(409, "Ouvrez la fiche et vérifiez le fournisseur et les informations du document.")
        issue = d._naming_issue(session, doc)
        if issue:
            raise HTTPException(409, issue)
        kind = d._archive.info(doc).get("document_type") or "invoice"
        if d._archive.monetary_kind(kind) and (doc.amount_minor is None or not doc.invoice_date or not doc.currency):
            raise HTTPException(409, "Ouvrez la fiche pour compléter la date, le montant et la devise.")
    # Do not silently leave a second filing record pointing at the old location.
    conflict = _other_record(session, d, doc, current)
    if conflict:
        result["original_id"] = conflict
        raise HTTPException(409, "Une autre fiche référence déjà cette copie. Ouvrez l’original pour la déplacer.")
    return current, snap


def _proposal(session, d, doc, current, paths):
    old = PurePosixPath(current)
    name, folder = old.name, old.parent.as_posix()
    if (doc.confidence or {}).get("relocation", {}).get("method") == "confirmed_move":
        return folder if folder in paths else "", name
    info = d._archive.info(doc)
    kind = info.get("document_type") or "invoice"
    supplier = session.get(d.LegalEntity, doc.legal_entity_id) if doc.legal_entity_id else None
    review = naming.review(doc, kind)
    if review.startswith("Le contenu indique une facture"):
        kind = "invoice"
    elif review.startswith("Ce document ressemble à une liste de prix"):
        kind = "price_list"
    category = d._archive.category(kind)
    candidates = []
    if supplier and category:
        entry = d._archive.resolve(supplier.name, kind, subtype=info.get("document_subtype"))
        if entry:
            preferred = entry["path"]
            if category == "Factures" and doc.year:
                candidates.append(preferred + "/" + str(doc.year))
            candidates.append(preferred)
    proposed = _relative(doc.proposed_path)
    if category and proposed.startswith(category + "/") and not review and proposed != folder:
        candidates.insert(0, proposed)
    folder = next((p for p in candidates if p in paths), folder)
    try:
        if (doc.confidence or {}).get("naming_choice"):
            suggestion = doc.proposed_filename
        elif kind in naming.LABELS and supplier:
            suggestion = naming.automatic(doc, kind, supplier.name, old.suffix)
        elif not review:
            suggestion = d._generated_filename(session, doc)
        else:
            suggestion = None
        if suggestion and PurePosixPath(suggestion).suffix.casefold() == old.suffix.casefold():
            name = naming.manual(suggestion, old.suffix)
    except (ValueError, TypeError, AttributeError):
        pass
    return folder if folder in paths else "", name


def _refresh(root, current, destination, snap):
    # A scan in progress may hold the old path. Update both indexes immediately
    # and request reconciliation with the other workstations after this move.
    key = index.root_key(root)
    try:
        stat = (root / destination).lstat()
        if ((stat.st_dev, stat.st_ino) != snap.file_id or stat.st_mtime_ns != snap.mtime_ns
                or stat.st_size != snap.size or stat.st_nlink != 1):
            raise OSError("La destination a changé après le déplacement.")
        value = index.fingerprint(stat) + [snap.sha256]
        with index._lock:
            data = index.record(root)
            with index.index_store(root).connect() as db:
                db.execute("DELETE FROM files WHERE path=?", (current,))
                db.execute("INSERT OR REPLACE INTO files VALUES(?,?,?,?,?)", (destination, *value))
            for file in (current, destination):
                prev = data["files"].pop(file, None)
                if prev:
                    matches = data["entries"].get(prev[3], [])
                    data["entries"][prev[3]] = [p for p in matches if p != file]
            data["files"][destination] = value
            data["entries"][snap.sha256] = [destination]
            data["indexed_files"] = len(data["files"])
            index._dirty.add(key)
            if key in index._pending:
                index._rescan.add(key)
        index.refresh_shared(root)
        with index._lock:
            index._remote.get(key, {}).get(snap.sha256, set()).discard(current)
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        _log.warning("Document reclassé. Actualisation de l’index local nécessaire.")
    try:
        index.request_scan(root, once=False)
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        _log.warning("Document reclassé. Relancez le scan pour actualiser l’archive.")


def _confirm(session, d, item, doc, root, result, state, current, snap, options, payload):
    folder, name = payload.get("folder"), payload.get("filename")
    if folder not in options or not isinstance(name, str) or "/" in name or "\\" in name:
        raise HTTPException(422, "Choisissez un dossier existant et un nom de fichier simple.")
    if doc.status == "TO_VALIDATE":
        d._naming_guard(session, doc, folder)
        if PurePosixPath(doc.proposed_filename).suffix.casefold() != PurePosixPath(current).suffix.casefold():
            raise HTTPException(409, "Le format de la copie diffère du document à classer. Vérifiez la fiche.")
    suffix = PurePosixPath(current).suffix
    try:
        if (PurePosixPath(name).suffix.casefold() != suffix.casefold()
                or naming.manual(name, suffix).casefold() != name.casefold()):
            raise ValueError
    except ValueError:
        raise HTTPException(422, "Vérifiez le nom et conservez l’extension du fichier.") from None
    destination = folder + "/" + name
    if destination.casefold() == current.casefold():
        raise HTTPException(409, "Le fichier est déjà ici. Choisissez un autre dossier ou un nouveau nom.")
    if _other_record(session, d, doc, destination):
        raise HTTPException(409, "Une autre fiche utilise déjà cet emplacement. Choisissez un autre nom.")
    if state != (_identity(item), _identity(doc), current, snap):
        raise HTTPException(409, _CHANGED)

    def check():
        return _root(session, d, doc) == root

    def commit():
        # Optimistic compare-and-set before modifying the original record.
        model = d.Document
        locked = session.execute(update(model).where(
            model.id == doc.id, model.updated_at == doc.updated_at,
            model.final_path == doc.final_path, model.status == doc.status, model.sha256 == doc.sha256,
            model.creditor_id == doc.creditor_id, model.locked_by_id.is_(None)
        ).values(final_path=str(Path(destination))).execution_options(synchronize_session=False))
        if locked.rowcount != 1 or _other_record(session, d, doc, current, destination):
            return False
        doc.proposed_path, doc.proposed_filename = folder, name
        doc.confidence = dict(doc.confidence or {}, relocation={
            "score": 1.0, "method": "confirmed_move", "detail": "Emplacement confirmé"})
        if doc.status == "TO_VALIDATE":
            # Delay beta 27's index side effects until the SQL transaction succeeds.
            mark = d._mark_filed
            if Path(mark.__code__.co_filename).name == "docpilot_startup_sha.py":
                mark = mark.__wrapped__
            mark(session, doc, root / destination, snap.sha256, True, False, False)
        else:
            doc.final_path, doc.final_filename = str(Path(destination)), name
            doc.stored_sha256, doc.integrity_verified = snap.sha256, True
        d.log_event(session, "file_relocated", document_id=doc.id, field="final_path",
                    old_value=current, new_value=destination, detail={"verified": True, "request_id": item.id})
        session.commit()
        return True

    files.relocate(root, current, destination, snap.sha256, snap.size,
                   commit=commit, rollback=session.rollback, snapshot=snap, check_root=check)
    _refresh(root, current, destination, snap)
    return {"verified": True, "from_path": current, "to_path": destination, "original_id": result["original_id"]}


def install(app):
    from app.api import documents as d

    router = APIRouter(dependency_overrides_provider=app)
    database = Depends(d.get_session)

    def run(session, doc_id, hint="", payload=None):
        write = payload is not None
        result = {"allowed": False, "reason": "", "current_paths": [], "folder": "", "filename": "",
                  "folders": [], "token": "", "original_id": None}
        item = session.get(d.Document, doc_id)
        if not item:
            raise HTTPException(404, "Document introuvable.")
        if write and payload.get("confirmed") is not True:
            raise HTTPException(422, "Confirmez les deux emplacements pour déplacer le fichier.")
        state = _take(payload.get("token")) if write else None
        try:
            doc = _resolve(session, d, item, result)
            if doc.locked_by_id is not None:
                raise HTTPException(409, "Cette fiche est en cours de modification. Fermez-la et réessayez.")
            with d._company_context(session, doc), _operation(d, write):
                root = _root(session, d, doc)
                current, snap = _located(session, d, root, doc, result)
                options = folders.choices(root, payload.get("folder") if write and isinstance(payload.get("folder"), str) else hint)
                if not options and (write or not hint.strip()):
                    raise HTTPException(409, "Aucun dossier accessible. Vérifiez le dossier de travail.")
                if write:
                    return _confirm(session, d, item, doc, root, result, state, current, snap, options, payload)
                folder, name = _proposal(session, d, doc, current, options)
                result.update(allowed=True, folder=folder, filename=name, folders=options,
                              token=_token((_identity(item), _identity(doc), current, snap)))
                return result
        except HTTPException as exc:
            if write:
                raise
            result["reason"] = exc.detail
        except (files.RelocationError, OSError, ValueError) as exc:
            reason = str(exc) if isinstance(exc, files.RelocationError) else _UNAVAILABLE
            if isinstance(exc, index.DuplicateCheckIncomplete):
                reason = ("Un autre poste signale une copie. Attendez la synchronisation et réessayez."
                          if "autre poste" in str(exc) else
                          "Vérification incomplète. Attendez la synchronisation de l’archive et réessayez.")
            if write:
                uncertain = isinstance(exc, files.RelocationError) and exc.uncertain
                raise HTTPException(503 if uncertain else 409, reason) from None
            result["reason"] = reason
        return result

    @router.get("/api/v1/documents/{doc_id}/relocation")
    def preview(doc_id: int, request: Request, response: Response, hint: str = "", session=database):
        local(request)
        response.headers["Cache-Control"] = "no-store"
        return run(session, doc_id, hint=hint)

    @router.post("/api/v1/documents/{doc_id}/relocation")
    def confirm(doc_id: int, request: Request, payload: dict, session=database):
        local(request)
        return run(session, doc_id, payload=payload)

    app.router.routes[0:0] = router.routes
