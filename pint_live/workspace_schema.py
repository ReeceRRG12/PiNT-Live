"""Strict subset of the v1 saved poll and inert target records.

References only pure product data types. No session, poll reader, collector or UI.
"""
import ipaddress
import re
from dataclasses import is_dataclass
from datetime import datetime
from functools import lru_cache
from types import UnionType
from typing import Union, get_args, get_origin, get_type_hints

from pint_live import __version__, models as model
from pint_live.poll_errors import reviewed_reason
from pint_live.port_history import MAX_RUNS
from pint_live.bounded_json import check

COLLECTIONS = {
    "Poll": (("switches", 4096), ("unpolled", 4096), ("av_vlans", 4094), ("expect_querier", 4094)),
    "ParsedSwitchData": (("counter_runs", MAX_RUNS), ("warnings", 64)),
    "CounterRun": (("samples", 12),),
    "PowerData": (("samples", 2), ("pools", 128), ("notes", 128), ("ports", 4096)),
    "FibreData": (("samples", 2), ("optics", 4096)),
}
VENDORS = frozenset({"Ruckus", "Cisco IOS", "HP/Aruba"})
# Freeze names explicitly. A later model field never becomes eligible automatically.
FIELDS = {
    "Poll": "app_version switches unpolled av_vlans expect_querier",
    "UnpolledSwitch": "host reason",
    "ParsedSwitchData": "host hostname model firmware interfaces mac_table vlans lags neighbors "
                        "polled_at warnings av power expectations counter_runs fibre",
    "InterfaceEntry": "port link state duplex speed tag pvid description untagged_vlan tagged_vlans voice_vlan",
    "MacEntry": "mac port vlan entry_type",
    "VlanEntry": "vlan_id name tagged_ports untagged_ports tagged_lags untagged_lags",
    "LagEntry": "lag_id name mode deployed interface trunk_type lacp_key members member_states "
                "untagged_vlan tagged_vlans link state duplex speed pvid",
    "NeighborEntry": "protocol local_port device_id management_ip remote_port platform capabilities "
                     "port_id port_source port_description issue med_device med_policy med_power",
    "PortExpectation": "port speed_mbps duplex",
    "Evidence": "vendor igmp qos gaps",
    "Igmp": "snooping observed querier active interval observed_interval routers observed_routers "
            "fast_leave observed_fast_leave fast_ports observed_fast_ports groups",
    "Qos": "trust observed policy observed_policy mapping observed_mapping scheduling observed_scheduling "
           "handling observed_handling reason platform_default",
    "PowerData": "pools ports samples notes partial storage_unit",
    "PowerPool": "name unit budget allocated draw free used failover note planning_blocked",
    "PowerPort": "name unit status pool allocated draw limit denied note",
    "PowerSample": "command time outcome",
    "CounterRun": "samples outcome",
    "CounterSample": "port timestamp command status crc input_errors output_errors input_discards "
                     "output_discards transitions unit clear_age_seconds",
    "FibreData": "optics samples",
    "FibreSample": "command timestamp outcome",
    "Optic": "port command timestamp lane model status readings note model_command model_time "
             "partial lane_uncertain module_alerts inline_model",
    "Metric": "value unit low_alarm low_warning high_warning high_alarm indicator comparable",
}
ALLOWED = {name: frozenset(keys.split()) for name, keys in FIELDS.items()}
WARNINGS = {
    "show lag was refused", "show version returned nothing", "show running-config was cut short",
    "show mac address-table stopped at a page break",
    "show lldp neighbors detail had conflicting neighbour fields",
    "show fdp neighbors detail had incomplete or conflicting neighbour details",
    "show fdp neighbors detail returned no usable detail",
}
# Mirror only the reviewed AV commands and fixed diagnostic suffixes. A
# plausible suffix on an arbitrary command must not authorise its storage.
AV_COMMANDS = {
    "Cisco IOS": ("show cdp neighbors detail", "show lldp neighbors detail", "show etherchannel summary",
                  "show ip igmp snooping", "show ip igmp snooping querier detail",
                  "show ip igmp snooping mrouter", "show ip igmp snooping groups",
                  "show policy-map interface", "show mls qos interface",
                  "show mls qos interface queueing", "show mls qos maps dscp-output-q"),
    "Ruckus": ("show ip multicast", "show ip multicast group", "show qos-tos", "show qos-profiles all"),
    "HP/Aruba": ("show ip igmp", "show ip igmp config", "show qos type-of-service",
                 "show qos queue-config", "show bandwidth output", "show lldp info remote-device"),
}
GAPS = {vendor: {f"{command} {suffix}" for command in commands for suffix in (
    "timed out", "failed", "not read", "returned no data", "refused, unsupported or incomplete"
)} for vendor, commands in AV_COMMANDS.items()}
GENERAL_GAPS = {"Unsupported platform. IGMP and QoS unknown.",
                "Unrecognised AV output. IGMP and QoS unknown."} | WARNINGS
