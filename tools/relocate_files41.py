"""Move one confirmed archive file without copying, deleting or replacing another file."""
import ctypes
import hashlib
import os
import re
import stat
import sys
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path


class RelocationError(Exception):
    def __init__(self, code, message, uncertain=False):
        super().__init__(message)
        self.code = code
        self.uncertain = uncertain


@dataclass(frozen=True)
class Snapshot:
    root_id: tuple
    file_id: tuple
    size: int
    sha256: str
    root: str
    source: str
    mtime_ns: int


def _unsafe():
    raise RelocationError("unsafe_path", "Ce chemin ne permet pas un déplacement sûr dans cette archive.")


def _changed():
    raise RelocationError("source_changed", "Le document a changé ou est inaccessible. Vérifiez la copie.")


def _stale():
    raise RelocationError("archive_changed", "Le dossier de travail a changé. Vérifiez le classement.")


def _relative(value):
    if not isinstance(value, (str, Path)):
        _unsafe()
    parts = str(value).replace("\\", "/").split("/")
    for part in parts:
        if (not part or part[-1] in ". " or part != part.strip() or part.casefold() == "docpilot-partage"
                or re.search(r'[:*?"<>|\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]', part)
                or re.fullmatch(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³]",
                                part.split(".")[0].rstrip(), flags=re.IGNORECASE)):
            _unsafe()
    result = Path(*parts)
    if result.anchor or not re.fullmatch(r"\.[A-Za-z0-9]{1,12}", result.suffix):
        _unsafe()
    return result


def _identity(info):
    if not info.st_ino:
        _unsafe()
    return info.st_dev, info.st_ino


