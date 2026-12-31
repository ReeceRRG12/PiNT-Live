"""Bounded inspection of VLAN evidence on the existing neighbour map."""

from __future__ import annotations

import re
from collections import defaultdict, deque
from dataclasses import dataclass

from pint_live.switch_map import Link, Switch, SwitchMap
from pint_live.vlan_evidence import PortEvidence, describe

MAX_HOPS = 16
MAX_PATHS = 12
MAX_VISITS = 1024
MAX_STEPS = 4096
NATIVE_MISMATCH = "Native VLAN mismatch"


@dataclass(frozen=True)
class Point:
    node: Switch
    port: str

    @property
    def label(self):
        return f"{self.node.label} / {self.port}"

    @property
    def title(self):
        return f"{self.node.title} / {self.port}"


def choices(graph: SwitchMap) -> list[Point]:
    """Exclude ambiguous aliases and absent bundle members from the picker."""
    return [Point(node, row.entry.port) for node in graph.switches for end in node.ends
            for row in end.rows if node.lookup(row.entry.port)[0] is end]


@dataclass(frozen=True)
class Step:
    label: str
    outgoing: Point | None
    incoming: Point | None
    near: PortEvidence | None
    far: PortEvidence | None
    source: str
    fault: str = ""
    gap: str = ""

    @property
    def unread(self):
        """The ports are connected, but this vendor's poll has no forwarding state."""
        return any(e and e.state == "Connected" for e in (self.near, self.far))

    @property
    def status(self):
        agrees = "Evidence agrees" + (" · forwarding not read" if self.unread else "")
        return self.fault or self.gap or agrees


@dataclass
class Path:
    steps: list[Step]
    reached: bool

    @property
    def first_issue(self):
        return next((s for s in self.steps if s.fault), None)

    @property
    def last_verified(self):
        last = None
        for step in self.steps:
            if step.fault or step.gap:
                break
            if step.outgoing and step.incoming:
                last = step
        return last

    @property
    def summary(self):
        last = self.last_verified
        text = (f"Last verified {last.label.lower()} to {last.incoming.label}" if last else
                "No verified inter-switch hop")
        if self.first_issue:
            step = self.first_issue
            return f"{text}. First issue at {step.label.lower()} · {step.fault}"
        gap = next((s for s in self.steps if s.gap), None)
        if gap:
            where = "Map gap" if gap.label == "Gap" else f"Check {gap.label.lower()}"
            return f"{text}. {where} · {gap.gap}"
        if len(self.steps) == 2:
            return "Both ports are on the same switch. No inter-switch hop to check."
        note = " Forwarding was not read on every port." if any(s.unread for s in self.steps) else ""
        return f"{text}. No inconsistency seen in these readings.{note}"


@dataclass
class Trace:
    paths: list[Path]
    cycle: bool
    limited: bool
    gaps: bool

    @property
    def summary(self):
        n = sum(path.reached for path in self.paths)
        if n == 0:
            items = ["No complete route shown" if self.limited else "No complete route observed"]
        elif n == 1:
            items = ["One candidate route found"]
        else:
            items = [f"{n} candidate routes · actual path uncertain"]
        if self.cycle:
            items.append("Loop or parallel links")
        if self.limited:
            items.append("Trace limit reached")
        if self.gaps:
            items.append("Incomplete map evidence")
        return " · ".join(items) + ". A poll cannot prove packet delivery."


def _compare(a, b=None):
    """Report only explicit contradictions. Link up is not forwarding evidence."""
    sides = (a, b) if b else (a,)
    if any(e.state == "Blocked" for e in sides):
        return "Blocked link", ""
    if any(e.state == "Down" for e in sides):
        return "Link down", ""
    if any(e.membership == "Conflict" or e.state == "Conflict" for e in sides):
        return "", "Conflicting port evidence"
    mismatch = NATIVE_MISMATCH if b and a.native and b.native and a.native != b.native else ""
    if any(e.membership == "Excluded" for e in sides):
        # This stops the VLAN being traced, so name it first.
        return " · ".join(filter(None, ("Missing tag" if b else "VLAN excluded", mismatch))), ""
    if mismatch:
        return mismatch, ""
    if b and {a.membership, b.membership} == {"Tagged", "Untagged"}:
        return "Tagged / untagged mismatch", ""
    for e in sides:
        if e.warning:
            return "", e.warning
        if e.membership == "Unknown":
            return "", "VLAN membership unknown"
        if e.state not in ("Forwarding", "Connected"):
            return "", "Forwarding unknown"
    if b and not all(e.native or e.no_native for e in sides):
        return "", "Native VLAN unknown"
    return "", ""


