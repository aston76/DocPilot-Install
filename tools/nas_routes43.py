"""Build the beta 43 workspace and folder modules from the original release sources."""
from build_beta37 import HERE, replace_one
from build_beta37 import workspace_source as _workspace37

_PATHS = r'''def archive_company(path):
    # Windows stores both server and share in the drive of an UNC path.
    # For a direct share the parent has an empty name, unlike a nested share.
    parent = PureWindowsPath(path).parent
    if parent.name:
        return parent.name
    if parent.drive.startswith("\\\\") and not parent.drive.startswith(("\\\\?", "\\\\.")):
        return parent.drive.rsplit("\\", 1)[-1]
    return ""


def _company_archive(path):
    value = PureWindowsPath(path)
    return (value.is_absolute() and ".." not in value.parts
            and key(value.name) == key(LEAF)
            and archive_company(value).casefold() == DRIVE_COMPANY.casefold())


def _legacy_share(path):
    # A saved SMB alias or mapped drive may disappear after a network change.
    # Never use an unrecognised address for a newly discovered SMB connection.
    value = PureWindowsPath(path)
    if not _company_archive(value):
        return False
    return (value.drive.startswith("\\\\") and not value.drive.startswith(("\\\\?", "\\\\.")) or
            (len(value.drive) == 2 and value.drive.casefold() != PureWindowsPath(_drive_archive()).drive.casefold()))
'''


def workspace_source():
    source = _workspace37()
    source = replace_one(source, "key(root.parent.name)!=key(company)", "key(archive_company(root))!=key(company)")
    source = replace_one(source, "'company':candidate.parent.name", "'company':archive_company(candidate)")
    source = replace_one(source, "or Path(root).parent.name", "or archive_company(root)")
    source = replace_one(source, '''def _company_archive(path):
    parts = PureWindowsPath(path).parts
    return len(parts) >= 3 and key(parts[-1]) == key(LEAF) and parts[-2].casefold() == DRIVE_COMPANY.casefold()
''', _PATHS)
    source = replace_one(source, "if host.casefold() == DRIVE_HOST.casefold():",
                         'if host.casefold() in (DRIVE_HOST.casefold(), DRIVE_HOST.casefold() + ".local"):')
    source = replace_one(source, '''    choices = [] if preferred else _mapped_choices()
    if not preferred and _verified_mapping and _verified_mapping in _mapping_roots:
        preferred = _verified_mapping
        choices = []
    if preferred and identity(preferred, company):
        selected, mode = preferred, "Réseau direct"''', '''    choices = []
    direct = preferred and identity(preferred, company)
    if not direct:
        choices = _mapped_choices()
        paired = _verified_mapping
        if (paired and paired in _mapping_roots and _network_archive(paired)
                and not _same_path(paired, preferred) and identity(paired, company)):
            preferred, direct, choices = paired, True, []
    if direct:
        selected, mode = preferred, "Réseau direct"''')
    source = replace_one(source, '''                and (_same_path(current, _drive_archive()) or _network_archive(current))):''',
                         '''                and (_same_path(current, _drive_archive()) or _network_archive(current)
                     or (_legacy_share(current) and not identity(current, catalogue["company"])))):''')
    return source


def folders_source():
    source = (HERE / "folders41.py").read_text(encoding="utf-8")
    return replace_one(source, "workspace.key(root.parent.name)", "workspace.key(workspace.archive_company(root))")
