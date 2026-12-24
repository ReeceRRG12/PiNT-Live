"""Checks shared by the vendor parsers."""

from __future__ import annotations

import re


_ANY_MAC_RE = re.compile(
    r"(?<![0-9a-f])"
    r"(?:[0-9a-f]{4}(?:\.[0-9a-f]{4}){2}|[0-9a-f]{6}-[0-9a-f]{6}|[0-9a-f]{2}(?:[:-][0-9a-f]{2}){5})"
    r"(?![0-9a-f])",
    re.IGNORECASE,
)


def unread_macs(command: str, skipped_lines: list[str]) -> list[str]:
    """Report lines that hold a MAC address but gave no entry.

    The layout varies between models and versions. Without this check, the MACs
    in a layout the parser does not know would be missing with no explanation.
    """
    count = sum(bool(_ANY_MAC_RE.search(line)) for line in skipped_lines)
    if not count:
        return []
    return [f"{command} had {count} {'entry' if count == 1 else 'entries'} that could not be read"]
