"""Generate the beta 44 Windows route and local filing modules."""
from build_beta37 import HERE, replace_one
from nas_routes43 import workspace_source as workspace43

_PROBE = '''
def _writable_drive(root):
    # Test the exact archive, never a provisional SMB path or an arbitrary
    # catalogue entry. Windows TemporaryFile requests delete-on-close.
    import tempfile
    path = Path(root)
    if not _same_path(path, _drive_archive()) or path.resolve(strict=True) != path:
        return False
    with tempfile.TemporaryFile(dir=path, prefix=".docpilot-", suffix=".tmp") as probe:
        if probe.write(b"1") != 1:
            return False
        probe.flush()
    return True


def _drive_ready(root, company):
    if key(company) != key(DRIVE_COMPANY) or not identity(root, company):
        return False
    try:
        return bounded(lambda: _writable_drive(root))
    except (OSError, RuntimeError, ValueError):
        return False


'''


def workspace_source():
    source = replace_one(workspace43(), "def _route(session, d, catalogue):",
                         _PROBE + "def _route(session, d, catalogue):")
    source = replace_one(source, "    from docpilot_local_filing import interrupted\n    current",
                         "    current")
    source = replace_one(source, "elif identity(local_root, company) and not interrupted(local_root):",
                         "elif _drive_ready(local_root, company):")
    source = replace_one(source, "Partage inaccessible et Synology Drive indisponible.",
                         "Partage inaccessible. Vérifiez le dossier Synology Drive et les droits d’écriture.")
    source = replace_one(source, """                from docpilot_local_filing import interrupted
                if not _same_path(root, _state.get('root')) or interrupted(root):""",
                         """                from docpilot_local_filing import interrupted, local_fallback
                if (not _same_path(root, _state.get('root'))
                        or (interrupted(root) and not local_fallback(root))):""")
    # Capture the route before releasing the operation lock. The browser
    # preview can be stale if SMB returns between preview and validation.
    source = replace_one(source, "            return await call_next(request)", """            response = await call_next(request)
            if (guarded and 200 <= response.status_code < 300
                    and request.url.path.endswith(('/validate','/quick-filing','/reclassify'))):
                response.headers['X-DocPilot-Route'] = (
                    'local' if _same_path(_state.get('root'), _drive_archive()) else 'direct')
            return response""")
    # Revalidate the destination even for a manual workspace selection and
    # concurrent requests. Do not silently change route after a failed write.
    return replace_one(source, "            return root.resolve()", """            if (_same_path(root, _drive_archive())
                    and not _drive_ready(root, catalogue.get('company'))):
                raise ValueError('Impossible d’écrire dans le dossier Synology Drive.')
            return root.resolve()""")


_FALLBACK = '''
def local_fallback(root):
    # Reuse the selected route. Reporting status must never write to the archive.
    import docpilot_workspace as w
    state = dict(w._state)
    return bool(state.get("ready") and state.get("synology")
                and w.key(state.get("company")) == w.key(w.DRIVE_COMPANY)
                and w._same_path(root, w._drive_archive())
                and w._same_path(root, state.get("root")))


'''


def local_source():
    source = (HERE / "beta35/local_filing.py").read_text(encoding="utf-8")
    source = replace_one(source, "def install(app):", _FALLBACK + "def install(app):")
    return replace_one(source, '''return {"interrupted": interrupted(root), "configured": bool(root)}''',
                       '''return {"interrupted": interrupted(root), "configured": bool(root),
                "local_fallback": local_fallback(root)}''')
