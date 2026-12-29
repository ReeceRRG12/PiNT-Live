"""Directed, offline neighbour evidence for ordinary and AV polls."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

from pint_live.av.topology import DeviceIndex, End, grouped_ports, name, port_key
from pint_live.models import NeighborEntry, ParsedSwitchData, Poll, UnpolledSwitch


@dataclass(eq=False)
class Switch:
    record: ParsedSwitchData | UnpolledSwitch
    repeated: bool = False
    ends: list[End] = field(default_factory=list)
    _ports: dict[str, End | None] = field(default_factory=dict)

    def __post_init__(self):
        if isinstance(self.record, UnpolledSwitch):
            return
        self.ends = grouped_ports(self.record)
        for end in self.ends:
            # A bundled port may appear only in the membership list. Keep it
            # with the bundle without manufacturing an interface status row.
            lag = end.rows[0].lag or end.rows[0].member_of
            members = lag.members if lag else []
            for port in [end.port, *(r.entry.port for r in end.rows), *members]:
                key = port_key(port)
                if key and self._ports.setdefault(key, end) is not end:
                    self._ports[key] = None

        # Conflicting exact rows can also be present in older poll files.
        for key, total in Counter(port_key(p.port) for p in self.record.interfaces).items():
            if total > 1:
                self._ports[key] = None

    def lookup(self, port: str) -> tuple[End | None, str]:
        key = port_key(port)
        if not key or key not in self._ports:
            return None, "Unknown port"
        end = self._ports[key]
        return end, "" if end else "Ambiguous port"

    @property
    def title(self):
        return name(self.record) if isinstance(self.record, ParsedSwitchData) else self.record.host

    @property
    def short(self):
        return getattr(self.record, "hostname", "") or self.record.host

    @property
    def label(self):
        return self.title if self.repeated else self.short

    @property
    def unknown(self):
        return isinstance(self.record, UnpolledSwitch)


@dataclass(eq=False)
class Link:
    """One logical pair, or an unresolved report retained for inspection."""
    source: Switch
    local: End | None
    target: Switch | None
    remote: End | None
    issue: str
    reports: list[tuple[Switch, NeighborEntry]] = field(default_factory=list)

    @property
    def drawable(self):
        return self.local is not None and self.target is not None and (
            self.remote is not None or self.target.unknown
        )

    @property
    def status(self):
        if self.issue:
            return self.issue
        # Two members advertised in opposite directions do not validate
        # each other. A port-channel report can only confirm the parent.
        pairs = {(sender, port_key(n.local_port), port_key(n.remote_port)) for sender, n in self.reports}
        paired = [
            (self.target if sender is self.source else self.source, far, near) in pairs
            for sender, near, far in pairs
        ]
        if all(paired):
            return "Reciprocal"
        return "Partly reciprocal" if any(paired) else "One-sided"

    @property
    def protocols(self):
        return " / ".join(sorted({n.protocol for _, n in self.reports if n.protocol}))

    @property
    def caption(self):
        _, first = self.reports[0]
        peer = self.target.label if self.target else first.device_id or first.management_ip or "Unknown"
        near = self.local.port if self.local else first.local_port or "?"
        far = self.remote.port if self.remote else first.remote_port or "?"
        return f"{self.source.label} {near}  ·  {peer} {far}"


@dataclass
class SwitchMap:
    switches: list[Switch]
    links: list[Link]


def build_map(poll: Poll) -> SwitchMap:
    """Group after resolving both ports. Keep uncertain sightings off the drawing."""
    devices = DeviceIndex(poll.switches, poll.unpolled)
    switches = [Switch(item) for item in [*poll.switches, *poll.unpolled]]
    counts = Counter(s.short.casefold() for s in switches)
    for node in switches:
        node.repeated = counts[node.short.casefold()] > 1
    links = {}
    seen = set()
    destinations = defaultdict(set)
    for index, record in enumerate(poll.switches):
        source = switches[index]
        for report in record.neighbors:
            local, local_issue = source.lookup(report.local_port)
            matches, issue = devices.resolve(report)
            target = switches[next(iter(matches))] if len(matches) == 1 else None
            remote = None
            if target is source:
                target, issue = None, "Self report"
            elif target and target.unknown:
                issue = "One-sided · peer unknown"
            elif target:
                remote, issue = target.lookup(report.remote_port)
            issue = issue or local_issue
            if local and remote:
                key = frozenset((local, remote))
            else:
                identity = target or (report.device_id.casefold(), report.management_ip.casefold())
                key = (source, local or port_key(report.local_port), identity, port_key(report.remote_port))
            if key not in links:
                links[key] = Link(source, local, target, remote, issue)
            link = links[key]
            physical = (source, port_key(report.local_port))
            signature = (link, physical, port_key(report.remote_port), report.protocol.casefold(),
                         report.device_id.casefold(), report.management_ip.casefold())
            if signature not in seen:
                link.reports.append((source, report))
                seen.add(signature)
                if local and remote:
                    destinations[physical].add(link)
                    destinations[target, port_key(report.remote_port)].add(link)

    # Several neighbours can advertise on a shared port. Do not present
    # competing one-sided claims as separate confirmed point-to-point cables.
    for claims in destinations.values():
        if len(claims) > 1:
            for link in claims:
                if link.status == "One-sided":
                    link.issue = "Shared port · one-sided"
    return SwitchMap(switches, sorted(links.values(), key=lambda link: (
        not link.drawable, link.status != "Reciprocal", link.caption.casefold()
    )))
