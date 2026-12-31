"""Decode the normalised strings already saved in Igmp.groups, without guessing."""

from dataclasses import dataclass
from ipaddress import IPv4Address
import re

from pint_live.parsers.common import interface_numbers


@dataclass(frozen=True)
class Group:
    address: str
    source: str = ""
    ports: tuple[str, ...] = ()


_MAX_TEXT = 65_536
_MAX_PORTS = 4096
_IP = r"[0-9.]{7,15}"
_GROUP = re.compile(
    rf"(?:\(({_IP}|\*), *({_IP})\)|({_IP})(?: excluding ({_IP}))?)(?: on (.+)| \((.+)\))?", re.DOTALL,
)
_HP_PREFIX = r"(?:trk|(?:[0-9]{1,3}/)?[a-z]?)"
_RANGE = re.compile(
    rf"({_HP_PREFIX})([1-9][0-9]{{0,3}}) *- *\1([1-9][0-9]{{0,3}})", re.I | re.ASCII,
)
_PORT = re.compile(
    rf"{_HP_PREFIX}[0-9]{{1,4}}"
    r"|(?:lg|po|port-channel) *[0-9]{1,5}"
    r"|e?[0-9]{1,4}/[0-9]{1,4}/[0-9]{1,4}(?::[0-9])?"
    r"|(?:gi|te|fa|tw|twe|fo|fou|hu|fi|fif|ap|et|eth|ethe|ethernet|fastethernet|"
    r"(?:ten|forty|two|five|app)?gigabitethernet|(?:twentyfive|fifty|(?:four)?hundred)gige)"
    r" *[0-9]{1,5}(?:/[0-9]{1,5}){0,3}(?:\.[0-9]{1,5})?",
    re.I | re.ASCII,
)


def port_list(text: str) -> tuple[str, ...] | None:
    """Accept a complete list or leave it unclassified. Resolve aliases against the switch later."""
    if len(text) > _MAX_TEXT or not text.isascii():
        return None
    ports = []
    for part in text.split(","):
        port = part.strip()
        if len(ports) >= _MAX_PORTS:
            return None
        if port.casefold() == "router":  # IOS switch-local router, never a member port
            ports.append("Router")
        elif _PORT.fullmatch(port):
            ports.append(port)
        elif span := _RANGE.fullmatch(port):
            # Only expand HP ranges on a single stack member, module or trunk prefix.
            numbers = interface_numbers(span[2], span[3])
            if not numbers or len(ports) + len(numbers) > _MAX_PORTS:
                return None
            ports.extend(f"{span[1]}{number}" for number in numbers)
        else:
            return None
    return tuple(dict.fromkeys(ports))


def valid_source(value: str) -> bool:
    """Only a unicast IPv4 source can qualify a group."""
    try:
        sender = IPv4Address(value)
    except ValueError:
        return False
    return not (sender.is_multicast or sender.is_reserved or sender.is_loopback or sender.packed[0] == 0)


def decode_group(text: str) -> Group | None:
    """Return None for unrecognised evidence. The caller keeps the original string."""
    if len(text) > _MAX_TEXT or not (match := _GROUP.fullmatch(text.strip())):
        return None
    source, pair_group, bare_group, excluded, following, bracketed = match.groups()
    try:
        address = IPv4Address(pair_group or bare_group)
        if not address.is_multicast:
            return None
        if source and source != "*" and not valid_source(source):
            return None
    except ValueError:
        return None

    if excluded:
        if not valid_source(excluded):
            return None
        source = f"Exclude {excluded}"
    if not following and (not bracketed or bracketed == "ports unknown"):
        return Group(str(address), source or "")
    ports = port_list(following or bracketed)
    if not ports or "Router" in ports:
        return None
    return Group(str(address), source or "", ports)