def _safe_stat(path, directory=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        if directory:
            raise RelocationError("folder_missing", "Ce dossier est absent. Vérifiez la destination.") from None
        _changed()
    attributes = getattr(info, "st_file_attributes", 0)
    # Windows Cloud Files may retain their non-surrogate cloud tag after hydration.
    # Refuse redirects, mount points, junctions and all unknown reparse points.
    if (stat.S_ISLNK(info.st_mode) or
            (attributes & 0x400 and (getattr(info, "st_reparse_tag", 0) & 0xFFFF0FFF) != 0x9000001A)):
        _unsafe()
    if directory:
        if not stat.S_ISDIR(info.st_mode):
            _unsafe()
    elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        _unsafe()
    return info


if os.name == "nt":
    import msvcrt
    from ctypes import wintypes as win

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _create = _kernel.CreateFileW
    _create.argtypes = [win.LPCWSTR, win.DWORD, win.DWORD, ctypes.c_void_p, win.DWORD, win.DWORD, win.HANDLE]
    _create.restype = win.HANDLE
    _close = _kernel.CloseHandle
    _close.argtypes = [win.HANDLE]
    _close.restype = win.BOOL
    _set = _kernel.SetFileInformationByHandle
    _set.argtypes = [win.HANDLE, ctypes.c_int, ctypes.c_void_p, win.DWORD]
    _set.restype = win.BOOL

    class _RenameInfo(ctypes.Structure):
        _fields_ = [("Flags", win.DWORD), ("RootDirectory", win.HANDLE),
                    ("FileNameLength", win.DWORD), ("FileName", win.WCHAR)]

    def _windows_open(stack, path, mode):
        # Pin directories against rename. A source handle excludes writes and
        # deletion until the database commits or the reverse rename completes.
        access, share, flags = {
            "directory": (0x80, 3, 0x02000000 | 0x00200000),
            "source": (0x80000000 | 0x10000, 1, 0),
            "read": (0x80000000, 7, 0),
        }[mode]
        handle = _create(str(path), access, share, None, 3, flags, None)
        if handle == win.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        if mode == "directory":
            stack.callback(_close, handle)
            return handle
        try:
            fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
        except OSError:
            _close(handle)
            raise
        stack.callback(os.close, fd)
        return fd

    def _windows_rename(fd, destination):
        encoded = str(destination).encode("utf-16-le")
        length = ctypes.sizeof(_RenameInfo) + len(encoded)
        buffer = ctypes.create_string_buffer(length)
        info = _RenameInfo.from_buffer(buffer)
        # FileRenameInfo, ReplaceIfExists FALSE, absolute target on the same volume.
        info.FileNameLength = len(encoded)
        ctypes.memmove(ctypes.addressof(info) + _RenameInfo.FileName.offset, encoded, len(encoded))
        if not _set(msvcrt.get_osfhandle(fd), 3, buffer, length):
            raise ctypes.WinError(ctypes.get_last_error())


class _Archive:
    def __init__(self, stack, root):
        self.stack = stack
        self.root = Path(root)
        if (not self.root.is_absolute() or not self.root.name or ".." in self.root.parts
                or str(root).startswith(("\\\\?\\", "\\\\.\\"))):
            _unsafe()
        self.folders = {}
        self.root_id = None
        self.pin(self.root)
        self.root_id = self.folders[self.root][0]

    def pin(self, path):
        for folder in (*reversed(path.parents), path):
            if folder in self.folders:
                continue
            before = _identity(_safe_stat(folder, directory=True))
            if self.root_id is not None and before[0] != self.root_id[0]:
                _unsafe()
            if os.name == "nt":
                handle = _windows_open(self.stack, folder, "directory")
            else:
                flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
                handle = (os.open(folder.name, flags, dir_fd=self.folders[folder.parent][1])
                          if folder.name else os.open(folder, flags))
                self.stack.callback(os.close, handle)
                if _identity(os.fstat(handle)) != before:
                    _stale()
            self.folders[folder] = before, handle

    def check(self, check_root=None):
        if check_root is not None and not check_root():
            _stale()
        for folder, (identity, _) in self.folders.items():
            if _identity(_safe_stat(folder, directory=True)) != identity:
                _stale()

    def open(self, stack, path, moving=False):
        before = _safe_stat(path)
        if _identity(before)[0] != self.root_id[0]:
            _unsafe()
        if os.name == "nt":
            fd = _windows_open(stack, path, "source" if moving else "read")
        else:
            fd = os.open(path.name, os.O_NOFOLLOW | os.O_RDONLY | os.O_NONBLOCK,
                         dir_fd=self.folders[path.parent][1])
            stack.callback(os.close, fd)
        if _identity(os.fstat(fd)) != _identity(before):
            _changed()
        return fd

    def snapshot(self, path, fd, digest, size):
        start = os.fstat(fd)
        if (not stat.S_ISREG(start.st_mode) or start.st_nlink != 1 or
                (size is not None and (type(size) is not int or size != start.st_size)) or
                not isinstance(digest, str) or not re.fullmatch("[0-9a-fA-F]{64}", digest)):
            _changed()
        os.lseek(fd, 0, os.SEEK_SET)
        hashed = hashlib.sha256()
        remaining = start.st_size
        while remaining:
            block = os.read(fd, min(1024 * 1024, remaining))
            if not block:
                _changed()
            hashed.update(block)
            remaining -= len(block)
        if os.read(fd, 1) or hashed.hexdigest() != digest.lower():
            _changed()
        for info in (os.fstat(fd), _safe_stat(path)):
            if (_identity(info) != _identity(start) or info.st_size != start.st_size or
                    info.st_mtime_ns != start.st_mtime_ns or info.st_nlink != 1):
                _changed()
        return Snapshot(self.root_id, _identity(start), start.st_size, hashed.hexdigest(),
                        str(self.root), path.relative_to(self.root).as_posix(), start.st_mtime_ns)

    def verify(self, path, expected):
        with ExitStack() as stack:
            fd = self.open(stack, path)
            actual = self.snapshot(path, fd, expected.sha256, expected.size)
            if actual.file_id != expected.file_id:
                _changed()


def _rename(archive, fd, old, new):
    if os.name == "nt":
        _windows_rename(fd, new)
        return
    # Neither os.rename nor shutil.move provides a no-replace guarantee on Unix.
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        call, flags = getattr(libc, "renameatx_np", None), 4  # RENAME_EXCL
    else:
        call, flags = getattr(libc, "renameat2", None), 1  # RENAME_NOREPLACE
    if call is None:
        _unsafe()
    call.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    call.restype = ctypes.c_int
    if call(archive.folders[old.parent][1], os.fsencode(old.name),
            archive.folders[new.parent][1], os.fsencode(new.name), flags):
        number = ctypes.get_errno()
        raise OSError(number, os.strerror(number))


def _vacant(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return
    raise FileExistsError()


def _error(exc):
    if isinstance(exc, RelocationError):
        return exc
    if isinstance(exc, FileExistsError):
        return RelocationError("file_exists", "Un fichier porte déjà ce nom. Choisissez un autre nom.")
    return RelocationError("move_failed", "Déplacement impossible. Vérifiez le dossier et les droits d’accès.")


def source_size(root, source):
    """Inspect metadata only. The bounded archive verifier handles Drive hydration."""
    with ExitStack() as stack:
        archive = _Archive(stack, root)
        path = archive.root / _relative(source)
        archive.pin(path.parent)
        info = _safe_stat(path)
        archive.check()
        return info.st_size


def inspect_source(root, source, expected_sha256, expected_size=None):
    try:
        with ExitStack() as stack:
            archive = _Archive(stack, root)
            path = archive.root / _relative(source)
            archive.pin(path.parent)
            fd = archive.open(stack, path)
            result = archive.snapshot(path, fd, expected_sha256, expected_size)
            archive.check()
            return result
    except (TypeError, ValueError, OSError) as exc:
        raise _error(exc) from None


def relocate(root, source, destination, expected_sha256, expected_size, *,
             commit, rollback, snapshot=None, check_root=None):
    """Caller verifies uniqueness and user confirmation. Callbacks take no arguments."""
    attempted = committing = False
    with ExitStack() as stack:
        try:
            old, new = _relative(source), _relative(destination)
            if old.suffix.casefold() != new.suffix.casefold():
                raise RelocationError("invalid_extension", "Conservez le format du document d’origine.")
            if type(expected_size) is not int or expected_size < 0:
                _changed()
            archive = _Archive(stack, root)
            if snapshot is not None:
                if not isinstance(snapshot, Snapshot) or snapshot.root_id != archive.root_id or snapshot.root != str(archive.root):
                    _stale()
                if snapshot.source != old.as_posix():
                    _changed()
            old, new = archive.root / old, archive.root / new
            archive.pin(old.parent)
            archive.pin(new.parent)
            archive.check(check_root)
            _vacant(new)
            fd = archive.open(stack, old, moving=True)
            archive.check(check_root)
            before = archive.snapshot(old, fd, expected_sha256, expected_size)
            if snapshot is not None and before != snapshot:
                _changed()
            archive.check()
            attempted = True
            _rename(archive, fd, old, new)
            archive.check(check_root)
            archive.verify(new, before)
            _vacant(old)
            archive.check()
            committing = True
            if commit() is False:
                raise RuntimeError("Commit refused")
            return new
        except Exception as exc:  # noqa: BLE001 - callbacks may fail with any database driver exception.
            failure = _error(exc)
            try:
                uncertain = rollback() is False
            except Exception:  # noqa: BLE001 - still attempt to restore the unique copy.
                uncertain = True
            if attempted:
                try:
                    # Even a failed network call may have performed the rename.
                    archive.check()
                    try:
                        _vacant(old)
                    except FileExistsError:
                        archive.verify(old, before)
                        if not committing:
                            try:
                                _vacant(new)
                            except FileExistsError as collision:
                                failure = _error(collision)
                    else:
                        archive.verify(new, before)
                        _rename(archive, fd, new, old)
                        archive.check()
                        archive.verify(old, before)
                except Exception:  # noqa: BLE001 - never blindly retry an unconfirmed move.
                    uncertain = True
            if uncertain:
                raise RelocationError("relocation_uncertain",
                                      "Emplacement non confirmé. Vérifiez les deux dossiers avant tout nouvel essai.",
                                      True) from None
            if committing:
                raise RelocationError("commit_failed", "Enregistrement impossible. Le fichier a retrouvé sa place.") from None
            raise failure from None