def _routes(graph, start, finish):
    """Breadth first, retaining parallel links and distinct simple paths.

    The map is already finite. Cap both the queue and the edge inspections so
    dense graphs and large fan-outs cannot make path enumeration unbounded.
    """
    adjacent = defaultdict(list)
    gaps = defaultdict(list)
    for link in graph.links:
        if link.issue or link.shared or not link.local or not link.remote or not link.target:
            # A phone is not a way on, nor is a switch that lies past the next one.
            if link.issue != "LLDP-MED endpoint" and not link.beyond:
                gaps[link.source].append(link)
            continue
        adjacent[link.source].append((link, link.target))
        adjacent[link.target].append((link, link.source))

    pending = deque([(start, (), frozenset([start]))])
    reached, partial = [], []
    seen_links, seen_nodes = set(), {start}
    cycle = limited = incomplete = partial_limited = False
    visits, steps = 1, 0
    while pending:
        node, route, visited = pending.popleft()
        if node is finish:
            if len(reached) == MAX_PATHS:
                limited = True
                break
            reached.append(route)
            continue
        if gaps[node]:
            incomplete = True
            # Keep separate stops for distinct reports, without ever creating
            # a route through an unpolled or ambiguously identified peer.
            room = MAX_PATHS - len(partial)
            partial_limited |= len(gaps[node]) > room
            partial.extend((route, node, link) for link in gaps[node][:room])
        extended = False
        for link, other in adjacent[node]:
            steps += 1
            if steps > MAX_STEPS:
                limited = True
                pending.clear()
                break
            if link not in seen_links:
                seen_links.add(link)
                if other in seen_nodes:
                    cycle = True
                seen_nodes.add(other)
            if other in visited:
                continue
            if route:
                previous = route[-1][1]
                ingress = previous.local if node is previous.source else previous.remote
                egress = link.local if node is link.source else link.remote
                if ingress is egress:
                    incomplete = True
                    continue
            if len(route) >= MAX_HOPS or visits >= MAX_VISITS:
                limited = True
                continue
            pending.append((other, route + ((node, link),), visited | {other}))
            visits += 1
            extended = True
        if not extended and not gaps[node]:
            if len(partial) < MAX_PATHS:
                partial.append((route, node, None))
            else:
                partial_limited = True
    if reached:
        return [(route, None, None) for route in reached], cycle, limited, incomplete
    partial.sort(key=lambda p: (p[2] is None, -len(p[0])))
    return partial or [((), start, None)], cycle, limited or partial_limited, True


def trace(graph: SwitchMap, start: Point, finish: Point, vlan: str) -> Trace:
    """Work exclusively from this map. A non-response never bridges two links."""
    vlan = vlan.strip()
    if not re.fullmatch(r"[0-9]{1,4}", vlan) or not 1 <= int(vlan) <= 4094:
        raise ValueError("Enter one VLAN ID from 1 to 4094.")
    vlan = str(int(vlan))
    if start == finish:
        raise ValueError("Choose two different ports.")
    evidence = {}

    def read(point, selected=False):
        end, issue = point.node.lookup(point.port)
        if issue or (selected and (point.node not in graph.switches or
                                   not any(r.entry.port == point.port for r in end.rows))):
            raise ValueError("Choose a known, unambiguous port in this poll.")
        key = end, point.port if selected else ""
        if key not in evidence:
            evidence[key] = describe(end, vlan, key[1])
        return evidence[key]

    a, b = read(start, True), read(finish, True)
    routes, cycle, limited, gaps = _routes(graph, start.node, finish.node)
    paths = []
    # Evaluate each logical link once when several paths overlap.
    statuses = {}
    for route, stop, missing in routes:
        steps = [Step("Start", None, start, None, a, "Selected ingress", *_compare(a))]
        for number, (node, link) in enumerate(route, 1):
            if node is link.source:
                out = Point(node, link.local.port)
                into = Point(link.target, link.remote.port)
            else:
                out = Point(node, link.remote.port)
                into = Point(link.source, link.local.port)
            near, far = read(out), read(into)
            if link not in statuses:
                statuses[link] = link.status
            status = statuses[link]
            check = _compare(near, far) if status == "Reciprocal" else ("", status + " report")
            steps.append(Step(f"Hop {number}", out, into, near, far,
                              f"{link.protocols} · {status}", *check))
        if stop:
            out = None
            reason = "No onward link established"
            source = stop.title
            if missing:
                if missing.local:
                    out = Point(stop, missing.local.port)
                source = missing.caption
                if missing.target and missing.target.unknown:
                    reason = f"{missing.target.title} did not answer"
                    source += " · " + missing.target.record.reason
                else:
                    reason = missing.status
            steps.append(Step("Gap", out, None, read(out) if out else None, None, source, gap=reason))
        else:
            steps.append(Step("End", finish, None, b, None, "Selected egress", *_compare(b)))
        paths.append(Path(steps, stop is None))
    return Trace(paths, cycle, limited, gaps)
