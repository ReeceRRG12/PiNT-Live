"""Live's own OpenSSH known_hosts file. Only the UI can approve a key."""

from __future__ import annotations

import base64
import hashlib
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

import paramiko

from pint_live import update_settings

_HOST = r"[\w.:%-]+"
_ADDRESS = re.compile(rf"(?:{_HOST}|\[{_HOST}\]:[0-9]+)")
_READ_FAILED = "Could not read PiNT Live's known_hosts file. Check the file and its permissions."
_STALE = "The saved SSH host keys changed during the poll. Retry and check the fingerprints again."


@dataclass(frozen=True)
class KeyReview:
    address: str
    key: paramiko.PKey
    previous: paramiko.PKey | None
    revision: bytes


class HostKeyError(paramiko.SSHException):
    """Netmiko closes the SSH transport when the key policy raises SSHException."""

    def __init__(self, message: str, review: KeyReview | None = None):
        super().__init__(message)
        self.review = review


def _path() -> Path:
    return update_settings._path().with_name("known_hosts")


def _read() -> tuple[dict[str, paramiko.PKey], str, bytes]:
    # HostKeys.load silently skips some malformed records. That could turn a
    # changed key into a first connection. Accept only exact names and keys.
    try:
        path = _path()
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            if path.is_symlink():
                raise
            data = b""
        text = data.decode("utf-8")
        keys = {}
        for line in text.splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            names, kind, encoded, *_ = line.split()
            key = paramiko.PKey.from_type_string(kind, base64.b64decode(encoded, validate=True))
            if key.get_name() != kind or key.get_base64() != encoded:
                raise ValueError("Invalid SSH key")
            for name in names.lower().split(","):
                if not _ADDRESS.fullmatch(name) or name in keys:
                    raise ValueError("Invalid or duplicate SSH host")
                keys[name] = key
        return keys, text, hashlib.sha256(data).digest()
    except Exception as exc:
        # Key decoders can also raise algorithm-specific errors.
        raise HostKeyError(_READ_FAILED) from exc


class HostKeyPolicy(paramiko.MissingHostKeyPolicy):
    """Check every server before authentication, including on a retry."""

    def __init__(self, host: str, port: int):
        if not re.fullmatch(_HOST, host):
            raise HostKeyError("Check the SSH address or host name.")
        self.address = host.lower() if port == 22 else f"[{host.lower()}]:{port}"
        keys, _, self.revision = _read()
        self.previous = keys.get(self.address)

    def disabled_algorithms(self) -> dict | None:
        if self.previous is None:
            return None
        # RSA SHA-2 and legacy ssh-rsa signatures use the same public key.
        allowed = {self.previous.get_name()}
        if "ssh-rsa" in allowed:
            allowed.update(("rsa-sha2-256", "rsa-sha2-512"))
        return {"keys": [name for name in paramiko.Transport._preferred_keys if name not in allowed]}

    def missing_host_key(self, client, hostname, key):
        if hostname.lower() != self.address:
            raise HostKeyError("The SSH address changed before login.")
        if key == self.previous:
            if _read()[0].get(self.address) != key:
                raise HostKeyError(_STALE)
            return
        review = KeyReview(self.address, key, self.previous, self.revision)
        reason = "SSH host key changed" if self.previous else "New SSH host key"
        raise HostKeyError(f"{reason}. Verify the fingerprint before logging in.", review)


def save_approved(reviews: list[KeyReview]) -> None:
    """Save a batch together, preserving comments, aliases and other ports."""
    if not reviews:
        return
    keys, text, revision = _read()
    approved = {}
    for review in reviews:
        name = review.address
        if (not _ADDRESS.fullmatch(name) or name in approved or revision != review.revision
                or keys.get(name) != review.previous):
            raise HostKeyError(_STALE)
        approved[name] = review.key

    lines = []
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            lines.append(line)
            continue
        names, record = line.split(maxsplit=1)
        keep = [name for name in names.split(",") if name.lower() not in approved]
        if keep:
            lines.append(line if names == ",".join(keep) else f"{','.join(keep)} {record}")
    for name, key in approved.items():
        lines.append(f"{name} {key.get_name()} {key.get_base64()}")

    try:
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
        pending = Path(temp.name)
        try:
            with temp:
                temp.write("\n".join(lines) + "\n")
            if _read()[2] != revision:
                raise HostKeyError(_STALE)
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)
    except OSError as exc:
        raise HostKeyError("Could not save PiNT Live's known_hosts file. Check folder permissions.") from exc
