"""Compare saved AV evidence, without collecting more data or changing inventory."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from pint_live.av.compare_igmp import compare_igmp
from pint_live.av.compare_qos import compare_qos
from pint_live.av.differences import GAP, MEMBERS, Delta
from pint_live.av.multicast import MulticastIndex
from pint_live.compare import Comparison, matched_switches
from pint_live.models import ParsedSwitchData, Poll, UnpolledSwitch
from pint_live.switch_map import Switch, SwitchMap


MAX_ROWS = 16_384  # a large selection can otherwise multiply every missing VLAN by every switch
Entry = ParsedSwitchData | UnpolledSwitch | None
_REPOLL = "Repeat both AV polls with the same switches, VLANs and read permissions."
_CHECK_GROUP = "Check the group, source filters and receiver reports again on this VLAN before tracing the path."


@dataclass(frozen=True)
class Finding:
    delta: Delta
    earlier: Entry
    later: Entry

    @property
    def name(self):
        for record in (self.later, self.earlier):
            if isinstance(record, ParsedSwitchData):
                return record.hostname or record.host
        return (self.later or self.earlier).host if self.later or self.earlier else "Poll"


@dataclass
class Review:
    before: Poll
    after: Poll
    rows: list[Finding]
    limited: bool = False

    def category(self, kind):
        return [item for item in self.rows if item.delta.kind == kind]


def has_av(poll: Poll) -> bool:
    return bool(poll.av_vlans or any(s.av.vendor or s.av.igmp or s.av.qos or s.av.gaps for s in poll.switches))


def vlan_scope(poll: Poll) -> str:
    if not has_av(poll):
        return "Ordinary poll"
    return "VLANs " + ", ".join(poll.av_vlans) if poll.av_vlans else "VLAN selection unknown"


def _selection(poll):
    return {str(int(v)) for v in poll.av_vlans}


def _availability(record, poll):
    if record is None:
        return "Not in poll"
    if isinstance(record, UnpolledSwitch):
        return "Not read · " + record.reason
    av = record.av
    if any(gap.lower().startswith(("unsupported platform", "unrecognised av")) for gap in av.gaps):
        return "\n".join(av.gaps)
    if not av.igmp and not av.qos:
        return "\n".join(av.gaps) or "No AV readings"
    if av.vendor == "Cisco IOS" and poll.app_version == "1.1.0":
        return "Legacy Cisco poll may include inferred settings"
    return ""


class _Snapshot:
    """Reuse Map's bounded group decoder, without constructing any neighbour links."""

    def __init__(self, poll, records):
        self.poll = poll
        self.selected = _selection(poll)
        self.nodes = {id(s): Switch(s) for s in records if isinstance(s, ParsedSwitchData)}
        self.index = MulticastIndex(SwitchMap(list(self.nodes.values()), []), self.selected)
        self.unscoped = {row.node for row in self.index.unscoped}
        self.by_vlan = defaultdict(dict)
        self.uncertain = {}
        for scope, rows in self.index.groups.items():
            for row in rows:
                key = (row.node, scope.vlan)
                if row.issue or not row.target:
                    self.uncertain[key] = f"{scope.address} · {row.reported} · {row.issue or 'Unknown member'}"
                    continue
                ports = self.by_vlan[key].setdefault(scope.address, {})
                ports[row.node.key(row.target)] = (row.target, tuple(sorted(row.sources)))

    def reading(self, record, vlan):
        return self.index.readings.get((self.nodes[id(record)], vlan))

    def members(self, reading, vlan):
        key = reading.node, vlan
        if self.index.limited:
            return "Group index limit reached", {}
        if reading.node in self.unscoped:
            return "Unclassified group evidence without a unique VLAN", {}
        if reading.coverage not in ("Groups reported", "Explicitly empty"):
            return reading.coverage, {}
        if key in self.uncertain:
            return self.uncertain[key], {}
        return reading.coverage, self.by_vlan.get(key, {})


def _port_text(ports, status):
    if not ports:
        return "Explicitly empty" if status == "Explicitly empty" else "Group not listed"
    parts = []
    for key in sorted(ports):
        label, sources = ports[key]
        if sources != ("",):
            label += " · " + ", ".join(source or "Source unspecified" for source in sources)
        parts.append(label)
    return "\n".join(parts)


def _member_detail(a, b):
    lines = []
    for side, ports, other in (("Only before", a, b), ("Only after", b, a)):
        keys = sorted(ports.keys() - other.keys())
        if keys:
            labels = ", ".join(ports[k][0] for k in keys[:8])
            extra = f" and {len(keys) - 8:,} more" if len(keys) > 8 else ""
            lines.append(f"{side} · {labels}{extra}")
    if any(a[k][1] != b[k][1] for k in a.keys() & b.keys()):
        lines.append("Reported source filters differ on a shared port.")
    return "\n".join(lines)


