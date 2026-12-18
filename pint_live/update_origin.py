"""Mark a fresh staging file as an Internet download before exposing it."""

import ctypes
import os
import sys
import time
from pathlib import Path


def _quarantine(path: Path) -> None:
    # Python's os.setxattr is Linux-only. Use the Darwin sys/xattr.h API
    # on the same open file for both the write and the read-back.
    libc = ctypes.CDLL(None, use_errno=True)
    args = (ctypes.c_int, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t,
            ctypes.c_uint32, ctypes.c_int)
    libc.fsetxattr.argtypes = libc.fgetxattr.argtypes = args
    libc.fgetxattr.restype = ctypes.c_ssize_t

    # Downloaded by an unsandboxed app, with no user approval to launch.
    value = f"0081;{int(time.time()):x};PiNT Live;".encode("ascii")
    name = b"com.apple.quarantine"
    xattr_create = 0x0002  # Never replace an existing quarantine mark.
    with path.open("rb") as stream:
        fd = stream.fileno()
        if libc.fsetxattr(fd, name, value, len(value), 0, xattr_create) != 0:
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error))
        result = ctypes.create_string_buffer(len(value))
        size = libc.fgetxattr(fd, name, result, len(result), 0, 0)
        if size != len(value) or result.raw != value:
            raise OSError("Could not verify macOS quarantine.")


def mark_download(path: Path, source_url: str) -> None:
    """Require OS download metadata on the verified file or raise OSError."""
    if sys.platform == "darwin":
        _quarantine(path)
    elif sys.platform == "win32":
        # Mark of the Web. Record only the original public release URL.
        if not source_url.isascii() or not source_url.isprintable():
            raise OSError("Invalid download URL.")
        value = f"[ZoneTransfer]\r\nZoneId=3\r\nHostUrl={source_url}\r\n".encode("ascii")
        zone = Path(f"{path}:Zone.Identifier")
        with zone.open("xb") as stream:
            stream.write(value)
        if zone.read_bytes() != value:
            raise OSError("Could not verify the Windows Internet zone.")
    else:
        raise OSError("Unsupported download platform.")
