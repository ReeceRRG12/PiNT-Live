"""SSH and Telnet session management via Netmiko."""

import socket
from dataclasses import dataclass, field
from typing import Optional

from netmiko import ConnectHandler, NetmikoAuthenticationException, NetmikoTimeoutException
from netmiko.exceptions import ReadTimeout
from paramiko.ssh_exception import IncompatiblePeer, NoValidConnectionsError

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
    reason = getattr(cause, "strerror", None) or str(cause) or type(cause).__name__

    if isinstance(cause, TimeoutError):
        return "The connection timed out. Is the switch reachable?"
    if isinstance(cause, socket.gaierror):
        return "The name could not be found. Check it, or use the switch's IP address."
    if isinstance(cause, ConnectionRefusedError):
        protocol = "Telnet" if device_type.endswith("_telnet") else "SSH"
        return f"The connection was refused. Is {protocol} enabled on the switch?"
    if isinstance(cause, (ConnectionError, EOFError)) or reason.startswith(
        ("Error reading SSH protocol banner", "Negotiation failed")
    ):
        return "The switch closed the connection before login. Are all its sessions in use?"
    if reason == "No existing session":
        return "The switch answered but did not finish setting up SSH. It may be busy."
    return f"Could not connect: {reason}"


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
        raise SessionError("The login was refused. Check the username and password.") from None
    except (ReadTimeout, HostKeyError, EnableError):
        raise
    except Exception as exc:
        if isinstance(exc, NetmikoTimeoutException) and isinstance(exc.__context__, HostKeyError):
            raise exc.__context__ from None
        raise SessionError(_failure_message(device_type, exc)) from exc
