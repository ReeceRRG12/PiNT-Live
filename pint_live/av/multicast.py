"""Offline IGMP snapshots. A switch port observation is never a listener count."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from ipaddress import IPv4Address

from pint_live.av.group_strings import decode_group, port_list
from pint_live.av.models import Igmp
from pint_live.switch_map import Switch, SwitchMap

# Short saved ranges can otherwise expand into many thousands of inventory lookups.
MAX_OBSERVATIONS = 65_536


@dataclass(frozen=True)
class Scope:
    vlan: str
    address: str = ""  # blank opens that VLAN's coverage, even without any group rows


@dataclass(frozen=True)
class Reading:
    node: Switch
    igmp: Igmp | None
    gaps: tuple[str, ...]
    coverage: str
    unclassified: tuple[str, ...] = ()


@dataclass(frozen=True)
class Row:
    reading: Reading
    role: str
    reported: str
    sources: tuple[str, ...] = ()
    target: str = ""  # unique inventory name or logical end, never a guessed member
    issue: str = ""
    bundle: str = ""

    @property
    def node(self):
        return self.reading.node


def _vlan(value):
    if re.fullmatch(r"[0-9]{1,4}", value) and 1 <= int(value) <= 4094:
        return str(int(value))
    return ""


def _gaps(node):
    if node.unknown:
        return (node.record.reason,)
    return tuple(gap for gap in node.record.av.gaps if gap.casefold().startswith(
        ("show ip multicast", "show ip igmp", "unsupported platform", "unrecognised av", "vlan ")
    ))


def _status(gaps):
    for gap in gaps:
        text = gap.casefold()
        if text.startswith("unsupported platform"):
            return "Unsupported platform"
        if not text.startswith(("show ip multicast group ", "show ip igmp snooping groups ",
                                "show ip igmp group ", "unrecognised av ")) and not re.match(
                r"show ip igmp (?:refused|unsupported|failed|returned|not read|timed out|incomplete)", text):
            continue
        if "refused, unsupported or incomplete" in text:
            return "Read unavailable"
        for word in ("refused", "unsupported", "timed out", "not read", "returned no data", "failed"):
            if word in text:
                return word.capitalize()
        return "Incomplete read"
    return ""


def _port(reading, role, name, sources=()):
    node = reading.node
    if name.casefold() == "router":
        return Row(reading, role, name, issue="Router reported without a port number")
    end, issue = node.lookup(name)
    if end is None:
        return Row(reading, role, name, sources, issue=issue)
    if node.lookup(end.port)[1]:
        return Row(reading, role, name, sources, issue="Ambiguous bundle")
    if node.key(end.port) == node.key(name):
        return Row(reading, role, name, sources, end.port)
    # A LAG may list a port that has no inventory row of its own.
    target = next((r.entry.port for r in end.rows if node.key(r.entry.port) == node.key(name)), "")
    return Row(reading, role, name, sources, target, "" if target else "Member inventory missing", end.port)


class MulticastIndex:
    """Build the sparse index once. Expand coverage only for the selected group."""

    def __init__(self, graph: SwitchMap, vlans):
        self.nodes = graph.switches
        self.requested = {_vlan(v) for v in vlans} - {""}
        self.readings = {}
        self.remaining = MAX_OBSERVATIONS
        self.limited = False
        self.routers = defaultdict(list)
        self.groups = defaultdict(list)
        self.gaps = {node: _gaps(node) for node in self.nodes}
        self.ordinary = not self.requested and not any(
            n.record.av.igmp or n.record.av.gaps or n.record.av.vendor for n in self.nodes if not n.unknown)
        self.unscoped = []
        known = set(self.requested)
        for node in self.nodes:
            if node.unknown:
                continue
            by_vlan = defaultdict(list)
            for raw, item in node.record.av.igmp.items():
                by_vlan[_vlan(raw)].append((raw, item))
            for vlan, records in by_vlan.items():
                if not vlan or len(records) != 1:
                    # A global setting is not a VLAN measurement. Keep damaged
                    # or colliding keys out of the group and port indexes.
                    for raw, item in records:
                        for text in item.groups:
                            if not self._reserve(1):
                                break
                            self.unscoped.append(Row(Reading(node, None, self.gaps[node], "Unknown VLAN"),
                                                     "Unclassified", f"VLAN {raw} · {text}"))
                    if vlan:
                        known.add(vlan)
                        self.readings[node, vlan] = Reading(node, None, self.gaps[node], "Ambiguous VLAN")
                    continue
                known.add(vlan)
                self._index(node, vlan, records[0][1])
        self.scopes = sorted(self.groups, key=lambda s: (int(s.vlan), IPv4Address(s.address)))
        self.scopes.extend(Scope(v) for v in sorted(known, key=int))
        if self.unscoped or (not self.ordinary and not self.scopes):
            self.scopes.append(Scope(""))

    def _reserve(self, size):
        if size > self.remaining:
            self.limited = True
            self.remaining = 0
            return False
        self.remaining -= size
        return True

    def _index(self, node, vlan, item):
        members = {}
        unknown, empty = [], False
        for text in dict.fromkeys(item.groups):
            if not self._reserve(1):
                break
            if text.strip().casefold() == "none":
                empty = True
                continue
            group = decode_group(text)
            if group is None:
                unknown.append(text)
                continue
            if len(group.ports) > 1 and not self._reserve(len(group.ports) - 1):
                break
            for name in group.ports or ("",):
                key = group.address, node.key(name)
                _, sources = members.setdefault(key, (name, {}))
                sources[group.source] = None
        gaps = self.gaps[node]
        status = _status(gaps)
        if self.limited:
            coverage = "Index limit reached"
        elif empty and (members or unknown):
            coverage = "Conflicting evidence"
        elif empty:
            coverage = "Explicitly empty" if not status else "Explicitly empty · check read"
        elif status:
            coverage = status
        elif unknown:
            coverage = "Unclassified evidence"
        elif members:
            coverage = "Groups reported"
        else:
            coverage = "Group data unknown"
        reading = Reading(node, item, gaps, coverage, tuple(dict.fromkeys(unknown)))
        self.readings[node, vlan] = reading
        for (address, _), (name, sources) in members.items():
            row = (_port(reading, "Member", name, tuple(sources)) if name else
                   Row(reading, "Group", "Ports unknown", tuple(sources)))
            self.groups[Scope(vlan, address)].append(row)

        routers = item.observed_routers
        if routers and routers.casefold() != "none" and self._reserve(1):
            names = port_list(routers)
            if not names:
                self.routers[vlan].append(Row(reading, "Router", routers, issue="Unclassified router list"))
            elif self._reserve(len(names) - 1):
                for name in {node.key(n): n for n in names}.values():
                    self.routers[vlan].append(_port(reading, "Router", name))

    def _missing(self, node):
        gaps = self.gaps[node]
        if node.unknown:
            status = "Switch not read"
        elif not node.record.av.vendor and not node.record.av.igmp and not gaps:
            status = "AV not collected"
        else:
            status = _status(gaps) or "VLAN not covered"
        return Reading(node, None, gaps, status)

    def rows(self, scope):
        if not scope.vlan and self.unscoped:
            return list(self.unscoped)
        rows = list(self.groups.get(scope, ()))
        present = {row.node for row in rows}
        notes = []
        for node in self.nodes:
            reading = self.readings.get((node, scope.vlan)) or self._missing(node)
            if node not in present:
                status = reading.coverage
                if scope.address and status == "Groups reported":
                    status = "Group not listed"
                notes.append(Row(reading, "Coverage", status))
            for text in reading.unclassified:
                notes.append(Row(reading, "Unclassified", text))
        return rows + self.routers.get(scope.vlan, []) + notes
