"""Correlate existing poll rows locally. Never look up or connect to a neighbour."""

from __future__ import annotations

from collections import Counter, defaultdict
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


def port_key(port: str, switch: ParsedSwitchData | None = None) -> str:
    """Use the target's naming convention, including on received reports."""
    port = re.sub(r"\s+", "", port)
    if match := re.fullmatch(r"(ethernet|ethe|eth|et|e)(\d+/\d+(?:/\d+(?::\d)?)?)", port, re.I):
        prefix, number = match[1].lower(), match[2]
        if prefix == "et":
            return "et" + number
        if prefix == "ethernet":
            # A FastIron Ethernet 1/1/1 is numbered 1/1/1, while IOS uses
            # Et1/1/1. Ordinary polls may have no recorded AV vendor.
            vendor = switch.av.vendor if switch else ""
            if vendor == "Cisco IOS" or (not vendor and (not switch or any(
                    re.match(r"(?i)^et(?:hernet)?\d", row.port) for row in switch.interfaces))):
                return "et" + number
        return number
    # FastIron's own description of port 1/2/1 is 10GigabitEthernet1/2/1.
    if switch and (match := re.fullmatch(
            r"(?:\d+(?:\.\d+)?)?(?:gigabit|fast)ethernet(\d+/\d+(?:/\d+(?::\d)?)?)", port, re.I)):
        if any(row.port == match[1] for row in switch.interfaces):
            return match[1]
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
        untyped = self.switch.macs_untyped
        macs = {m.mac for r in self.rows for m in r.macs
                if m.vlan == vlan and (untyped or m.entry_type.casefold() == "dynamic")}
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
        self.qualified = defaultdict(set)
        self.hosts = []
        for index, switch in enumerate([*switches, *unpolled]):
            self.hosts.append(switch.host)
            for value in (switch.host, getattr(switch, "hostname", "")):
                if value:
                    self.devices[_identity(value)].add(index)
                    if not _is_address(value):
                        short, dot, _ = _identity(value).partition(".")
                        self.short_names[short].add(index)
                        if dot:
                            self.qualified[short].add(index)

    def resolve(self, neighbour: NeighborEntry) -> tuple[set[int], str]:
        if neighbour.discovery_limit:
            return set(), neighbour.discovery_limit
        device = _identity(neighbour.device_id)
        names = self.devices.get(device, set())
        if not _is_address(device) and not re.fullmatch(r"[a-f0-9]{4}(?:\.[a-f0-9]{4}){2}", device):
            # Different FQDNs never match solely because they share a first label.
            if "." not in device:
                names = self.short_names.get(device, set())
            elif not names:
                short = device.partition(".")[0]
                names = self.devices.get(short, set())
                if names and self.qualified.get(short):
                    # An advertised FQDN cannot fall back to an alias of a
                    # different qualified switch, even if it has a short name.
                    return set(), "Conflicting identity"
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


def port_index(switch: ParsedSwitchData, ends: list[End]) -> dict[str, End | None]:
    """A shared ambiguity check for inventory rows, aliases and LAG members."""
    ports = {}
    for end in ends:
        lag = end.rows[0].lag or end.rows[0].member_of
        members = lag.members if lag else []
        for port in [end.port, *(r.entry.port for r in end.rows), *members]:
            key = port_key(port, switch)
            if key and ports.setdefault(key, end) is not end:
                ports[key] = None
    for key, total in Counter(port_key(p.port, switch) for p in switch.ports_and_lags).items():
        if total > 1:
            ports[key] = None
    return ports


class Cables:
    """Which switch LLDP puts at the other end of each port or bundle.

    LLDP stops at the first switch. FastIron passes CDP on unread by default, so
    Ciscos can list each other across it.
    """
    ALONE = "CDP only · direct link unverified"
    BEYOND = "Seen through another switch"

    def __init__(self, switches: dict):
        self.named = defaultdict(set)
        self.fastiron = {key for key, s in switches.items() if s.av.vendor == "Ruckus"
                         or any(re.fullmatch(r"\d+/\d+/\d+", i.port) for i in s.interfaces)}

    def add(self, local, source, remote, target):
        self.named[local].add(target)
        if remote:
            self.named[remote].add(source)

    def doubt(self, local, source, remote, target) -> str:
        """What stops a CDP report from naming the switch on this cable."""
        near, far = self.named.get(local, set()), self.named.get(remote, set())
        if target in near or source in far:
            return ""
        if (near | far) & self.fastiron:
            return self.BEYOND
        return self.ALONE if self.fastiron else ""


def topology(switches: list[ParsedSwitchData]) -> list[End]:
    devices = DeviceIndex(switches)
    ends = []
    ports = []
    for switch in switches:
        grouped = grouped_ports(switch)
        ends.extend(grouped)
        ports.append(port_index(switch, grouped))

    claims = defaultdict(set)
    candidates = []
    cables = Cables(dict(enumerate(switches)))
    reports = ((index, n) for index, switch in enumerate(switches) for n in switch.neighbors)
    for index, neighbour in sorted(reports, key=lambda pair: pair[1].protocol == "CDP"):
        near = index, port_key(neighbour.local_port, switches[index])
        local = ports[index].get(near[1])
        if not local:
            continue
        if neighbour.discovery_limit:
            # A phone may also advertise bridge capability. It cannot
            # turn its own port into an uplink or validate another claim.
            claims[near].add(None)
            continue
        matches, _ = devices.resolve(neighbour)
        target = next(iter(matches)) if len(matches) == 1 else None
        if not neighbour.via_fdp and (
            re.search(r"\b(?:bridge|switch|router|[BSR])\b", neighbour.capabilities, re.I) or matches
        ):
            local.bridge = True
            local.protocols.add(neighbour.protocol)
        known = target not in (None, index) and not neighbour.contradicts_itself
        far = other = None
        if known:
            far = target, port_key(neighbour.remote_port, switches[target])
            if not neighbour.limit or neighbour.describes_port:
                other = ports[target].get(far[1])
        doubt = ""
        if neighbour.protocol == "LLDP" and known:
            cables.add(local, index, other, target)
        elif neighbour.protocol == "CDP" and not neighbour.contradicts_itself:
            doubt = cables.doubt(local, index, other, target)
        if doubt == cables.BEYOND:
            continue
        if not other:
            claims[near].add((target, None) if known else None)
            continue
        claims[near].add(far)
        claims[far].add(near)
        # An indirect sighting can expose a conflict, never create a peer.
        if not neighbour.via_fdp and not doubt:
            candidates.append((near, far, local, other, neighbour.protocol))

    # Preserve the bridge observation but withhold a particular peer when
    # reports disagree about a physical socket. LAG members remain distinct.
    # A report that names the same peer without its port is not a rival.
    for near, far, local, other, protocol in candidates:
        if claims[near] <= {far, (far[0], None)} and claims[far] <= {near, (near[0], None)}:
            local.peers.add(other)
            other.peers.add(local)
            other.protocols.add(protocol)

    return ends
