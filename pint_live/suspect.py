"""Compare physical port reports locally. Never infer the peer's duplex setting."""

from __future__ import annotations

import re
from dataclasses import dataclass

from pint_live.av.topology import port_key
from pint_live.models import InterfaceEntry, ParsedSwitchData, Poll, UnpolledSwitch


MAX_MBPS = 1_600_000
STATES = ("Regression", "Changed", "Half duplex", "Expected", "Disabled", "Down",
          "Unknown", "Unmeasured", "No baseline")

# IOS prefixes negotiated values with a-. ProCurve and FastIron use M and G.
_SPEED = re.compile(r"(?:a-)?([0-9]{1,7})(?:\.([0-9]{1,3}))? *(?:([gm])(?:bps|b/s|bit/s)?)?", re.I)
_DUPLEX = {"full": "Full", "fd": "Full", "fdx": "Full", "half": "Half", "hd": "Half", "hdx": "Half"}
_LOGICAL = re.compile(r"(?:po|trk|lg|vlan|loopback|lo|tunnel)[0-9]+", re.I)


@dataclass
class Assessment:
    switch: ParsedSwitchData
    interface: InterfaceEntry
    state: str
    source: str
    expected: str
    observed: str
    evidence: str
    next_check: str


def _speed(text: str) -> int | None:
    match = _SPEED.fullmatch(text.strip())
    if not match:
        return None
    whole, decimal, scale = match.groups()
    value = int(whole)
    if scale and scale.lower() == "g":
        value = value * 1000 + int((decimal or "").ljust(3, "0"))
    elif decimal and int(decimal):
        return None
    return value if 1 <= value <= MAX_MBPS else None


def _reading(port):
    return _speed(port.speed), _DUPLEX.get(port.duplex.strip().lower().removeprefix("a-"), "")


def _describe(speed, duplex):
    return " · ".join(filter(None, (f"{speed} Mb/s" if speed else "", f"{duplex} duplex" if duplex else "")))


def _index(items, key):
    """Preserve ambiguity instead of keeping whichever row arrived last."""
    index = {}
    for item in items:
        label = key(item)
        if label:
            index[label] = None if label in index else item
    return index


def _id(value):
    return value.strip().rstrip(".").casefold()


class _Switches:
    def __init__(self, poll):
        self.hosts = _index([*poll.switches, *poll.unpolled], lambda item: _id(item.host))
        self.names = _index(poll.switches, lambda item: _id(item.hostname))

    def lookup(self, switch, current):
        host, name = _id(switch.host), _id(switch.hostname)
        if current.hosts.get(host) is not switch:
            return None, "The current switch address is missing or ambiguous."
        if host in self.hosts:
            match = self.hosts[host]
            if match is None:
                return None, "The known-good address is ambiguous."
            if isinstance(match, UnpolledSwitch):
                return None, "This switch did not answer in the known-good poll."
            old_name = _id(match.hostname)
            if name and old_name and name != old_name:
                return None, "Different switch names were reported at this address."
            if (not old_name and name in self.names) or (not name and old_name in current.names):
                return None, "The address and switch name identify different rows."
        else:
            # Allow an address change only for a unique name with no reused address.
            match = self.names.get(name)
            if (name in {"unknown", "n/a", "none", "-"} or not match or current.names.get(name) is not switch
                    or self.hosts.get(_id(match.host)) is not match or _id(match.host) in current.hosts):
                return None, "No unique switch match in the known-good poll."
        for old, new in ((match.model, switch.model), (match.av.vendor, switch.av.vendor)):
            if old and new and _id(old) != _id(new):
                return None, "Switch models or vendors differ between polls."
        return match, ""


