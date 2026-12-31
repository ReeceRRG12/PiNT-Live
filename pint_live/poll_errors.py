"""Fixed poll diagnostics. Driver and device messages can contain private data."""

POLL_FAILED = "Poll failed. Check connectivity, login and read permissions."
AV_FAILED = "AV poll failed. Check connectivity, login and read permissions."
NOT_STARTED = "Could not start the poll. Retry when the computer is less busy."
STOPPED = "The poll was stopped first"
READ_TIMEOUT = "Timed out waiting for the switch response"
NO_INTERFACES = "No interfaces were recognised in the switch output"

CONNECT_FAILED = "Could not connect. Check the address, port and protocol."
CONNECT_TIMEOUT = "The connection timed out. Is the switch reachable?"
NAME_UNKNOWN = "The name could not be found. Check it, or use the switch's IP address."
SSH_REFUSED = "The connection was refused. Is SSH enabled on the switch?"
TELNET_REFUSED = "The connection was refused. Is Telnet enabled on the switch?"
NO_ROUTE = "Could not connect: No route to host"
CLOSED = "The switch closed the connection before login. Are all its sessions in use?"
DROPPED = "The switch closed the session after login. Are all its sessions in use?"
BUSY = "The switch answered but did not finish setting up SSH. It may be busy."
INCOMPATIBLE = "The switch and client could not agree on SSH algorithms."
LOGIN_REFUSED = "The login was refused. Check the username and password."

KEY_READ_FAILED = "Could not read PiNT Live's known_hosts file. Check the file and its permissions."
KEY_STALE = "The saved SSH host keys changed during the poll. Retry and check the fingerprints again."
INVALID_HOST = "Check the SSH address or host name."
ADDRESS_CHANGED = "The SSH address changed before login."
KEY_CHANGED = "SSH host key changed. Verify the fingerprint before logging in."
NEW_KEY = "New SSH host key. Verify the fingerprint before logging in."
KEY_FAILED = "Could not verify the SSH host key. Check the fingerprint before logging in."

NEEDS_ENABLE = "The login stopped at >. Add an enable password or use a login that goes straight to #."
ENABLE_FAILED = "Could not enter enable mode. Check the login's privileges."
ENABLE_REFUSED = "The enable password was refused or the switch stopped responding."
ENABLE_WARNING = "Could not confirm enable mode. Some data may be missing."

# Exact values only. In particular, never retain the rest of a familiar prefix.
_REVIEWED = frozenset({
    POLL_FAILED, AV_FAILED, NOT_STARTED, STOPPED, READ_TIMEOUT, NO_INTERFACES,
    CONNECT_FAILED, CONNECT_TIMEOUT, NAME_UNKNOWN, SSH_REFUSED, TELNET_REFUSED,
    NO_ROUTE, CLOSED, DROPPED, BUSY, INCOMPATIBLE, LOGIN_REFUSED, KEY_READ_FAILED, KEY_STALE,
    INVALID_HOST, ADDRESS_CHANGED, KEY_CHANGED, NEW_KEY, KEY_FAILED,
    NEEDS_ENABLE, ENABLE_FAILED, ENABLE_REFUSED, ENABLE_WARNING,
    # Short reasons from older saved polls.
    "Authentication failed", "Connection failed", "Connection refused", "Timed out",
    "Refused", "No reply", "Unreachable", "AV poll failed",
})


def reviewed_reason(value: object) -> str:
    """Keep the v1 string field without carrying free text into the next poll."""
    return value if type(value) is str and value in _REVIEWED else POLL_FAILED
