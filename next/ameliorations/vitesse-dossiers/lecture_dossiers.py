"""Append to supplier_index. Share a verified directory view within one read only."""
import sys as _scope_sys
from functools import wraps as _scope_wraps


_install_supplier_index = install


def _install_read_scopes(folders, archive, docs, companies, workspace):
    # The three operations below run synchronously. A thread-local scope cannot
    # escape with copy_context() into the scanner or a delayed SMB probe.
    local = threading.local()
    original_catalogue = archive.catalogue

    def catalogue():
        state = getattr(local, "current", None)
        if state is None:
            return original_catalogue()
        selected = companies._company.get()
        workspace_state = workspace._state
        if not workspace_state.get("ready"):
            return original_catalogue()
        key = (selected, workspace_state.get("root"))
        snapshots = state[2]
        cached = snapshots.get(key)
        if cached:
            record, cache_key, marker = cached
            with folders._LOCK:
                if folders._CACHE.get(cache_key) is marker and time.monotonic() < marker[0]:
                    return record
            snapshots.pop(key, None)

        record = original_catalogue()
        if not record or not record.get("root") or not record.get("entries"):
            return record
        # Respect the existing folder cache expiration and its invalidation
        # on forced refresh. An incomplete walk must never suppress a retry.
        cache_key = (Path(record["root"]), record.get("company"), selected)
        with folders._LOCK:
            marker = folders._CACHE.get(cache_key)
            if marker and marker[1][1] and time.monotonic() < marker[0]:
                snapshots[key] = record, cache_key, marker
        return record

    def scoped(fn, operation):
        @_scope_wraps(fn)
        def read(session, doc, *args, **kwargs):
            previous = getattr(local, "current", None)
            if (operation == "_refresh_proposal" and previous is not None
                    and previous[0] is session and previous[1] is doc):
                return fn(session, doc, *args, **kwargs)
            local.current = (session, doc, {})
            try:
                return fn(session, doc, *args, **kwargs)
            finally:
                local.current = previous
        return read

    archive.catalogue = catalogue
    # No scope around upload, reanalysis, validation, duplicate verification,
    # automatic attempts, or any storage operation. Fresh checks run as before.
    for name in ("_apply_decision", "_refresh_proposal", "_to_out"):
        setattr(docs, name, scoped(getattr(docs, name), name))


def install(folders, archive):
    if getattr(archive, "_indexed_suppliers", False):
        return
    _install_supplier_index(folders, archive)
    docs = _scope_sys.modules.get("app.api.documents")
    if docs is not None:
        import docpilot_companies
        import docpilot_workspace
        _install_read_scopes(folders, archive, docs, docpilot_companies, docpilot_workspace)