def _target(key, ports, expectations, old_ports, source, problem):
    if not ports.get(key):
        return "Unknown", None, "", "The current port identifier is missing or ambiguous."
    if key in expectations:
        item = expectations[key]
        source = "Port expectation"
        if not item:
            return source, None, "", "Multiple expectations refer to this port."
        speed = item.speed_mbps
        if type(speed) is not int or not 1 <= speed <= MAX_MBPS:
            speed = None
        duplex = item.duplex.strip().title() if isinstance(item.duplex, str) else ""
        if duplex not in {"Full", "Half"}:
            duplex = ""
        if not (speed or duplex):
            return source, None, "", "No valid expectation for this port."
        if (item.speed_mbps is not None and not speed) or (item.duplex and not duplex):
            return source, speed, duplex, "Part of the port expectation is invalid."
        return source, speed, duplex, ""
    if old_ports is None:
        return source, None, "", problem
    port = old_ports.get(key)
    if not port:
        return source, None, "", "The known-good port is absent or ambiguous."
    if port.link.strip().lower() != "up":
        return source, None, "", "The known-good poll did not report this link up."
    speed, duplex = _reading(port)
    # A single trustworthy reading can establish a difference but cannot
    # confirm that both negotiated values match the known-good poll.
    problem = "" if speed and duplex else "The known-good speed or duplex is unavailable."
    return source, speed, duplex, problem


def _assess(switch, port, source, target, mode, problem):
    link = port.link.strip().lower()
    speed, duplex = _reading(port) if link == "up" else (None, "")
    expected = _describe(target, mode) or "Unknown"
    observed = _describe(speed, duplex) or "Unmeasured"
    if speed and not duplex:
        observed += " · Duplex unknown"
    if duplex and not speed:
        observed = f"Speed unknown · {observed}"

    def result(state, evidence, action):
        return Assessment(switch, port, state, source, expected, observed, evidence, action)

    if link in {"disabled", "disable", "err-dis", "err-disabled"}:
        observed = "Disabled"
        return result("Disabled", "The switch reports the port disabled.", "Check the disable reason and intended use.")
    if link in {"down", "notconnect", "inactive", "suspended"}:
        observed = "Down"
        return result("Down", "No active link was reported.",
                      "Confirm whether the device should be connected and powered.")
    if link != "up":
        observed = "Unknown"
        return result("Unknown", "No recognised link state.", "Check the interface status in a fresh poll.")

    compare = "Check speed and auto-negotiation at both ends, then the cable and port capabilities."
    changes = []
    slower = speed and target and speed < target
    half = duplex == "Half"
    if speed and target and speed != target:
        changes.append("Speed is below the baseline." if slower else "Speed is above the baseline.")
    if duplex and mode and duplex != mode:
        changes.append("Duplex differs from the baseline.")
    different = bool(changes)
    if half:
        changes.append("Half duplex observed locally. The peer setting is unknown.")
    if slower or (half and mode == "Full"):
        return result("Regression", " ".join(changes), compare)
    if half and mode != "Half":
        return result("Half duplex", " ".join(filter(None, [*changes, problem])),
                      "Check duplex and auto-negotiation at both ends.")
    if different:
        return result("Changed", " ".join(changes), "Confirm the intended mode and review the baseline.")
    if (target and not speed) or (mode and not duplex) or (not (target or mode) and not (speed and duplex)):
        return result("Unmeasured", "Link up, but a negotiated value is missing.",
                      "Check the negotiated speed and duplex on this port.")
    if problem:
        return result("Unknown", problem, "Review the switch and port identity or set a port expectation.")
    if not (target or mode):
        return result("No baseline", "No expected values selected.", "Set an expectation or select a known-good poll.")
    return result("Expected", "The compared values match.", "Review if the connected device changes.")


def assess_ports(poll: Poll, baseline: Poll | None = None) -> list[Assessment]:
    """One assessment per physical interface, in poll order. Explicit values take precedence."""
    current = _Switches(poll)
    previous = _Switches(baseline) if baseline else None
    rows = []
    for switch in poll.switches:
        ports = _index(switch.interfaces, lambda row: port_key(row.port, switch))
        expectations = _index(switch.expectations, lambda row: port_key(row.port, switch))
        source, problem, old_ports = "None", "", None
        if previous:
            source = "Known-good poll"
            match, problem = previous.lookup(switch, current)
            if match:
                source += f" · {match.host}"
                if match.polled_at:
                    source += f" · {match.polled_at.isoformat(timespec='seconds')}"
                old_ports = _index(match.interfaces, lambda row: port_key(row.port, match))
        for port in switch.interfaces:
            key = port_key(port.port, switch)
            if _LOGICAL.fullmatch(key):
                continue
            target = _target(key, ports, expectations, old_ports, source, problem)
            rows.append(_assess(switch, port, *target))
    return rows
