"""Local encrypted copies. Never replace an existing destination or stage plaintext."""

import ctypes
import errno
import os
from pathlib import Path
import re
import secrets
import stat
import sys
from contextlib import contextmanager

from . import workspace_codec as codec
from .workspace_codec import WorkspaceError

_SUFFIX = ".pintlive"
_STAGE = re.compile(r"\.pint-[0-9a-f]{32}\.tmp")
_MINIMUM = codec.HEADER + codec.TAG
_MAXIMUM = _MINIMUM + codec.wire.MAX_BYTES
_LOCAL = "Choose a regular file in a local folder without links."
_EXISTS = "Choose a new filename. Existing files cannot be replaced."
_ALIAS = "That name is a link to another file. Choose a new filename."
_UNCERTAIN = ("Could not confirm the saved copy or clean up its staging file. "
              "Check the folder and verify the copy before retrying.")


class WorkspaceCancelled(WorkspaceError):
    """Cancellation observed before a save was committed or an open completed."""


class SaveUncertain(WorkspaceError):
    """Keep edits pending and warn even if cancellation was also requested."""


def _check(cancelled):
    if cancelled():
        raise WorkspaceCancelled("Workspace operation cancelled.")


def _darwin_local(fd):
    # Darwin sys/mount.h. fstatvfs does not promise to expose MNT_LOCAL.
    class StatFS(ctypes.Structure):
        _fields_ = [
            ("sizes", ctypes.c_uint32 * 2), ("counts", ctypes.c_uint64 * 5),
            ("fsid", ctypes.c_int32 * 2), ("owner", ctypes.c_uint32),
            ("type", ctypes.c_uint32), ("flags", ctypes.c_uint32),
            ("subtype", ctypes.c_uint32), ("names", ctypes.c_char * (16 + 2 * 1024)),
            ("extensions", ctypes.c_uint32 * 8),
        ]

    libc = ctypes.CDLL(None)
    query = getattr(libc, "fstatfs$INODE64", None) or libc.fstatfs
    query.argtypes = (ctypes.c_int, ctypes.POINTER(StatFS))
    data = StatFS()
    return query(fd, ctypes.byref(data)) == 0 and bool(data.flags & 0x1000)


def _windows_local(path):
    # Reject UNC, device and drive-relative names before touching the filesystem.
    if (not path.is_absolute() or len(path.drive) != 2 or path.drive[1] != ":"
            or any(":" in p or p.endswith((" ", ".")) for p in path.parts[1:])):
        return False
    if (os.path.isreserved(path) if hasattr(os.path, "isreserved") else Path(path.name).is_reserved()):
        return False
    kernel = ctypes.WinDLL("kernel32")
    root = ctypes.c_wchar_p(path.anchor)
    if kernel.GetDriveTypeW(root) not in (2, 3):  # removable or fixed
        return False
    filesystem = ctypes.create_unicode_buffer(64)
    return (kernel.GetVolumeInformationW(root, None, 0, None, None, None,
                                         filesystem, len(filesystem))
            and filesystem.value == "NTFS")


def _windows_open(path, create):
    """Open the entry itself. Give a new file a protected owner-only DACL at creation."""
    import msvcrt
    from ctypes import wintypes as w

    class Attributes(ctypes.Structure):
        _fields_ = [("length", w.DWORD), ("descriptor", w.LPVOID), ("inherit", w.BOOL)]

    kernel = ctypes.WinDLL("kernel32")
    open_file = kernel.CreateFileW
    open_file.restype = w.HANDLE
    open_file.argtypes = (w.LPCWSTR, w.DWORD, w.DWORD, ctypes.POINTER(Attributes),
                          w.DWORD, w.DWORD, w.HANDLE)
    descriptor = w.LPVOID()
    attrs = None
    if create:
        convert = ctypes.WinDLL("advapi32").ConvertStringSecurityDescriptorToSecurityDescriptorW
        if not convert(ctypes.c_wchar_p("D:P(A;;FA;;;OW)"), 1, ctypes.byref(descriptor), None):
            raise OSError
        attrs = Attributes(ctypes.sizeof(Attributes), descriptor, False)
    try:
        # GENERIC_READ (+ WRITE), CREATE_NEW or OPEN_EXISTING, OPEN_REPARSE_POINT.
        handle = open_file(str(path), 0xC0000000 if create else 0x80000000,
                           0 if create else 1, ctypes.byref(attrs) if create else None,
                           1 if create else 3, 0x00200000, None)
    finally:
        if descriptor:
            kernel.LocalFree(descriptor)
    if handle == w.HANDLE(-1).value:
        raise OSError
    try:
        return msvcrt.open_osfhandle(handle, os.O_BINARY | (os.O_RDWR if create else os.O_RDONLY))
    except BaseException:
        kernel.CloseHandle(w.HANDLE(handle))
        raise


