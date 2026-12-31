"""AV inventory and evidence-based checks shared by Results and Excel."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
import re

from pint_live.av.models import THIS_SWITCH, Igmp
from pint_live.av.topology import End, handling, name, port_key, qos_field, topology
from pint_live.models import Poll

FAULT = "Suspected fault"
UNKNOWN = "Unknown"
OBS = "Observation"


def vlan_ids(text: str) -> tuple[str, ...]:
    parts = re.split(r"[\s,]+", text.strip())
    if not all(re.fullmatch(r"[0-9]{1,4}", part) and 1 <= int(part) <= 4094 for part in parts):
        raise ValueError("Enter VLAN IDs from 1 to 4094, separated by commas or spaces.")
    return tuple(map(str, sorted(set(map(int, parts)))))


@dataclass(frozen=True)
class Finding:
    sheet: str
    level: str
    check: str
    vlan: str
    where: str
    evidence: str
    impact: str
    next_check: str

    @property
    def values(self):
        return (self.level, self.check, self.vlan, self.where, self.evidence, self.impact, self.next_check)


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    igmp: list[tuple] = field(default_factory=list)
    qos: list[tuple] = field(default_factory=list)

    def coverage(self, switch, vlan, detail, sheet="Both"):
        self.findings.append(Finding(
            sheet, UNKNOWN, "Coverage", vlan, switch, detail,
            "Missing evidence can hide a change in multicast forwarding or priority.",
            "Check the model, command support and read permissions before repeating the poll.",
        ))


def _links(ends: list[End], vlans, report):
    """Pair only unambiguous endpoints, once. Never infer a fault from absent trust."""
    seen = set()
    for local in ends:
        if local in seen or not local.role:
            continue
        peer = next(iter(local.peers)) if len(local.peers) == 1 else None
        if peer and len(peer.peers) != 1:
            peer = None
        pair = [local, peer] if peer else [local]
        seen.update(pair)
        for vid in vlans:
            present = [end for end in pair if end.carries(vid)]
            if not present:
                continue
            states, evidence = [], []
            for end in pair:
                state, detail = end.decision()
                if end not in present:
                    state, detail = "unknown", "VLAN carriage not established"
                elif not end.up:
                    state, detail = "unknown", f"Link not up. {detail}"
                states.append(state)
                detail = detail.removeprefix(f"{end.port} · ")
                evidence.append(f"{end.port} ({end.role}) · {detail}")
            if not peer:
                evidence.append("Peer ambiguous" if local.peers else "Peer not resolved in this poll")
            if "reset" in states:
                level, title = FAULT, "Possible DSCP break"
            elif not peer or "unknown" in states:
                level, title = UNKNOWN, "Uplink DSCP"
            else:
                level, title = OBS, "Uplink DSCP"
            report.findings.append(Finding(
                "QoS", level, title, vid, " ↔ ".join(end.label for end in pair),
                "\n".join(evidence),
                "Best-effort remarking can delay Dante or AES67 clock and audio packets under load.",
                "Confirm the link and VLAN, then compare ingress and egress DSCP, policy hits and queue counters at both ends.",
            ))


def _igmp_fields(local: Igmp, defaults: Igmp):
    # Keep the configured layer separate. Never project a configured querier
    # or a global snooping status into a VLAN's observed election.
    def configured(attr):
        value = getattr(defaults, attr)
        return getattr(local, attr) or (f"{value} (global)" if value else "")

    def leave(value, ports):
        return " · ".join(filter(None, (value, "Ports " + ", ".join(ports) if ports else "")))

    return (
        configured("snooping"), local.observed, configured("querier"), local.active,
        configured("interval"), local.observed_interval or (
            f"{defaults.observed_interval} (global)" if defaults.observed_interval else ""),
        configured("routers"), local.observed_routers,
        leave(configured("fast_leave"), local.fast_ports + defaults.fast_ports),
        leave(local.observed_fast_leave, local.observed_fast_ports + defaults.observed_fast_ports),
        "\n".join(local.groups),
    )


def _fast_leave(report, vid, ends, local, defaults):
    if (local.observed or local.snooping or defaults.snooping) == "Disabled":
        return
    for end in ends:
        if not end.up or not end.carries(vid):
            continue
        ports = {port_key(r.entry.port, end.switch) for r in end.rows} | {port_key(end.port, end.switch)}
        active = local.observed_fast_leave
        if not active and not local.fast_leave:
            active = defaults.observed_fast_leave
        setting = local.fast_leave or defaults.fast_leave
        observed = ports.intersection(port_key(p, end.switch) for p in local.observed_fast_ports + defaults.observed_fast_ports)
        configured = ports.intersection(port_key(p, end.switch) for p in local.fast_ports + defaults.fast_ports)
        if active == "Enabled" or observed:
            source = "Observed"
        elif active != "Disabled" and (setting == "Enabled" or configured):
            source = "Configured"
        else:
            continue
        shared = end.shared(vid)
        if shared or end.role:
            setting = "forced fast leave" if configured and source == "Configured" else "fast leave"
            path = end.label
            if len(end.peers) == 1:
                path += " ↔ " + next(iter(end.peers)).label
            report.findings.append(Finding(
                "IGMP", FAULT if shared else UNKNOWN,
                "Fast leave on a shared port" if shared else "Fast leave · sharing unknown", vid, path,
                f"{source} {setting} · {shared or end.role}",
                "One listener leaving could stop a multicast stream for other receivers on this path.",
                "Check downstream receivers, IGMP version, host tracking and actual fast-leave behaviour on this port.",
            ))


def _multicast(report, vid, sites, expected, missing):
    where = "\n".join(label for label, _ in sites)
    # Compare like with like. A configured setting is not operational proof.
    for field_name, layer in (("observed", "Operational"), ("snooping", "Configured")):
        known = [(label, getattr(entry, field_name)) for label, entry in sites
                 if getattr(entry, field_name) in ("Enabled", "Disabled")]
        if len({value for _, value in known}) > 1:
            report.findings.append(Finding(
                "IGMP", FAULT, "Inconsistent snooping", vid, "\n".join(label for label, _ in known),
                layer + " · " + ", ".join(f"{label} {value}" for label, value in known),
                "Flooding on one switch can overload receivers and AV uplinks.",
                "Verify these switches share a broadcast domain and compare per-VLAN snooping and group tables.",
            ))
            break
    if any(not entry.observed for _, entry in sites):
        report.findings.append(Finding(
            "IGMP", UNKNOWN, "Operational snooping", vid, where,
            "No VLAN-specific status for " + ", ".join(label for label, entry in sites if not entry.observed),
            "Configuration alone cannot confirm multicast filtering.",
            "Check operational snooping on this VLAN and compare active groups.",
        ))
    if not expected:
        return
    active = [entry.active for _, entry in sites if entry.active and entry.active != "None"]
    advice = "Confirm the elected address and observe general queries over at least one full query interval."
    # A VLAN elects one. A switch that names only itself may be the address another one reports.
    if len(set(active) - {THIS_SWITCH}) > 1 or active.count(THIS_SWITCH) > 1:
        level, title = FAULT, "Different active queriers"
        advice = "Verify these switches share a broadcast domain and carry this VLAN between them. " + advice
    elif active:
        level, title = OBS, "Active querier seen"
    elif not missing and all(entry.active == "None" for _, entry in sites):
        level, title = FAULT, "No active querier seen"
    else:
        level, title = UNKNOWN, "Active querier"
    report.findings.append(Finding(
        "IGMP", level, title, vid, where,
        "\n".join(f"{label} · {entry.active or 'Unknown'}" for label, entry in sites),
        "Without periodic queries, group memberships can age out and interrupt multicast audio.", advice,
    ))


def analyse(poll: Poll) -> Report:
    report = Report()
    vlans = tuple(dict.fromkeys(poll.av_vlans))
    scope = ", ".join(vlans)
    by_switch = defaultdict(list)
    ends = topology(poll.switches)
    _links(ends, vlans, report)
    for end in ends:
        by_switch[id(end.switch)].append(end)

    sites = defaultdict(list)
    uncertain_membership = set(vlans) if poll.unpolled else set()
    for switch in poll.switches:
        label = name(switch)
        av = switch.av
        local_ends = by_switch[id(switch)]
        gaps = list(av.gaps)
        if not av.vendor:
            gaps.append("AV commands were not collected")
        if switch.problems:
            gaps.append("Base poll incomplete. Check switch collection notes.")
        coverage = defaultdict(list)
        for gap in gaps:
            if gap.startswith(("show mls qos", "show policy-map", "show qos", "show bandwidth")):
                coverage["QoS"].append(gap)
            elif gap.startswith(("show ip igmp", "show ip multicast")):
                coverage["IGMP"].append(gap)
            else:
                coverage["Both"].append(gap)
        for sheet, reasons in coverage.items():
            report.coverage(label + " · switch-wide", scope, "\n".join(reasons), sheet)
        known = {v.vlan_id for v in switch.vlans} | (set(av.igmp) - {"*"})
        carried = {v: {end for end in local_ends if end.carries(v)} for v in vlans}
        known.update(v for v, ports in carried.items() if ports)
        if not av.vendor or any(gap.startswith("show running-config") for gap in gaps + switch.warnings):
            uncertain_membership.update(vlans)
        elif not known or any(gap.startswith("show vlan brief") for gap in gaps + switch.warnings):
            uncertain_membership.update(set(vlans) - known)
        defaults = av.igmp.get("*", Igmp())
        for vid in sorted(known or {"Unknown"}, key=lambda v: (len(v), v)):
            local = av.igmp.get(vid, Igmp())
            report.igmp.append((label, av.vendor, vid, "Yes" if vid in vlans else "No",
                                *_igmp_fields(local, defaults)))
            if vid in vlans:
                paths = [end for end in local_ends if end in carried[vid]]
                ports = ", ".join(end.port for end in paths) or "ports unknown"
                sites[vid].append((f"{label} / {ports}", Igmp(
                    snooping=local.snooping or defaults.snooping, observed=local.observed, active=local.active,
                )))
                _fast_leave(report, vid, paths, local, defaults)

        for end in local_ends:
            for row in end.rows:
                entry = end.vlan_source(row).entry
                role = f"Likely uplink · {end.role}" if end.role else "Access / unknown"
                if row.member_of:
                    role = f"Member of {end.port} · {end.role}"
                state, detail = end.decision() if row.lag else handling(row)
                report.qos.append((
                    label, av.vendor, row.entry.port, role,
                    ", ".join(sorted(peer.label for peer in end.peers)),
                    entry.untagged_vlan, entry.tagged_vlans, entry.voice_vlan,
                    ", ".join(v for v in vlans if end in carried[v]) or "Not established",
                    *(qos_field(row, field) for field in (
                        "trust", "observed", "policy", "observed_policy", "mapping", "observed_mapping",
                        "scheduling", "observed_scheduling",
                    )), {"preserve": "Preservation indicated", "reset": "Possible reset"}.get(state, "Unknown"), detail,
                ))

    for vid in vlans:
        if sites[vid]:
            if not any(end.role and end.carries(vid) for end in ends):
                report.findings.append(Finding(
                    "QoS", UNKNOWN, "Uplink DSCP", vid, "\n".join(label for label, _ in sites[vid]),
                    "No uplink identified for this AV VLAN.",
                    "DSCP treatment along the inter-switch path is unknown.",
                    "Check neighbour discovery, trunk VLANs and LAG membership on the selected switches.",
                ))
            _multicast(report, vid, sites[vid], vid in poll.expect_querier, vid in uncertain_membership)
        elif poll.switches:
            labels = "\n".join(name(s) for s in poll.switches)
            report.coverage(labels + " · ports unknown", vid, "No evidence of this AV VLAN in the poll.")
    for missed in poll.unpolled:
        report.coverage(missed.host + " · ports unknown", scope, "Switch not read. IGMP and QoS unknown.")
    report.findings.sort(key=lambda f: (FAULT, UNKNOWN, OBS).index(f.level))
    return report
