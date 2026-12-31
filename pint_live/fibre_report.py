"""Relate optical readings to physical ports in the open poll only."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
import re

from pint_live.av.topology import port_key
from pint_live.fibre import STATUS, FibreSample, Optic
from pint_live.models import ParsedSwitchData, Poll
from pint_live.switch_map import build_map


# Compare at capture time, so reopening a saved poll never changes its result.
MAX_SKEW = 300
_PHYSICAL = re.compile(r"(?:(?:\d+/)?[a-z]\d+|(?:gi|fa|te|tw|fi|fif|twe|fo|fou|hu|et)?\d+(?:/\d+){0,3}(?::\d)?)", re.I)


def assessment(optic, polled_at):
    if optic.status != "present":
        return STATUS[optic.status]
    if polled_at and abs((datetime.fromisoformat(optic.timestamp) - polled_at.astimezone()).total_seconds()) > MAX_SKEW:
        return "Stale"
    states = {metric.assessment for metric in optic.readings.values()}
    states.update(level.title() for level in optic.module_alerts.values())
    for state in ("Alarm", "Warning"):
        if state in states:
            return state
    if not states or states == {"Unknown"}:
        return "Unknown"
    if not optic.partial and not optic.lane_uncertain and states == {"Within limits"} and {"tx", "rx"} <= optic.readings.keys():
        return "Within limits"
    return "Measured"


def reading(optic, key):
    metric = optic.readings.get(key) if optic else None
    if not metric or metric.value is None:
        return "Unknown"
    return f"{metric.value} {metric.unit}"


@dataclass(eq=False)
class FibreRow:
    switch: ParsedSwitchData
    optic: Optic | None
    state: str
    port: str = ""     # Unique Results row, if available.
    gap: FibreSample | None = None
    peer: "FibreRow | None" = None
    pairing: str = ""
    device: str = ""

    @property
    def label(self):
        return f"{self.device} {self.optic.port}" if self.optic else self.device

    def direction(self, reverse=False):
        if not self.peer:
            return ""
        source, destination = (self.peer, self) if reverse else (self, self.peer)
        return f"Tx {reading(source.optic, 'tx')}  →  Rx {reading(destination.optic, 'rx')}"


def _measured_direction(source, destination):
    tx = source.optic.readings.get("tx")
    rx = destination.optic.readings.get("rx")
    return tx and rx and tx.value is not None and rx.value is not None


def _peers(network):
    """Match the actual advertised port names, never the map's collapsed LAG."""
    outgoing = defaultdict(set)
    claims = defaultdict(set)
    for link in network.links:
        if link.beyond:
            continue
        for sender, report in link.reports:
            receiver = link.target if sender is link.source else link.source
            local = sender, port_key(report.local_port, sender.record)
            far = receiver, port_key(report.remote_port, receiver.record if receiver and not receiver.unknown else None)
            if link.issue or not link.local or not link.remote:
                claims[local].add(None)
                claims[far].add(None)
                continue
            if report.via_fdp:
                continue  # Same pair, but an indirect report cannot validate the reverse.
            outgoing[local].add(far)
            claims[local].add(far)
            claims[far].add(local)
    return {local: far for local, targets in outgoing.items() for far in targets
            if len(claims[local]) == len(claims[far]) == 1 and local in outgoing.get(far, ())}


def fibre_rows(poll: Poll) -> list[FibreRow]:
    network = build_map(poll)
    peers = _peers(network)
    rows = []
    groups = defaultdict(list)
    for node in network.switches:
        if node.unknown or not node.record.fibre.requested:
            continue
        switch = node.record
        counts = Counter(port_key(i.port, switch) for i in switch.interfaces)
        ports = {}
        for entry in switch.interfaces:
            key = port_key(entry.port, switch)
            end, issue = node.lookup(entry.port)
            if (not issue and counts[key] == 1 and _PHYSICAL.fullmatch(key)
                    and any(not row.lag and row.entry is entry for row in end.rows)):
                ports[key] = entry.port
        for optic in switch.fibre.optics:
            key = port_key(optic.port, switch)
            item = FibreRow(switch, optic, assessment(optic, switch.polled_at), ports.get(key, ""))
            item.device = node.label
            groups[node, key].append(item)
            rows.append(item)
        for sample in switch.fibre.samples:
            if sample.outcome != "Read" or not switch.fibre.optics:
                state = sample.outcome if sample.outcome != "Read" else "Unknown"
                rows.append(FibreRow(switch, None, state, gap=sample, device=node.label))

    for local, items in groups.items():
        far = peers.get(local)
        others = groups.get(far, [])
        if not items[0].port:
            reason = "No unique physical port in Results."
        elif not far:
            reason = "No unique reciprocal physical link in Map."
        elif not others or not others[0].port:
            reason = "No matching optical evidence at the far end."
        elif (len(items) != 1 or len(others) != 1 or
              any(r.optic.lane or r.optic.lane_uncertain for r in (items[0], others[0]))):
            reason = "Multiple readings or lanes. Lane alignment is unknown."
        elif any(row.state == "Stale" for row in (items[0], others[0])):
            reason = "Stale reading. Check both ends again."
        elif any(row.optic.status != "present" for row in (items[0], others[0])):
            reason = "Optical diagnostics unavailable at one or both ends."
        elif abs((datetime.fromisoformat(items[0].optic.timestamp)
                  - datetime.fromisoformat(others[0].optic.timestamp)).total_seconds()) > MAX_SKEW:
            reason = "Samples more than five minutes apart."
        elif not (_measured_direction(items[0], others[0]) or _measured_direction(others[0], items[0])):
            reason = "No direction has both a measured Tx and a measured Rx."
        else:
            reason = "Reciprocal physical ports in Map."
            items[0].peer = others[0]
        for item in items:
            item.pairing = reason
    return rows