def _linked(info):
    return (stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _location(path):
    path = Path(path)
    if (not path.name or ".." in path.parts or str(path).startswith(("//", "\\\\"))
            or "\x00" in str(path)):
        raise WorkspaceError(_LOCAL)
    if os.name == "nt" and not _windows_local(path):
        raise WorkspaceError(_LOCAL)
    path = path.absolute()
    if sys.platform == "darwin":
        if path.parts[1] in ("Network", "net"):
            raise WorkspaceError(_LOCAL)
        # The system aliases used by macOS temporary directories.
        if path.parts[1] in ("var", "tmp"):
            path = Path("/private", *path.parts[1:])
    for parent in reversed(path.parents):
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or _linked(info):
            raise WorkspaceError(_LOCAL)
    return path, info


@contextmanager
def _folder(path):
    path, original = _location(path)
    if os.name == "nt":
        yield path, None, original
        return
    # Darwin rejects O_NOFOLLOW_ANY combined with O_NOFOLLOW.
    no_links = getattr(os, "O_NOFOLLOW_ANY", os.O_NOFOLLOW)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | no_links)
    try:
        if (not os.path.samestat(original, os.fstat(fd))
                or sys.platform == "darwin" and not _darwin_local(fd)):
            raise WorkspaceError(_LOCAL)
        yield path, fd, original
    finally:
        os.close(fd)


def _entry(path, folder):
    return path if folder is None else path.name


def _stat(path, folder):
    return os.stat(_entry(path, folder), dir_fd=folder, follow_symlinks=False)


def _open(path, folder, create=False):
    if os.name == "nt":
        fd = _windows_open(path, create)
    else:
        flags = os.O_RDWR | os.O_CREAT | os.O_EXCL if create else os.O_RDONLY
        fd = os.open(_entry(path, folder), flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=folder)
    return os.fdopen(fd, "w+b" if create else "rb", buffering=0)


def _regular(info, links=1):
    if not stat.S_ISREG(info.st_mode) or _linked(info) or info.st_nlink != links:
        raise WorkspaceError(_LOCAL)


def _unchanged(before, after, links=1):
    _regular(after, links)
    if (not os.path.samestat(before, after) or before.st_size != after.st_size
            or before.st_mtime_ns != after.st_mtime_ns):
        raise WorkspaceError("The file changed. Choose another copy.")


def _links(path, folder, info):
    """An interrupted save can leave Live's own staging name on a good copy."""
    if info.st_nlink == 2:
        for name in os.listdir(path.parent if folder is None else folder):
            if _STAGE.fullmatch(name) and os.path.samestat(info, _stat(path.with_name(name), folder)):
                return 2
    return 1


def _read(path, folder, original, *, prefix=False, links=1):
    _regular(original, links)
    if not prefix and not _MINIMUM < original.st_size <= _MAXIMUM:
        raise WorkspaceError("Invalid workspace length.")
    with _open(path, folder) as stream:
        _unchanged(original, os.fstat(stream.fileno()), links)
        data = stream.read(len(codec.MAGIC) if prefix else original.st_size + 1)
        _unchanged(original, os.fstat(stream.fileno()), links)
    _unchanged(original, _stat(path, folder), links)
    expected = min(original.st_size, len(codec.MAGIC)) if prefix else original.st_size
    if len(data) != expected:
        raise WorkspaceError("Could not read the complete file.")
    return data


def read_workspace(path: Path, passphrase: str, *, cancelled=lambda: False) -> dict:
    """Read a single bounded local file. Never try a plaintext decoder."""
    _check(cancelled)
    try:
        with _folder(path) as (source, folder, _):
            info = _stat(source, folder)
            envelope = _read(source, folder, info, links=_links(source, folder, info))
    except (OSError, ValueError, MemoryError, NotImplementedError):
        pass
    else:
        _check(cancelled)
        result = codec.unlock(envelope, passphrase)
        _check(cancelled)
        return result
    raise WorkspaceError("Cannot read this workspace. Check the local file and permissions.")


