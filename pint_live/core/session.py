"""SSH and Telnet session management via Netmiko."""

import errno
import socket
from dataclasses import dataclass, field
from typing import Optional

from netmiko import ConnectHandler, NetmikoAuthenticationException, NetmikoTimeoutException
from netmiko.exceptions import ReadException, ReadTimeout, WriteException
from paramiko.ssh_exception import IncompatiblePeer, NoValidConnectionsError, SSHException

from pint_live import poll_errors as reasons
from pint_live.core.enable import EnableError, open_with_enable
from pint_live.core.host_keys import HostKeyError, HostKeyPolicy


@dataclass
class Credentials:
    username: str
    password: str = field(repr=False)
    enable_password: str = field(default="", repr=False)


@dataclass
class SwitchTarget:
    host: str
    credentials: Credentials
    # Netmiko selects 22 for SSH and 23 for Telnet when no port is supplied.
    port: Optional[int] = None


class SessionError(Exception):
    pass


def _failure_message(device_type: str, exc: Exception) -> str:
    """Say what stopped a connection, without the address, which is always shown beside it.

    Netmiko raises a timeout error for every SSH failure except a rejected
    login. The error it was handling at the time holds the actual cause.
    """
    cause = exc
    if isinstance(exc, NetmikoTimeoutException) and exc.__context__ is not None:
        cause = exc.__context__
    if isinstance(cause, NoValidConnectionsError):
        # One error for each address tried. A refusal says the most.
        errors = list(cause.errors.values())
        cause = next((e for e in errors if isinstance(e, ConnectionRefusedError)), errors[0])
    if isinstance(cause, TimeoutError):
        return reasons.CONNECT_TIMEOUT
    if isinstance(cause, socket.gaierror):
        return reasons.NAME_UNKNOWN
    if isinstance(cause, ConnectionRefusedError):
        return reasons.TELNET_REFUSED if device_type.endswith("_telnet") else reasons.SSH_REFUSED
    if isinstance(cause, OSError) and cause.errno in (errno.EHOSTUNREACH, errno.ENETUNREACH):
        return reasons.NO_ROUTE
    if isinstance(cause, IncompatiblePeer):
        return reasons.INCOMPATIBLE
    # Paramiko gives these conditions the same exception type. Inspect only
    # the first string argument for classification. Never forward driver text.
    detail = cause.args[0] if cause.args and type(cause.args[0]) is str else ""
    if isinstance(cause, (ConnectionError, EOFError)) or detail.startswith(
        ("Error reading SSH protocol banner", "Negotiation failed")
    ):
        return reasons.CLOSED
    if detail == "No existing session":
        return reasons.BUSY
    # Netmiko wraps every SSH failure up to the login. The rest come from a session that had opened.
    if cause is exc and (isinstance(exc, (ReadException, WriteException, SSHException))
                         or detail == "Socket is closed"):
        return reasons.DROPPED
    return reasons.CONNECT_FAILED


def _connect(target: SwitchTarget, device_type: str, policy: HostKeyPolicy | None, disabled: dict | None):
    login = target.credentials
    connection = ConnectHandler(
        device_type=device_type,
        host=target.host,
        port=target.port,
        username=login.username,
        password=login.password,
        secret=login.enable_password,
        auth_timeout=20,
        auto_connect=False,
        disabled_algorithms=disabled,
    )
    try:
        if policy is not None:
            connection.key_policy = policy
        open_with_enable(connection, device_type, login.enable_password)
        return connection
    except Exception:
        # auto_connect=False also makes us responsible for removing Netmiko's
        # per-session secrets filter on connection or preparation failure.
        connection.disconnect()
        raise


def open_session(target: SwitchTarget, device_type: str = "ruckus_fastiron"):
    """Open a Netmiko session to a switch. Caller is responsible for disconnecting."""
    try:
        policy = None
        if not device_type.endswith("_telnet"):
            policy = HostKeyPolicy(target.host, target.port or 22)
        disabled = policy.disabled_algorithms() if policy else None
        try:
            return _connect(target, device_type, policy, disabled)
        except NetmikoTimeoutException as exc:
            cause = exc.__context__
            if not (disabled and isinstance(cause, IncompatiblePeer) and "no acceptable host key" in str(cause)):
                raise
            # A replacement switch might offer only another key type. Obtain
            # its fingerprint with the very same approval policy in force.
            return _connect(target, device_type, policy, None)
    except NetmikoAuthenticationException:
        raise SessionError(reasons.LOGIN_REFUSED) from None
    except (ReadTimeout, HostKeyError, EnableError):
        raise
    except Exception as exc:
        if isinstance(exc, NetmikoTimeoutException) and isinstance(exc.__context__, HostKeyError):
            raise exc.__context__ from None
        raise SessionError(_failure_message(device_type, exc)) from exc
