"""Correlate existing poll rows locally. Never look up or connect to a neighbour."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from ipaddress import ip_address
import re

from pint_live.av.models import Qos
from pint_live.models import NeighborEntry, ParsedSwitchData, UnpolledSwitch
from pint_live.parsers.cisco_ios import _normalize_port
from pint_live.port_rows import PortRow, port_rows, UP


def name(switch: ParsedSwitchData) -> str:
    if switch.hostname and switch.hostname.casefold() != switch.host.casefold():
        return f"{switch.hostname} ({switch.host})"
    return switch.host


def port_key(port: str) -> str:
    port = re.sub(r"\s+", "", port)
    port = re.sub(r"^(?:ethernet|ethe|eth|e)(?=\d+/\d+(?:/\d+)?$)", "", port, flags=re.I)
    return _normalize_port(port).casefold()


def _identity(value: str) -> str:
    return value.strip().rstrip(".").casefold()


def _is_address(value):
    try:
        ip_address(value)
    except ValueError:
        return False
    return True


def _layers(row: PortRow):
    qos = row.switch.av.qos
    port = row.entry.port
    sources = [port]
    if row.member_of:
        sources.append(row.member_of.interface or f"lg{row.member_of.lag_id}")
    override = False
    for source in sources:
        if record := qos.get(source):
            yield source, record
            override |= bool(record.policy or record.observed_policy or record.handling or record.observed_handling)
    default = qos.get("*")
    if default and not (default.platform_default and (override or row.lag)):
        yield "global", default


def qos_field(row: PortRow, attr: str) -> str:
    """Label any inherited detail. Preserve both port and parent policies."""
    values = []
    for source, record in _layers(row):
        if value := getattr(record, attr):
            values.append(value if source == row.entry.port else f"{source} · {value}")
            if attr not in ("policy", "observed_policy"):
                break
    return "\n".join(values)


def handling(row: PortRow) -> tuple[str, str]:
    """The nearest known decision wins. Explicit uncertainty blocks a default."""
    for source, record in _layers(row):
        result = record.observed_handling or record.handling
        if not result:
            continue
        trust = f"Observed trust {record.observed}" if record.observed else record.trust
        detail = record.reason or record.observed_policy or record.policy or trust
        if record.observed_handling and record.handling and record.observed_handling != record.handling:
            return "unknown", f"{source} · configured and operational evidence differ ({detail})"
        return result, f"{source} · {detail or result}"
    return "unknown", "No decisive DSCP evidence"


@dataclass(eq=False)
class End:
    """A physical port or a bundle, with one identity even when LLDP lists each member."""
    switch: ParsedSwitchData
    port: str
    rows: list[PortRow] = field(default_factory=list)
    peers: set[End] = field(default_factory=set)
    protocols: set[str] = field(default_factory=set)
    bridge: bool = False

    @property
    def label(self):
        return f"{name(self.switch)} / {self.port}"

    @property
    def logical(self):
        return next((r for r in self.rows if r.lag), None)

    @property
    def up(self):
        row = self.logical
        return row.state == UP if row else any(r.state == UP for r in self.rows)

    @property
    def role(self):
        reasons = []
        if self.bridge or self.peers:
            reasons.append("/".join(sorted(self.protocols)) or "switch peer")
        if any(r.lag or r.member_of for r in self.rows):
            reasons.append("LAG")
        if any(r.entry.tag == "Yes" or r.entry.tagged_vlans not in ("", "None") for r in self.rows):
            reasons.append("trunk/tagged")
        return ", ".join(reasons)

    def vlan_source(self, row):
        parent = self.logical
        if parent and (parent.entry.tagged_vlans or parent.entry.untagged_vlan):
            return parent
        return row

    def carries(self, vlan):
        return any(self.vlan_source(row).carries(vlan) for row in self.rows)

    def shared(self, vlan):
        macs = {m.mac for r in self.rows for m in r.macs
                if m.vlan == vlan and m.entry_type.casefold() == "dynamic"}
        if len(macs) > 1:
            return f"{len(macs)} learned MACs in VLAN {vlan}"
        if self.bridge or self.peers:
            return self.role
        if self.logical and any(r.neighbours for r in self.rows) and "trunk/tagged" in self.role:
            return "Tagged bundle with a neighbour"
        return ""

    def decision(self):
        # Member-level actions may differ. Do not infer a reset for the whole
        # bundle from an idle member, or choose between contradictory layers.
        members = [r for r in self.rows if r.member_of and r.state == UP]
        active = members or ([self.logical] if self.logical else self.rows)
        results = [handling(row) for row in active]
        if members and self.logical:
            parent = self.switch.av.qos.get(self.port, Qos())
            if parent.handling or parent.observed_handling:
                base, detail = handling(self.logical)
                if any(result != base for result, _ in results):
                    return "unknown", "Bundle and member handling differ. " + detail
        states = {result for result, _ in results}
        detail = ", ".join(dict.fromkeys(desc for _, desc in results))
        if "reset" in states:
            return "reset", detail
        return ("preserve" if states == {"preserve"} else "unknown"), detail


class DeviceIndex:
    """Resolve a report against poll rows. Never choose between duplicate names."""

    def __init__(self, switches: list[ParsedSwitchData], unpolled: Sequence[UnpolledSwitch] = ()):
        self.devices = defaultdict(set)
        self.short_names = defaultdict(set)
        self.hosts = []
        for index, switch in enumerate([*switches, *unpolled]):
            self.hosts.append(switch.host)
            for value in (switch.host, getattr(switch, "hostname", "")):
                if value:
                    self.devices[_identity(value)].add(index)
                    if not _is_address(value):
                        self.short_names[_identity(value).partition(".")[0]].add(index)

    def resolve(self, neighbour: NeighborEntry) -> tuple[set[int], str]:
        device = _identity(neighbour.device_id)
        names = self.devices.get(device, set())
        if not _is_address(device) and not re.fullmatch(r"[a-f0-9]{4}(?:\.[a-f0-9]{4}){2}", device):
            # Different FQDNs never match solely because they share a first label.
            if "." not in device:
                names = self.short_names.get(device, set())
            elif not names:
                names = self.devices.get(device.partition(".")[0], set())
        address = _identity(neighbour.management_ip)
        addresses = self.devices.get(address, set())
        matches = names & addresses if names and addresses else names or addresses
        if address and not addresses:
            # An unknown address cannot single out a DNS target from namesakes.
            matches = {i for i in matches if not _is_address(self.hosts[i])}
            if matches and len(names) > 1:
                return names, "Ambiguous peer"
        if not matches:
            return matches, "Conflicting identity" if names else "Missing peer"
        return matches, "Ambiguous peer" if len(matches) > 1 else ""


def grouped_ports(switch: ParsedSwitchData) -> list[End]:
    """Keep the physical evidence alongside the one logical end for each LAG."""
    bundles = {}
    for row in port_rows(switch):
        lag = row.member_of or row.lag
        port = (lag.interface or f"lg{lag.lag_id}") if lag else row.entry.port
        if port not in bundles:
            bundles[port] = End(switch, port)
        bundles[port].rows.append(row)
    return list(bundles.values())


def topology(switches: list[ParsedSwitchData]) -> list[End]:
    devices = DeviceIndex(switches)
    ends = []
    ports = {}
    for index, switch in enumerate(switches):
        for end in grouped_ports(switch):
            ends.append(end)
            for row in end.rows:
                ports[index, port_key(row.entry.port)] = end
            ports[index, port_key(end.port)] = end

    for index, switch in enumerate(switches):
        for neighbour in switch.neighbors:
            local = ports.get((index, port_key(neighbour.local_port)))
            if not local:
                continue
            matches, _ = devices.resolve(neighbour)
            if re.search(r"\b(?:bridge|switch|router|[BSR])\b", neighbour.capabilities, re.I) or matches:
                local.bridge = True
                local.protocols.add(neighbour.protocol)
            if len(matches) != 1 or index in matches:
                continue
            other = ports.get((next(iter(matches)), port_key(neighbour.remote_port)))
            if other is not None:
                local.peers.add(other)
                other.peers.add(local)
                other.protocols.add(neighbour.protocol)

    return ends