def ensure_plain_destination(path: Path) -> None:
    """Check just before replacing a JSON or Excel destination in a trusted folder."""
    destination = Path(path)
    if (destination.name.rstrip(" .").casefold().endswith(_SUFFIX)
            or os.name == "nt" and ":" in destination.name):
        raise WorkspaceError("Use a different filename for plaintext exports.")
    # Ordinary JSON and Excel still work on volumes that cannot publish encrypted
    # files. Check the actual leaf, including its identity and any renamed header.
    try:
        try:
            info = destination.lstat()
        except FileNotFoundError:
            return
        # Either end of a link could be somebody's encrypted copy.
        if stat.S_ISLNK(info.st_mode) or stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
            raise WorkspaceError(_ALIAS)
        header = _read(destination, None, info, prefix=True)
        if header and codec.MAGIC.startswith(header):
            raise WorkspaceError("Cannot replace an encrypted workspace with a plaintext export.")
        return
    except (OSError, ValueError, MemoryError, NotImplementedError):
        pass
    raise WorkspaceError("Cannot verify this export destination. Choose another file.")


def _sync_folder(fd):
    if fd is not None:
        try:
            os.fsync(fd)
        except OSError as exc:
            if exc.errno not in (errno.EINVAL, errno.ENOTSUP):
                raise


def _remove_stage(stage, folder, identity):
    try:
        if os.path.samestat(identity, _stat(stage, folder)):
            os.unlink(_entry(stage, folder), dir_fd=folder)
            return
    except OSError:
        pass
    raise SaveUncertain(_UNCERTAIN)


def _publish(destination, folder, parent, envelope, passphrase, cancelled):
    # POSIX writes are relative to the pinned directory. Recheck the Windows
    # path after derivation, before opening any staging file.
    if folder is None and not os.path.samestat(parent, _location(destination)[1]):
        raise WorkspaceError(_LOCAL)
    stage = destination.with_name(".pint-" + secrets.token_hex(16) + ".tmp")
    identity = None
    try:
        with _open(stage, folder, create=True) as stream:
            try:
                identity = os.fstat(stream.fileno())
            except OSError:
                raise SaveUncertain(_UNCERTAIN) from None
            _regular(identity)
            if os.name != "nt" and identity.st_mode & 0o077:
                raise WorkspaceError(_LOCAL)
            if stream.write(envelope) != len(envelope):
                raise OSError
            stream.flush()
            os.fsync(stream.fileno())
        # Windows may finalise the write timestamp only when the handle closes.
        written = _stat(stage, folder)
        if not os.path.samestat(identity, written) or written.st_size != len(envelope):
            raise WorkspaceError("Could not verify the staged encrypted copy.")
        _check(cancelled)
        staged = _read(stage, folder, written)
        if staged != envelope:
            raise WorkspaceError("Could not verify the staged encrypted copy.")
        del envelope
        codec.unlock(staged, passphrase)
        _check(cancelled)
        if not os.path.samestat(parent, _location(destination)[1]):
            raise WorkspaceError(_LOCAL)
        _unchanged(written, _stat(stage, folder))
        # Commit point. A competing creator wins without losing their file.
        if folder is None:
            os.link(stage, destination)
        else:
            os.link(stage.name, destination.name, src_dir_fd=folder, dst_dir_fd=folder,
                    follow_symlinks=False)
    finally:
        if identity is not None:
            _remove_stage(stage, folder, identity)
    try:
        _sync_folder(folder)
        _unchanged(written, _stat(destination, folder))
        if os.path.samestat(parent, _location(destination)[1]):
            return
    except (WorkspaceError, OSError, ValueError, MemoryError):
        pass
    raise SaveUncertain(_UNCERTAIN)


def write_workspace(path: Path, passphrase: str, confirmation: str, *,
                    poll=None, targets=None, cancelled=lambda: False) -> Path:
    """Create and authenticate a fresh encrypted copy before atomic publication."""
    _check(cancelled)
    if Path(path).suffix.casefold() != _SUFFIX:
        raise WorkspaceError("Choose a new .pintlive filename.")
    try:
        with _folder(path) as (destination, folder, parent):
            try:
                _stat(destination, folder)
            except FileNotFoundError:
                pass
            else:
                raise WorkspaceError(_EXISTS)
            envelope = codec.seal(passphrase, confirmation, poll=poll, targets=targets)
            _check(cancelled)
            _publish(destination, folder, parent, envelope, passphrase, cancelled)
        return Path(path)
    except FileExistsError:
        message = _EXISTS
    except (OSError, ValueError, MemoryError, NotImplementedError):
        message = "Could not save an encrypted copy. Check free space and local folder permissions."
    raise WorkspaceError(message)