COUNTER_OUTCOMES = {
    "", "Counter read complete.", "Counter watch complete.", "The switch refused a counter read.",
    "Counter check stopped.", "Counter check reached the 30-second limit.",
    "Counter check failed. Check the connection and try again.",
    "Could not enter enable mode. Check the login in Switches.",
    "SSH connection or login failed. Check the switch and login details.",
    "Check the SSH host key in Switches before reading counters.",
    "The switch refused a counter read. Check the login’s permissions.",
    "Counters unavailable. Check the port and the switch’s reply.",
    "The switch does not support this counter command.",
    "Counter read failed or timed out. Check the switch connection.",
}
HANDLING = {"", "preserve", "reset", "unknown"}
QOS_REASONS = {
    "Cisco IOS": {
        "C9300 IOS XE 17.12 wired default preserves DSCP": "preserve",
        "DSCP trust configured": "preserve", "DSCP treatment unresolved": "unknown",
        "Other QoS settings or template, marking unresolved": "unknown",
        "MLS QoS disabled globally, verify effective policy": "unknown",
        "C9300 EtherChannel QoS must be checked on the members": "unknown",
    },
    "Ruckus": {"DSCP classification": "preserve", "Marking unknown": "unknown",
               "Check ACL precedence and marking": "unknown"},
    "HP/Aruba": {"Diff-services classification": "preserve",
                 "Verify the precedence of overlapping classifiers": "unknown",
                 "ToS evidence incomplete or overlapping classifiers": "unknown",
                 "Active DSCP classification unconfirmed": "unknown",
                 "show qos type-of-service omitted AV codepoints": "unknown"},
}
_POLICY = re.compile(r"((?:input|output) [\w.:-]{1,128}) "
                     r"(marking unresolved|preserves DSCP 34/46/56|"
                     r"DSCP (?:34|46|56)(?:/(?:34|46|56)){0,2} → DSCP 0 \(best effort\))")


def check_reason(vendor, qos):
    if not qos.reason:
        return
    fixed = QOS_REASONS.get(vendor, {}).get(qos.reason)
    if fixed is not None:
        check(qos.handling == fixed)
        return
    # The policy identifier must also occur as an actual configured policy.
    match = _POLICY.fullmatch(qos.reason)
    check(vendor == "Cisco IOS" and match is not None and match[1] in qos.policy.split(", "))
    expected = {"marking unresolved": "unknown", "preserves DSCP 34/46/56": "preserve"}
    check(qos.handling == expected.get(match[2], "reset"))


def check_neighbour(n):
    # Never remove a warning or promote a descriptive label into an interface ID.
    src, remote, typed, desc = n.port_source, n.remote_port, n.port_id, n.port_description
    conflict = "Conflicting neighbour report"
    incomplete = "Incomplete neighbour report"
    unverified = "Unverified port description"
    check(n.protocol in {"LLDP", "CDP", "FDP", "CDP/FDP"})
    check(n.issue in ("", incomplete, conflict, unverified))
    if not src:
        # Legacy untyped reports and incomplete records have no separate ID or label.
        check(not typed and not desc and n.issue != unverified)
        if n.issue == conflict and not n.via_fdp:
            check(not remote)
        return
    if n.via_fdp:
        check(src == "Port ID (outgoing port)" and typed and remote == typed and not desc)
        check(n.issue != unverified)
        return
    if src == "Port ID":
        check(remote and not typed and not desc and n.issue in ("", incomplete))
        return
    check(n.protocol == "LLDP" and src in {
        "Remote port", "Port ID (interface name)", "Port description",
        "Port ID (MAC address)", "Other port ID",
    })
    if n.issue == conflict:
        check(not remote)
    elif src == "Remote port":
        check(remote and not n.issue)
    elif src == "Port ID (interface name)":
        check(typed and remote == typed and not n.issue)
    elif src == "Port description":
        check(desc and not typed and remote == desc and n.issue == unverified)
    else:
        check(typed and remote == (desc or typed))
        check(n.issue == (unverified if desc else ""))


