"""Enter privileged mode without retrying a rejected enable password."""

import re

from netmiko.exceptions import NetmikoBaseException
from paramiko import SSHException

from pint_live import poll_errors as reasons


class EnableError(Exception):
    """An enable failure safe to display, including during an AV poll."""


# The drivers' default password patterns also match '% No password set'.
# Never send a secret into the shell in response to that message.
_PASSWORD = r"\bpassword[ \t]*:"
# FastIron goes straight to # when the switch has no enable password.
_NO_PASSWORD = r"No password has been assigned[^\n]*\n(?:.*\n)?.*#\s*\Z"


class _Privileged(Exception):
    """In enable mode already, without a password."""


def _enable_once(connection, enable, vendor: str, secret: str) -> str:
    if connection.check_enable_mode():
        return ""

    read = connection.read_until_pattern
    normalize = connection.normalize_cmd
    challenged = False

    def normalize_command(command):
        # Cisco and FastIron normalise the secret as if it were a command,
        # which would silently strip trailing spaces from the password.
        if challenged and command == secret:
            return secret + connection.RETURN
        return normalize(command)

    def checked_read(*args, **kwargs):
        nonlocal challenged
        reply = read(*args, **kwargs)
        if re.search(_PASSWORD, reply, re.I):
            if challenged:
                raise ValueError("Repeated password prompt")
            challenged = True
        elif vendor == "ruckus_fastiron" and re.search(_NO_PASSWORD, reply, re.I):
            # The driver would type the enable password as a command here.
            raise _Privileged
        elif vendor == "ruckus_fastiron" and "ssword" in reply.lower():
            # Netmiko 4.8 FastIron checks for 'ssword' even on return to the
            # prompt and retries 'Error: Incorrect password' up to three times.
            raise ValueError("Enable failed")
        return reply

    pattern = rf"(?:User Name|Login|{_PASSWORD})" if vendor == "ruckus_fastiron" else _PASSWORD
    connection.read_until_pattern = checked_read
    connection.normalize_cmd = normalize_command
    try:
        return enable(check_state=False, pattern=pattern)
    except _Privileged:
        return ""
    except (ValueError, NetmikoBaseException, SSHException, OSError, EOFError):
        # At a repeated password prompt the driver times out. Do not
        # submit 'exit' or 'logout' as another password on disconnect.
        connection.cleanup = lambda: None
        if not secret:
            raise EnableError(reasons.NEEDS_ENABLE) from None
        if not challenged:
            raise EnableError(reasons.ENABLE_FAILED) from None
        raise EnableError(reasons.ENABLE_REFUSED) from None
    finally:
        del connection.read_until_pattern, connection.normalize_cmd


def open_with_enable(connection, device_type: str, secret: str) -> None:
    """Keep prompt and login timeouts outside the non-retryable enable exchange."""
    vendor = device_type.removesuffix("_telnet")
    if vendor in ("ruckus_fastiron", "hp_procurve"):
        # These drivers call enable() during _open(), before disabling paging.
        # Override only this session, never a driver shared by poll workers.
        enable = connection.enable
        connection.enable = lambda: _enable_once(connection, enable, vendor, secret)
        try:
            connection._open()
        finally:
            del connection.enable
        return

    connection._open()
    if vendor == "cisco_ios":
        if secret:
            _enable_once(connection, connection.enable, vendor, secret)
        elif not connection.check_enable_mode():
            # Keep what a restricted account can read, with a collection note.
            connection.enable_warning = reasons.NEEDS_ENABLE