def _membership(vlan, old, new):
    left_status, left = old
    right_status, right = new
    scope = f"VLAN {vlan}"
    if any(status not in ("Groups reported", "Explicitly empty") for status in (left_status, right_status)):
        yield Delta(GAP, scope, "Group membership", left_status, right_status, _CHECK_GROUP,
                    "Incomplete group or port evidence cannot establish a listener change.")
        return
    for group in sorted(left.keys() | right.keys()):
        a, b = left.get(group, {}), right.get(group, {})
        if {k: v[1] for k, v in a.items()} == {k: v[1] for k, v in b.items()}:
            continue
        unknown = any(("" in a[k][1]) != ("" in b[k][1]) for k in a.keys() & b.keys())
        yield Delta(GAP if unknown else MEMBERS, scope, group,
                    _port_text(a, left_status), _port_text(b, right_status), _CHECK_GROUP,
                    "Source detail differs in coverage. A missing source is not a wildcard." if unknown else
                    _member_detail(a, b))


def _coverage(record):
    return "\n".join(sorted(set(record.av.gaps + record.problems))) or "No collection warning"


def _igmp_coverage(reading):
    if reading is None:
        return "VLAN not covered"
    return "Reported" if reading.igmp else reading.coverage


def _pair(left, right, before, after):
    a = _availability(before, left.poll)
    b = _availability(after, right.poll)
    if a or b:
        yield Delta(GAP, "Switch", "AV readings", a or "Read", b or "Read", _REPOLL)
        return
    if before.av.vendor != after.av.vendor:
        yield Delta(GAP, "Switch", "Platform", before.av.vendor or "Unknown", after.av.vendor or "Unknown",
                    "Confirm the switch identity and compare the same platform.")
        return
    if before.av.gaps or after.av.gaps or before.problems or after.problems:
        yield Delta(GAP, "Switch", "Collection notes", _coverage(before), _coverage(after), _REPOLL,
                    "Only readings available on both sides can show a change.")

    first, second = before.av.igmp, after.av.igmp
    if "*" in first and "*" in second:
        yield from compare_igmp(before, after, "*", first["*"], second["*"])
    elif "*" in first or "*" in second:
        yield Delta(GAP, "Global", "IGMP defaults", "Reported" if "*" in first else "Unknown",
                    "Reported" if "*" in second else "Unknown", _REPOLL)

    for vlan in sorted(left.selected & right.selected, key=int):
        old, new = left.reading(before, vlan), right.reading(after, vlan)
        if not old or not old.igmp or not new or not new.igmp:
            yield Delta(GAP, f"VLAN {vlan}", "IGMP readings",
                        _igmp_coverage(old), _igmp_coverage(new), _REPOLL)
            continue
        yield from compare_igmp(before, after, vlan, old.igmp, new.igmp)
        yield from _membership(vlan, left.members(old, vlan), right.members(new, vlan))
    if not before.av.qos and not after.av.qos:
        yield Delta(GAP, "Switch", "QoS", "No readings", "No readings", _REPOLL)
    else:
        yield from compare_qos(before, after)


def compare_av(comparison: Comparison) -> Review:
    """Use the inventory comparison's chronology and exact successful switch pairs."""
    before, after = comparison.before, comparison.after
    review = Review(before, after, [])
    if not (has_av(before) or has_av(after)):
        return review
    if not (has_av(before) and has_av(after)):
        review.rows.append(Finding(Delta(GAP, "Poll", "AV coverage", vlan_scope(before), vlan_scope(after),
                                         _REPOLL, "An ordinary poll has no AV evidence."), None, None))
        return review
    pairs = matched_switches(before, after)
    left = _Snapshot(before, (a for a, _ in pairs))
    right = _Snapshot(after, (b for _, b in pairs))
    if not left.selected or not right.selected or left.selected != right.selected:
        review.rows.append(Finding(Delta(GAP, "Poll", "VLAN selection", vlan_scope(before), vlan_scope(after),
                                         _REPOLL, "Only VLANs selected in both polls are compared. "
                                         "Global and port settings have their own scopes."), None, None))
    for a, b in pairs:
        for change in _pair(left, right, a, b):
            if len(review.rows) >= MAX_ROWS:
                review.limited = True
                review.rows.append(Finding(Delta(GAP, "Poll", "Comparison limit", "Partial", "Partial",
                                                 "Compare a smaller set of switches or VLANs.",
                                                 f"Stopped after {MAX_ROWS:,} rows. Further differences may be missing."),
                                           None, None))
                return review
            review.rows.append(Finding(change, a, b))
    return review
