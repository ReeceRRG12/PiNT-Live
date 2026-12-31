"""Compare reported QoS at its own scope. Never copy a parent change to every member."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
import re

from pint_live.av.differences import CONFIG, GAP, OBSERVED, Delta
from pint_live.av.models import Qos
from pint_live.av.topology import port_key
from pint_live.models import ParsedSwitchData


_FIELDS = (
    ("trust", "QoS trust", "Check the trust boundary and the effective ingress trust state."),
    ("policy", "QoS policy", "Compare the attached policy, direction and class actions on this interface."),
    ("mapping", "QoS mapping", "Check which queue or traffic class each AV codepoint uses."),
    ("scheduling", "QoS scheduling", "Compare queue weights and priority settings at the same scope."),
    ("handling", "DSCP handling", "Verify ingress and egress DSCP and check which policy classes matched."),
)
_COVERAGE = "Repeat both reads with the same permissions and check the port and bundle names."
_DERIVED = {"preserve": "Preservation indicated", "reset": "Possible reset"}


def _normal(value: str) -> tuple[str, ...]:
    # Vendor summaries are lists. Keep actions attached to their input/output
    # policy so moving a rewrite from ingress to egress remains visible.
    sections = re.split(r",\s*(?=(?:input|output) )", " ".join(value.split()))
    result = []
    for section in sections:
        parts = section.split(", ")
        if parts[0].startswith(("input ", "output ")):
            result.append(", ".join([parts[0], *sorted(parts[1:])]))
        else:
            result.extend(parts)
    return tuple(sorted(result))


class _Snapshot:
    """Resolve only unique names, including aliases in older saved polls."""

    def __init__(self, switch: ParsedSwitchData):
        self.switch = switch
        self._warnings = {}
        self.inventory = defaultdict(list)
        self.parents = defaultdict(set)
        self.records = defaultdict(list)
        self.inventory["*"].append(("Global", ""))
        for entry in switch.interfaces:
            self.inventory[port_key(entry.port, switch)].append(("Port", entry.port))
        for lag in switch.lags:
            label = lag.interface or f"lg{lag.lag_id}"
            key = port_key(label, switch)
            self.inventory[key].append(("Bundle", label))
            for member in lag.members:
                self.parents[port_key(member, switch)].add(key)
        for name, record in switch.av.qos.items():
            self.records[port_key(name, switch)].append(record)

    def scope(self, key):
        if not key or not self.inventory[key]:
            return "Unmatched", key or "unnamed port"
        if len(self.inventory[key]) != 1 or len(self.records.get(key, ())) > 1:
            return "Ambiguous", key
        return self.inventory[key][0]

    def record(self, key):
        values = self.records.get(key)
        return values[0] if values and len(values) == 1 else Qos()

    def unset(self, key, attr):
        """A configuration read in full shows that trust or a policy is not there.

        A bundle or global setting may still apply where a port has none of its own.
        """
        if attr not in ("trust", "policy") or self.incomplete(attr) or getattr(self.record(key), attr).strip():
            return False
        records = [r for parent in self.parents.get(key, ()) for r in self.records.get(parent, ())]
        if key != "*":
            records += [r for r in self.records.get("*", ()) if not r.platform_default]
        return not any(getattr(record, attr) for record in records)

    def context(self, key, attr):
        """Show the other layers for inspection, never as substitute readings."""
        lines = []
        record = self.record(key)
        if attr.endswith("handling") and record.reason:
            lines.append(record.reason)
        parents = self.parents.get(key, set())
        if len(parents) > 1:
            lines.append("Ambiguous bundle membership")
        elif parents:
            parent, = parents
            kind, name = self.scope(parent)
            if kind != "Bundle":
                lines.append("Bundle unknown")
            else:
                value = getattr(self.record(parent), attr)
                lines.append(f"Member of {name}" + (f" · {value}" if value else ""))
        if key != "*":
            default = self.record("*")
            value = getattr(default, attr)
            if value and not default.platform_default:
                lines.append(f"Global · {value}")
        return " · ".join(lines)

    def incomplete(self, attr):
        if attr in self._warnings:
            return self._warnings[attr]
        reasons = [*self.switch.av.gaps, *self.switch.warnings]
        if attr.startswith("observed"):
            commands = {
                "observed": ("show mls qos interface",),
                "observed_policy": ("show policy-map interface",),
                "observed_mapping": ("show mls qos maps", "show qos-tos"),
                "observed_scheduling": ("show mls qos interface queueing", "show qos-profiles"),
                "observed_handling": ("show mls qos interface", "show policy-map interface"),
            }[attr]
            if attr in ("observed", "observed_handling"):
                reasons = [g for g in reasons if not g.startswith("show mls qos interface queueing")]
        else:
            commands = ("show running-config",)
            if self.switch.av.vendor == "HP/Aruba":
                commands += ("show qos type-of-service", "ToS evidence")
                if attr == "mapping":
                    commands += ("show qos queue-config",)
                if attr == "scheduling":
                    commands += ("show bandwidth",)
        self._warnings[attr] = min((g for g in reasons if g.startswith(commands)), default="")
        return self._warnings[attr]


def _reading(snapshot, key, attr):
    qos = snapshot.record(key)
    value = getattr(qos, attr).strip()
    if not value:
        return "Unknown", False
    if qos.platform_default and attr in ("trust", "handling"):
        return f"{value} (inferred default)", False
    if attr.endswith("handling"):
        label = _DERIVED.get(value, "Unknown")
        return label, value in _DERIVED
    if value.casefold() in {"unknown", "unavailable", "unsupported", "custom scheduler profile"}:
        return value, False
    return value, "unresolved" not in value.casefold()


def _inheritance(left, right):
    # A move between two unchanged bundles may still change what a member
    # inherits. Do not promote this possibility to a change in port policy.
    for key in sorted(left.parents.keys() | right.parents.keys()):
        old, new = left.parents.get(key, set()), right.parents.get(key, set())
        if old == new or not (any(p in left.records for p in old) or any(p in right.records for p in new)):
            continue
        if left.scope(key)[0] == right.scope(key)[0] == "Port":
            yield Delta(GAP, f"Port {right.scope(key)[1]}", "QoS inheritance",
                        left.context(key, "policy") or "Bundle unknown",
                        right.context(key, "policy") or "Bundle unknown",
                        "Check active bundle membership and the effective policy on this member.",
                        "The two polls do not establish the same parent bundle.")


def compare_qos(before: ParsedSwitchData, after: ParsedSwitchData) -> Iterator[Delta]:
    """Yield direct setting and observation differences, keeping uncertainty separate."""
    left, right = _Snapshot(before), _Snapshot(after)
    yield from _inheritance(left, right)
    for key in sorted(left.records.keys() | right.records.keys()):
        old, new = left.scope(key), right.scope(key)
        scope = " ".join(new if right.inventory[key] else old).strip()
        if old[0] != new[0] or old[0] in ("Ambiguous", "Unmatched"):
            if old != new or sorted(left.records[key], key=repr) != sorted(right.records[key], key=repr):
                yield Delta(GAP, scope, "QoS scope", old[0], new[0], _COVERAGE,
                            "A unique port or bundle is required in both inventories.")
            continue
        for field, label, check in _FIELDS:
            observed = "observed" if field == "trust" else "observed_" + field
            for kind, attr in ((CONFIG, field), (OBSERVED, observed)):
                a, a_known = _reading(left, key, attr)
                b, b_known = _reading(right, key, attr)
                if a == b or _normal(a) == _normal(b):
                    continue
                if left.unset(key, attr):
                    a, a_known = "Not configured", True
                if right.unset(key, attr):
                    b, b_known = "Not configured", True
                earlier, later = left.incomplete(attr), right.incomplete(attr)
                notes = []
                if field == "handling":
                    notes.append("Inferred from the reported settings or state. Packet markings were not measured.")
                if key == "*":
                    notes.append("Global scope only. Check for local overrides.")
                elif new[0] == "Bundle":
                    notes.append("Bundle scope only. Check inherited settings and overrides on individual members.")
                for side, snapshot, warning in (("Earlier", left, earlier), ("Later", right, later)):
                    context = snapshot.context(key, attr)
                    if warning or context:
                        notes.append(" · ".join(filter(None, (side, context, warning))))
                if not (a_known and b_known) or earlier or later:
                    layer = "Configured" if kind == CONFIG else "Observed"
                    yield Delta(GAP, scope, f"{layer} {label}", a, b, _COVERAGE, "\n".join(notes))
                else:
                    yield Delta(kind, scope, label, a, b, check, "\n".join(notes))