POWER_READS = (("show inline power",), ("show power inline", "show power inline police"),
               ("show power-over-ethernet", "show power-over-ethernet brief"))
POWER_OUTCOMES = {"Read", "Read failed", "Empty reply", "Timed out", "Unrecognised reply",
                  "Reply exceeded the PoE read limit", "Refused, unsupported or incomplete",
                  "Refused", "Access refused", "Unsupported"}
_STATE_CHANGE = "PoE port state changed between Cisco readings. Affected draw is unknown."
_HP_DISABLED = "PoE enabled with detection disabled indicates insufficient module power."
_POWER_NOTES = {"Unsupported platform. PoE unknown.", "PoE collection cancelled.", _STATE_CHANGE,
                "This example shows selected ports. Totals cover the whole switch."}
_CISCO_STATES = {"on", "off", "faulty", "power-deny", "power-denied", "errdisable", "err-disabled"}
_HP_STATES = {"Disabled", "Delivering", "Searching", "Other Fault", "Fault", "Denied", "Power Denied"}
_DENIED = {"denied", "power denied", "power-deny", "power-denied"}


def check_power_port(p, commands):
    check(commands and p.unit in ("W", "mW"))
    state, note = p.status, p.note
    denied = state.casefold() in _DENIED
    if commands[0] == POWER_READS[0][0]:
        check(state.casefold() in {"on", "off", "non-pd", "denied", "fault"})
        check(note in ("", "Dynamic allocation."))
    elif commands[0] == POWER_READS[1][0]:
        if state == "State changed":
            matches = re.fullmatch(r"First read ([a-z-]+)\. Second read ([a-z-]+)\. "
                                   r"Allocation is from the first read\.", note)
            check(commands == POWER_READS[1] and matches and matches[1] != matches[2])
            check(set(matches.groups()) <= _CISCO_STATES and p.draw is None)
            denied = bool(set(matches.groups()) & _DENIED)
        else:
            check(state in _CISCO_STATES)
            check(note == "" or (denied and note == "Check the port limit and the available PoE budget."))
    else:
        check(state in _HP_STATES)
        check(not note or (state == "Disabled" and note == _HP_DISABLED))
        denied = denied or note == _HP_DISABLED
    # A missing boolean defaults to False. That cannot override a denial.
    check(p.denied == denied)


def host(value):
    check(type(value) is str and 0 < len(value) <= 253 and value.isascii() and "%" not in value)
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        # Refuse ambiguous numeric/hex shorthand and malformed addresses, without DNS.
        labels = value.split(".")
        check(all(re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", s) for s in labels))
        check(not all(re.fullmatch(r"(?i:0x[0-9a-f]+|[0-9]+)", s) for s in labels))
        check(value.lower() != "localhost" and not value.lower().endswith(".localhost"))
    else:
        address = getattr(address, "ipv4_mapped", None) or address
        check(not (address.is_unspecified or address.is_multicast or address.is_loopback))
        check(str(address) != "255.255.255.255")


def version(v):
    return type(v) is str and bool(re.fullmatch(r"[0-9]{1,4}(\.[0-9]{1,4}){2}", v))


def vlan(v):
    return bool(re.fullmatch(r"[0-9]{1,4}", v)) and 1 <= int(v) <= 4094


def port(key):
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9./ -]{0,62}", key) and
                re.search(r"[0-9]", key))


@lru_cache(maxsize=32)
def types_for(cls):
    hints = get_type_hints(cls)
    return {key: hints[key] for key in ALLOWED[cls.__name__]}


