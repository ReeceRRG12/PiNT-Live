"""Complete a local file before replacing the user's earlier result."""

from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

from pint_live.workspace_files import ensure_plain_destination


@contextmanager
def pending_output(path: Path):
    # Keep the stream open for the writer, then close it before replacing on Windows.
    ensure_plain_destination(path)
    stream = NamedTemporaryFile(dir=path.parent, delete=False)
    pending = Path(stream.name)
    try:
        with stream:
            yield stream
        ensure_plain_destination(path)
        pending.replace(path)
    except BaseException:
        pending.unlink(missing_ok=True)
        raise
