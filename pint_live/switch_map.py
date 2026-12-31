"""Directed, offline neighbour evidence for ordinary and AV polls."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from pint_live.av.topology import Cables, DeviceIndex, End, grouped_ports, name, port_index, port_key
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
        self._ports = port_index(self.record, self.ends)

    def key(self, port: str) -> str:
        return port_key(port, None if self.unknown else self.record)

    def lookup(self, port: str) -> tuple[End | None, str]:
        key = self.key(port)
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
    shared: bool = False
    beyond: bool = False        # LLDP names another switch on this cable.

    @property
    def drawable(self):
        return self.local is not None and self.target is not None and not self.beyond and (
            self.remote is not None or (self.target.unknown and self.issue == "One-sided · peer unknown")
        )

    @property
    def status(self):
        if self.issue:
            return self.issue
        if self.shared:
            return "Shared port · conflicting reports"
        # Two members advertised in opposite directions do not validate
        # each other. A port-channel report can only confirm the parent.
        pairs = {(sender, sender.key(n.local_port),
                  (self.target if sender is self.source else self.source).key(n.remote_port))
                 for sender, n in self.reports if not n.via_fdp}
        paired = [
            (self.target if sender is self.source else self.source, far, near) in pairs
            for sender, near, far in pairs
        ]
        if paired and all(paired):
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
    outgoing = defaultdict(set)
    unresolved = defaultdict(set)
    ambiguous = set()
    nameless = set()
    legacy = re.match(r"^(?:0|1\.[0-5])\.", poll.app_version)
    # Establish physical pairs before grouping by bundle. An FDP sighting can
    # accompany the exact pair in either direction, never supply the reverse.
    direct_pairs = set()
    cables = Cables({node: node.record for node in switches if not node.unknown})
    reports = ((switches[i], n) for i, record in enumerate(poll.switches) for n in record.neighbors)
    for source, report in sorted(reports, key=lambda pair: (pair[1].via_fdp, pair[1].protocol == "CDP")):
        local, local_issue = source.lookup(report.local_port)
        matches, issue = devices.resolve(report)
        target = switches[next(iter(matches))] if len(matches) == 1 else None
        remote = None
        limit = report.limit
        if report.describes_port and target and target.lookup(report.remote_port)[0]:
            limit = ""
        if limit:
            issue = limit
        elif target is source:
            target, issue = None, "Self report"
        elif target and target.unknown:
            issue = "One-sided · peer unknown"
        elif target:
            remote, issue = target.lookup(report.remote_port)
        issue = issue or local_issue
        far = target.key(report.remote_port) if target else port_key(report.remote_port)
        physical = source, source.key(report.local_port)
        opposite = target, far
        if report.via_fdp:
            if local and remote and frozenset((physical, opposite)) not in direct_pairs:
                unresolved[opposite].add(None)
                unresolved[physical].add(None)
                remote, issue = None, "Direct link unverified"
            elif target and target.unknown and not report.issue:
                issue = "Direct link unverified · peer unknown"
        doubt = ""
        if local and report.protocol == "CDP" and not report.contradicts_itself:
            doubt = cables.doubt(local, source, remote, target)
        if doubt == cables.BEYOND or (doubt and remote):
            issue = doubt
        if local and target and report.protocol == "LLDP" and not report.contradicts_itself:
            cables.add(local, source, remote, target)
        if local and remote:
            key = frozenset((local, remote))
        else:
            identity = target or (report.device_id.casefold(), report.management_ip.casefold())
            key = (source, local or source.key(report.local_port), identity, far, issue)
        if key not in links:
            links[key] = Link(source, local, target, remote, issue)
        link = links[key]
        signature = (link, physical, far, report.protocol.casefold(), report.device_id.casefold(),
                     report.management_ip.casefold(), report.platform, report.capabilities,
                     report.port_id, report.port_source, report.port_description, report.issue,
                     report.med_device, report.med_policy, report.med_power)
        if signature in seen:
            continue
        link.reports.append((source, report))
        seen.add(signature)
        if doubt == cables.BEYOND:
            link.beyond = True
            continue
        if local and remote:
            if report.via_fdp:
                continue
            direct_pairs.add(frozenset((physical, opposite)))
            if (legacy and not report.port_source and report.protocol == "LLDP"
                    and re.fullmatch(r"[0-9]+/[0-9]+(?:/[0-9]+(?::[0-9])?)?", report.local_port)):
                # Older FastIron reports may have substituted a description
                # for a port ID. Keep the sighting visible with a warning.
                link.issue = "Unverified legacy port source"
            destinations[physical].add(link)
            destinations[opposite].add(link)
            outgoing[physical].add(opposite)
        elif local:
            # A complete return report with a non-unique name may describe the
            # same link. It cannot confirm the pair or prove a second cable.
            if issue == "Ambiguous peer" and report.remote_port and not report.via_fdp:
                ambiguous.add(physical)
            elif not (report.contradicts_itself or report.device_id or report.management_ip):
                # Something was heard, but it names nobody. That leaves the
                # port unconfirmed without contradicting its other reports.
                nameless.add(physical)
            else:
                unresolved[physical].add(None if report.contradicts_itself else target)

    # Do not treat two physical claims on the same socket as two confirmed
    # cables. Count the advertised members separately inside a logical LAG.
    for port, links_at_port in destinations.items():
        reciprocal = {peer for peer in outgoing[port] if port in outgoing.get(peer, ())}
        # A report that names the same peer without its port is not a rival.
        peers = {link.target if port[0] is link.source else link.source for link in links_at_port}
        if len(reciprocal) > 1 or unresolved[port] - peers or (reciprocal and port in ambiguous):
            for link in links_at_port:
                link.shared = True
        elif len(links_at_port) > 1:
            for link in links_at_port:
                if link.status == "One-sided":
                    link.issue = "Shared port · one-sided"
        if port in nameless:
            for link in links_at_port:
                if not link.shared:
                    link.issue = link.issue or "Another report on this port is incomplete"
    return SwitchMap(switches, sorted(links.values(), key=lambda link: (
        not link.drawable, link.status != "Reciprocal", link.caption.casefold()
    )))
