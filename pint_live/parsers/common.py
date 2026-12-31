"""Checks shared by the vendor parsers."""

from __future__ import annotations

import re


_ANY_MAC_RE = re.compile(
    r"(?<![0-9a-f])"
    r"(?:[0-9a-f]{4}(?:\.[0-9a-f]{4}){2}|[0-9a-f]{6}-[0-9a-f]{6}|[0-9a-f]{2}(?:[:-][0-9a-f]{2}){5})"
    r"(?![0-9a-f])",
    re.IGNORECASE,
)


def paged(output: str) -> bool:
    """Match a standalone pager prompt with CR, LF or CRLF line endings."""
    return any(re.fullmatch(r"--\s*more\s*--", line.strip(), re.I) for line in output.splitlines())


_PREFIX = r"^(?:% *)?(?:error *[:-] *)?"
_DENIED = re.compile(
    _PREFIX + r"(?:(?:command |aaa )?(?:access|permission|authori[sz]ation) (?:is )?(?:denied|failed)|"
    r"insufficient privileges?|privilege level too low|no access to this command|"
    r"(?:this )?command requires (?:a )?higher privilege|"
    r"(?:(?:you|user(?: \S+)?|command|this command) )?(?:are |is )?not (?:authori[sz]ed|permitted|allowed))\b", re.I)
_BAD_COMMAND = re.compile(
    _PREFIX + r"(?:(?:invalid|unknown|ambiguous|incomplete|unrecogni[sz]ed|unsupported) "
    r"(?:input|command|port|interface)|command not (?:found|supported)|not supported)\b", re.I)


def read_refusal(reply: str) -> str:
    """Look for CLI messages, not a device name or description inside a table."""
    outcome = ""
    for raw in reply.splitlines():
        line = " ".join(raw.split())
        if _DENIED.match(line):
            return "Access refused"
        if _BAD_COMMAND.match(line):
            outcome = "Unsupported"
    return outcome


def complete_table(output: str) -> str:
    """Retain paged text for warnings and raw export only."""
    return "" if paged(output) else output


def interface_numbers(first: str, last: str) -> range:
    """Expand a port or LAG range without allocating an arbitrary number of rows."""
    # Even a full module fits comfortably. Ignore implausible spans in bad replies.
    if len(first) > 5 or len(last) > 5:
        return range(0)
    start, end = int(first), int(last)
    return range(start, end + 1) if end - start < 4096 else range(0)


def unread_macs(command: str, skipped_lines: list[str]) -> list[str]:
    """Report lines that hold a MAC address but gave no entry.

    The layout varies between models and versions. Without this check, the MACs
    in a layout the parser does not know would be missing with no explanation.
    """
    count = sum(bool(_ANY_MAC_RE.search(line)) for line in skipped_lines)
    if not count:
        return []
    return [f"{command} had {count} {'entry' if count == 1 else 'entries'} that could not be read"]
