"""SSH and Telnet session management via Netmiko."""

import socket
from dataclasses import dataclass
from typing import Optional

from netmiko import ConnectHandler, NetmikoAuthenticationException, NetmikoTimeoutException
from netmiko.exceptions import ReadTimeout
from paramiko.ssh_exception import NoValidConnectionsError


@dataclass
class Credentials:
    username: str
    password: str


@dataclass
class SwitchTarget:
    host: str
    credentials: Credentials
    # Netmiko selects 22 for SSH and 23 for Telnet when no port is supplied.
    port: Optional[int] = None


class SessionError(Exception):
    pass


def _failure_message(host: str, device_type: str, exc: Exception) -> str:
    """Say what stopped a connection.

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
        return f"Connection to {host} timed out. Is the host reachable?"
    if isinstance(cause, socket.gaierror):
        return f"Could not find {host}. Check the name, or use the switch's IP address."
    if isinstance(cause, ConnectionRefusedError):
        protocol = "Telnet" if device_type.endswith("_telnet") else "SSH"
        return f"Connection to {host} was refused. Is {protocol} enabled on the switch?"
    if isinstance(cause, (ConnectionError, EOFError)) or reason.startswith(
        ("Error reading SSH protocol banner", "Negotiation failed")
    ):
        return f"{host} closed the connection before login. Are all its sessions in use?"
    if reason == "No existing session":
        return f"{host} answered but did not finish setting up SSH. The switch may be busy."
    return f"Could not connect to {host}: {reason}"


def open_session(target: SwitchTarget, device_type: str = "ruckus_fastiron"):
    """Open a Netmiko session to a switch. Caller is responsible for disconnecting."""
    try:
        connection = ConnectHandler(
            device_type=device_type,
            host=target.host,
            port=target.port,
            username=target.credentials.username,
            password=target.credentials.password,
            timeout=30,
            auth_timeout=20,
        )
        return connection
    except NetmikoAuthenticationException:
        raise SessionError(f"Authentication failed for {target.host} — check username/password")
    except ReadTimeout:
        # Prompt detection can time out while connecting. The poller retries
        # this error once on a fresh connection, so do not disguise it.
        raise
    except Exception as exc:
        raise SessionError(_failure_message(target.host, device_type, exc)) from exc