def build(cls, value):
    origin, args = get_origin(cls), get_args(cls)
    if origin in (UnionType, Union):
        if value is None:
            check(type(None) in args)
            return None
        if datetime in args:
            check(type(value) is str and len(value) <= 48)
            dt = datetime.fromisoformat(value)
            check(dt.utcoffset() is not None)
            return dt
        check(type(value) in args)
        return value
    if origin is list:
        check(type(value) is list)
        return [build(args[0], entry) for entry in value]
    if origin is dict:
        check(type(value) is dict and args[0] is str)
        return {k: build(args[1], entry) for k, entry in value.items()}
    if not is_dataclass(cls):
        check(type(value) is cls)
        return value

    fields = types_for(cls)
    check(type(value) is dict and value.keys() <= fields.keys())
    name = cls.__name__
    # Bound expensive constructors, including FastIron balancing, before calling them.
    for key, limit in COLLECTIONS.get(name, ()):
        if key in value:
            check(type(value[key]) is list and len(value[key]) <= limit)
    item = cls(**{k: build(fields[k], v) for k, v in value.items()})
    if name == "UnpolledSwitch":
        host(item.host)
        check(reviewed_reason(value["reason"]) == value["reason"])
    elif name == "ParsedSwitchData":
        host(item.host)
        check(item.polled_at is not None and len(item.counter_runs) <= MAX_RUNS)
        check(all(x in WARNINGS for x in item.warnings))
    elif name == "LagEntry":
        check(re.fullmatch(r"[0-9]{1,8}", item.lag_id))
        check(all(port(k) for k in item.member_states))
    elif name == "NeighborEntry":
        check_neighbour(item)
    elif name == "Evidence":
        check(item.vendor in VENDORS or item.vendor == "")
        check(all(g in GENERAL_GAPS or g in GAPS.get(item.vendor, ()) for g in item.gaps))
        for qos in item.qos.values():
            check_reason(item.vendor, qos)
        check(all(k == "*" or vlan(k) for k in item.igmp))
        check(all(k == "*" or port(k) for k in item.qos))
    elif name == "Qos":
        check(item.handling in HANDLING and item.observed_handling in HANDLING)
    elif name == "CounterRun":
        check(item.outcome in COUNTER_OUTCOMES)
    elif name == "PowerData":
        check(all(n in _POWER_NOTES for n in item.notes))
        sequence = tuple(s.command for s in item.samples)
        check(any(sequence == commands[:len(sequence)] for commands in POWER_READS))
        check(all(s.outcome == "Read" for s in item.samples[:-1]))
        check(not (item.ports or item.pools) or item.samples and item.samples[0].outcome == "Read")
        for p in item.ports:
            check_power_port(p, sequence)
            if p.status == "State changed":
                check(item.partial and _STATE_CHANGE in item.notes and item.samples[-1].outcome == "Read")
        check(all(p.planning_blocked == d.get("planning_blocked", False)
                  for p, d in zip(item.pools, value.get("pools", []))))
    elif name == "PowerSample":
        check(item.outcome in POWER_OUTCOMES)
    elif name == "PowerPool":
        check(item.unit in ("W", "mW") and not item.note)
    elif name == "Optic":
        check(not item.note and (not item.model or item.inline_model or item.model_command))
    return item


def validate(doc):
    check(type(doc) is dict and doc.keys() == {"schema", "writer", "poll", "targets"})
    check(type(doc["schema"]) is int and doc["schema"] == 1 and version(doc["writer"]))
    targets = doc["targets"]
    check(type(targets) is list and len(targets) <= 4096)
    for row in targets:
        check(type(row) is dict and row.keys() == {"host", "vendor"} and row["vendor"] in VENDORS)
        host(row["host"])
    raw = doc["poll"]
    if raw is None:
        check(targets)
        return
    check(type(raw) is dict and raw.get("format") == "pint-live-poll")
    check(type(raw.get("format_version")) is int and raw["format_version"] == 1)
    check(version(raw.get("app_version")))
    poll = build(model.Poll, {k: v for k, v in raw.items() if k not in ("format", "format_version")})
    check(poll.switches and all(vlan(x) for x in poll.av_vlans))
    check(set(poll.expect_querier).issubset(poll.av_vlans))
