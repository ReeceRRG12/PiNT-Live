"""Compare explicit IGMP settings and observations at one matched scope."""

import re
from collections.abc import Iterator

from pint_live.av.differences import CONFIG, GAP, OBSERVED, Delta
from pint_live.av.group_strings import port_list, valid_source
from pint_live.av.models import THIS_SWITCH, Igmp
from pint_live.av.topology import port_key
from pint_live.models import ParsedSwitchData


def _querier(text):
    """IOS can supply just the address. FastIron can supply an address with no mode."""
    mode = address = ""
    for part in re.split(r"[,()]", text):
        value = part.strip()
        if not value or value.casefold() == "mode unknown":
            continue
        if valid_source(value) and address in ("", value):
            address = value
        elif value.casefold() in {"enabled", "disabled", "active", "passive"} and mode in ("", value.capitalize()):
            mode = value.capitalize()
        else:
            # Conflicting or unrecognised settings do not establish a mode or address.
            return text, ""
    return mode, address


def _ports(text, switch):
    if text.casefold() == "none":
        return frozenset()
    names = port_list(text)
    if names:
        return frozenset(port_key(name, switch) for name in names)
    return None


def _automatic(text, switch):
    """Normalise ProCurve automatic fast-leave clauses independently of forced ports."""
    clauses = {"enabled": [], "disabled": []}
    for part in re.split(r",\s*(?=automatic )", text):
        match = re.fullmatch(r"automatic (enabled|disabled) on (.+)", part)
        if not match:
            return None
        clauses[match[1]].append(match[2])
    enabled, disabled = (_ports(", ".join(items), switch) if items else frozenset()
                         for items in clauses.values())
    if enabled is None or disabled is None or enabled & disabled:
        return None
    return enabled, disabled


def _key(field, value, switch):
    """None means the field is unknown. An explicit empty set is comparable."""
    token = value.casefold()
    if field in ("Router ports", "Fast leave ports"):
        return _ports(value, switch)
    if field in ("Active querier", "Querier address"):
        if field == "Active querier" and token in ("none", THIS_SWITCH.casefold()):
            return token
        return value if valid_source(value) else None
    if field == "Query interval":
        match = re.fullmatch(r"([0-9]{1,5})\s*s", token)
        return int(match[1]) if match else None
    if field == "Fast leave":
        if token.startswith("automatic "):
            return _automatic(token, switch)
        if token in ("edge ports only", "forced"):
            return token
    if field == "Querier mode" and token in ("active", "passive", "not configured"):
        return token
    return token if token in ("enabled", "disabled") else None


def _values(item):
    mode, address = _querier(item.querier)
    yield CONFIG, "Querier mode", mode
    yield CONFIG, "Querier address", address
    yield OBSERVED, "Active querier", item.active
    yield CONFIG, "IGMP snooping", item.snooping
    yield OBSERVED, "IGMP snooping", item.observed
    yield CONFIG, "Query interval", item.interval
    yield OBSERVED, "Query interval", item.observed_interval
    yield CONFIG, "Router ports", item.routers
    yield OBSERVED, "Router ports", item.observed_routers
    fast = item.fast_leave
    # ProCurve adds "Forced" as a label for fast_ports, not a second VLAN setting.
    if item.fast_ports:
        fast = re.sub(r"(?:^|,\s*)Forced$", "", fast, flags=re.I)
    yield CONFIG, "Fast leave", fast
    yield OBSERVED, "Fast leave", item.observed_fast_leave
    yield CONFIG, "Fast leave ports", ", ".join(item.fast_ports)
    yield OBSERVED, "Fast leave ports", ", ".join(item.observed_fast_ports)


_NEXT = {
    "IGMP snooping": "Check the snooping setting and operational state at the same scope.",
    "Querier mode": "Confirm which switch should send queries and check the election.",
    "Querier address": "Check the configured source address against the elected querier.",
    "Active querier": "Check the querier election and query timing on the same VLAN.",
    "Query interval": "Check the query interval and group ageing timers on the participating switches.",
    "Router ports": "Check static router ports and where the switch is learning multicast routers.",
    "Fast leave": "Check for shared links and receivers behind the affected ports before changing fast leave.",
    "Fast leave ports": "Check whether multiple receivers share any of these ports.",
}


def _incomplete(switch, kind, field):
    """A partial command can leave some values behind. Respect its scope."""
    for warning in switch.av.gaps + switch.warnings:
        if kind == CONFIG:
            if warning.startswith("show running-config"):
                return True
            continue
        if warning.startswith("show ip igmp snooping "):
            suffix = warning.removeprefix("show ip igmp snooping ")
            if suffix.startswith("groups "):
                continue
            if suffix.startswith("mrouter "):
                if field == "Router ports":
                    return True
            elif suffix.startswith("querier detail "):
                if field == "Active querier":
                    return True
            elif field in ("IGMP snooping", "Fast leave"):
                return True
        elif warning.startswith("show ip multicast ") and not warning.startswith("show ip multicast group "):
            return True
        elif warning.startswith("show ip igmp ") and not warning.startswith(("show ip igmp config ", "show ip igmp group ")):
            return True
    return False


def _unnamed(value: str, other: str, switch: ParsedSwitchData) -> bool:
    """ProCurve can name itself without an address. Only its configuration shows whether the other one is its own."""
    return value == THIS_SWITCH and valid_source(other) and _incomplete(switch, CONFIG, "Active querier")


def compare_igmp(before: ParsedSwitchData, after: ParsedSwitchData, vlan: str,
                 left: Igmp, right: Igmp) -> Iterator[Delta]:
    """Compare like evidence only. Never substitute a global value for a missing VLAN reading."""
    scope = "Global" if vlan == "*" else f"VLAN {vlan}"
    for (kind, field, old), (_, _, new) in zip(_values(left), _values(right), strict=True):
        old, new = old.strip(), new.strip()
        if field == "Querier mode" and not (_incomplete(before, kind, field) or _incomplete(after, kind, field)):
            # Both configurations were read in full, so a blank querier setting is not there.
            old = old or ("" if left.querier.strip() else "Not configured")
            new = new or ("" if right.querier.strip() else "Not configured")
        if old == new:
            continue
        a, b = _key(field, old, before), _key(field, new, after)
        detail = ""
        if field == "Fast leave ports" and kind == CONFIG and "HP/Aruba" in (before.av.vendor, after.av.vendor):
            detail = "The port list records forced fast leave separately from automatic fast leave."
        if field == "Router ports" and "router" in (old + new).casefold():
            detail = "Router is a switch-local report without a port number."
        if (a is None or b is None or type(a) is not type(b)
                or _incomplete(before, kind, field) or _incomplete(after, kind, field)
                or _unnamed(old, new, before) or _unnamed(new, old, after)):
            layer = "Configured" if kind == CONFIG else "Observed"
            why = f"{layer} evidence is missing, unclear or covers different scopes."
            yield Delta(GAP, scope, field, old or "Unknown", new or "Unknown",
                        "Repeat the same AV read and check command support and permissions.",
                        " ".join(filter(None, (why, detail))))
        elif a != b:
            yield Delta(kind, scope, field, old, new, _NEXT[field], detail)
