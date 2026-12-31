"""FastIron 'show fdp neighbors detail' can also contain intercepted CDP."""

import re
from collections import defaultdict
from ipaddress import ip_address

from pint_live.models import FDP_EMPTY, NeighborEntry, ParsedSwitchData
from pint_live.parsers.common import paged, read_refusal


_COMMAND = "show fdp neighbors detail"
_OUTGOING = "Port ID (outgoing port)"
_LOCAL = re.compile(r"(?:(?:ethernet|ethe|eth|e) *)?([0-9]{1,5}(?:/[0-9]{1,5}){0,2}(?::[0-9])?|mgmt[0-9]{1,3})", re.I)
_NONE = re.compile(r"no (?:[fc]dp )?(?:neighbou?rs?|entries)(?: found)?\.?", re.I)
# FDP is off by default. The exact reply has not been seen on a switch.
_OFF = re.compile(r"(?:(?:% *)?(?:error *[:-]* *)?(?:[fc]dp|foundry discovery protocol)\b.{0,40}\b(?:not (?:enabled|running)|disabled)\b.{0,40})?", re.I)
_START = re.compile(r"(?im)^(?=[ \t]*device[ \t]+id[ \t]*:)")


def _text(value: str) -> str:
    """Keep what the neighbour sent, without control characters and within a length limit."""
    return "".join(c for c in value if c.isprintable())[:128].strip()


def _detail(block: str) -> NeighborEntry | None:
    values = defaultdict(set)
    incomplete = False
    for raw in block.splitlines():
        if len(raw) > 1024:
            incomplete = True
            continue
        line = " ".join(raw.split())
        key, _, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if key in {"holdtime", "version"}:
            # The version section is free text, even if it resembles a field.
            if key == "holdtime" and not re.fullmatch(r"[1-9][0-9]{0,5} seconds?", value, re.I):
                incomplete = True
            break
        if key == "device id":
            value = _text(re.split(r" configured as\b", value, maxsplit=1, flags=re.I)[0])
            if value and value.casefold() not in {"none", "unknown", "not advertised", "-"}:
                values["device"].add(value)
            else:
                incomplete = True
        elif re.fullmatch(r"ip(?:v[46])? address(?: \(global\))?", key):
            # Entry addresses may belong to the sending interface. They are
            # advertised identifiers, never instructions to connect.
            try:
                ip = ip_address(value)
            except ValueError:
                incomplete = True
                continue
            if (ip.is_unspecified or ip.is_multicast or ip.is_loopback or ip.is_link_local
                    or (ip.version == 4 and ip.is_reserved) or "%" in value
                    or ip.version != (6 if key.startswith("ipv6") else 4)):
                incomplete = True
            else:
                values[ip.version].add(str(ip))
        elif key in {"platform", "capabilities"}:
            parts = re.split(r", *capabilities *: *", value, maxsplit=1, flags=re.I)
            for field, item in zip((key, "capabilities"), parts):
                if item := _text(item):
                    values[field].add(item)
                else:
                    incomplete = True
        elif key in {"interface", _OUTGOING.lower()}:
            if key == "interface":
                # Intercepted CDP can put both ports on one line.
                local, comma, rest = value.partition(",")
                match = _LOCAL.fullmatch(local.strip())
                if not match:
                    return None
                values["local"].add(match[1].lower())
                if not comma:
                    continue
                label, _, value = rest.partition(":")
                if label.strip().lower() != _OUTGOING.lower():
                    incomplete = True
                    continue
            if port := _text(re.split(r" is (?:tagged|untagged|dual-mode)\b", value, maxsplit=1, flags=re.I)[0]):
                values["remote"].add(port)
            else:
                incomplete = True

    if len(values["local"]) != 1:
        return None

    def single(field):
        items = values[field]
        return next(iter(items)) if len(items) == 1 else ""

    conflict = any(len(items) > 1 for items in values.values())
    address = "" if len(values[4]) > 1 or len(values[6]) > 1 else single(4) or single(6)
    device, remote = single("device"), single("remote")
    issue = ""
    if conflict:
        issue = "Conflicting neighbour report"
    elif incomplete or not device or not remote:
        issue = "Incomplete neighbour report"
    return NeighborEntry(
        "CDP/FDP", single("local"), device, address, remote, single("platform"), single("capabilities"),
        port_id=remote, port_source=_OUTGOING if remote else "", issue=issue,
    )


def parse_fdp(output: str, data: ParsedSwitchData) -> None:
    """Retain distinct sightings without guessing the protocol from the model."""
    reply = " ".join(output.split())
    if _NONE.fullmatch(reply):
        return
    if _OFF.fullmatch(reply):
        data.warnings.append(FDP_EMPTY)
        return
    if paged(output) or read_refusal(output):
        data.warnings.append(f"{_COMMAND} returned no usable detail")
        return

    seen = set()
    prefix, *blocks = _START.split(output.replace("\r", "\n"))
    partial = bool(re.search(r"(?im)^[ \t]*(?:interface|port id|entry address)\b", prefix))
    in_version = False
    for block in blocks:
        # Free-form version text can contain field-like lines. Require the
        # next documented entry header before trusting another interface.
        if in_version and not re.search(r"(?im)^[ \t]*(?:entry address\(es\)|platform)[ \t]*:", block):
            partial = True
            continue
        in_version = bool(re.search(r"(?im)^[ \t]*version[ \t]*:", block))
        row = _detail(block)
        if not row:
            partial = True
            continue
        partial |= bool(row.issue)
        key = (row.local_port, row.device_id, row.management_ip, row.remote_port,
               row.platform, row.capabilities, row.issue)
        if key not in seen:
            seen.add(key)
            data.neighbors.append(row)
    if partial or not seen:
        data.warnings.append(f"{_COMMAND} had incomplete or conflicting neighbour details")
