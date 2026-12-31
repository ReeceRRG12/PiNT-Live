"""Complete a local file before replacing the user's earlier result."""

import os
import secrets
import shutil
from contextlib import contextmanager, suppress
from pathlib import Path

from pint_live.workspace_files import ensure_plain_destination


@contextmanager
def pending_output(path: Path):
    # Keep the stream open for the writer, then close it before replacing on Windows.
    ensure_plain_destination(path)
    # A temporary file made private to this account would stay private once renamed,
    # and nobody else could open a report saved to a shared folder.
    pending = path.with_name("tmp" + secrets.token_hex(8))
    stream = open(pending, "x+b")
    try:
        with stream:
            yield stream
        ensure_plain_destination(path)
        if os.name != "nt":
            with suppress(OSError):     # A new file has no earlier permissions to keep.
                shutil.copymode(path, pending)
        pending.replace(path)
    except BaseException:
        pending.unlink(missing_ok=True)
        raise
