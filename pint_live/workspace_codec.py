"""Authenticated encrypted workspace envelope. No filenames or stored state."""
from contextlib import contextmanager
import hmac
import os
from threading import Lock

from pint_live import bounded_json as wire
from pint_live import workspace_schema as schema

try:
    from cryptography.exceptions import InvalidTag, UnsupportedAlgorithm, InternalError
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
except (ImportError, OSError):
    AESGCM = Argon2id = None

MAGIC = b"PINTWSP\x00"
PREFIX = MAGIC + b"\x01\x01"
HEADER = 38
TAG = 16
MAX_PASSWORD = 1024
_busy = Lock()


class WorkspaceError(Exception):
    """Only fixed messages may leave the public boundary."""


class Unsupported(WorkspaceError):
    pass


class InvalidData(WorkspaceError):
    pass


class CannotUnlock(WorkspaceError):
    pass


class Unavailable(WorkspaceError):
    pass


@contextmanager
def _operation():
    if not _busy.acquire(blocking=False):
        raise Unavailable("Another operation is running.")
    try:
        if AESGCM is None or Argon2id is None:
            raise Unavailable("Workspace encryption is unavailable.")
        yield
    finally:
        _busy.release()


def _password(text):
    if type(text) is str and 0 < len(text) <= MAX_PASSWORD:
        try:
            data = text.encode("utf-8")
            if len(data) <= MAX_PASSWORD:
                return data
        except UnicodeError:
            pass
    raise InvalidData("Invalid passphrase length or encoding.")


def _aead(secret, salt):
    kdf = Argon2id(salt=salt, length=32, memory_cost=65536, iterations=3, lanes=4)
    return AESGCM(kdf.derive(secret))


def _payload(data):
    try:
        obj = wire.decode(data)
        schema.validate(obj)
        return obj
    except (TypeError, ValueError, KeyError, OverflowError, RecursionError):
        pass
    raise InvalidData("Unsupported or invalid workspace content.")


def _pack(poll, targets):
    message = "Unsupported or invalid workspace content."
    try:
        payload = wire.encode({"schema": 1, "writer": schema.__version__,
                               "poll": poll, "targets": targets})
    except wire.TooLarge:
        message = f"Too large for an encrypted copy. The limit is {wire.MAX_BYTES // 2**20} MiB."
    except (TypeError, ValueError, RuntimeError, OverflowError):
        pass
    else:
        # Validate the exact detached bytes, never a mutable source after checking.
        _payload(payload)
        return payload
    raise InvalidData(message)


def seal(passphrase, confirmation, *, poll=None, targets=None):
    """Supply targets separately. They are never inferred from a poll."""
    try:
        return _seal(passphrase, confirmation, poll, targets)
    except MemoryError:
        pass
    raise Unavailable("Workspace operation needs more memory.")


def _seal(passphrase, confirmation, poll, targets):
    with _operation():
        password = _password(passphrase)
        if (len(passphrase) < 16 or not passphrase.strip()
                or not hmac.compare_digest(password, _password(confirmation))):
            raise InvalidData("Check the passphrase length and confirmation.")
        payload = _pack(poll, [] if targets is None else targets)
        try:
            salt, nonce = os.urandom(16), os.urandom(12)
            if len(salt) != 16 or len(nonce) != 12:
                raise Unavailable("Workspace encryption is unavailable.")
            header = PREFIX + salt + nonce
            return header + _aead(password, salt).encrypt(nonce, payload, header)
        except (UnsupportedAlgorithm, InternalError, OSError, ValueError):
            pass
    raise Unavailable("Workspace encryption is unavailable.")


def unlock(envelope, passphrase):
    """Return a validated detached document, never a live workspace."""
    try:
        return _unlock(envelope, passphrase)
    except MemoryError:
        pass
    raise Unavailable("Workspace operation needs more memory.")


def _unlock(envelope, passphrase):
    if type(envelope) is not bytes or not HEADER + TAG < len(envelope) <= HEADER + TAG + wire.MAX_BYTES:
        raise InvalidData("Invalid workspace length.")
    if not envelope.startswith(PREFIX):
        raise Unsupported("Unsupported workspace format or profile.")
    with _operation():
        password = _password(passphrase)
        header = envelope[:HEADER]
        try:
            plain = _aead(password, header[10:26]).decrypt(header[26:], envelope[HEADER:], header)
        except InvalidTag:
            authentication_failed = True
        except (UnsupportedAlgorithm, InternalError, OSError, ValueError):
            authentication_failed = False
        else:
            return _payload(plain)
    # Construct exceptions here so no local exception retains its own traceback.
    if authentication_failed:
        raise CannotUnlock("Cannot unlock this workspace. Check the passphrase or try another copy.")
    raise Unavailable("Workspace encryption is unavailable.")
