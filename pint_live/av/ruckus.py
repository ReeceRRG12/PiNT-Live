"""FastIron IGMP snooping and QoS. Only retain recognised, normalised values."""

import re
from ipaddress import IPv4Address
from itertools import groupby

from pint_live.av.group_strings import valid_source
from pint_live.av.models import Evidence, Igmp, Qos
from pint_live.models import ParsedSwitchData
from pint_live.parsers.ruckus import _expand_lag_list, _parse_port_list

COMMANDS = ("show ip multicast", "show ip multicast group", "show qos-tos", "show qos-profiles all")
_PORT = r"(?:e?\d+/\d+/\d+(?::\d)?|lg\d+)"
_IPV4 = r"(?:\d{1,3}\.){3}\d{1,3}"
_SCHEDULING = {
    "strict": "Strict priority",
    "weighted": "Weighted round robin",
    "mixed-sp-wrr": "Mixed strict priority and weighted round robin",
}


def _ip(value: str, *, group=False) -> bool:
    try:
        address = IPv4Address(value)
    except ValueError:
        return False
    return not address.is_unspecified and address.is_multicast == group


def _config(data: ParsedSwitchData, config: str, result: Evidence) -> None:
    # An ACL may override an interface remark. Resolve after reading the
    # complete block, so a trust line can never cancel an earlier remark.
    lags = {lag.lag_id: lag.interface or f"lg{lag.lag_id}" for lag in data.lags}
    addresses, remarks, mappings = {}, {}, {}
    acls = set()
    vlan = port = ""
    for raw in config.splitlines():
        line = " ".join(raw.lower().split())
        if not line:
            continue
        if not raw[0].isspace() or line in {"!", "exit", "end"}:
            vlan = port = ""
        if m := re.match(r"vlan (\d{1,4})\b", line):
            vlan = m[1]
        elif m := re.fullmatch(r"interface (?:ethernet|ethe) *(\d+/\d+/\d+(?::\d)?)", line):
            port = m[1]
        elif m := re.fullmatch(r"interface lag *(\d+)|lag .+ (?:dynamic|static) id (\d+)", line):
            number = m[1] or m[2]
            port = lags.get(number, f"lg{number}")
        elif m := re.fullmatch(r"(?:ip )?multicast (active|passive)", line):
            if vlan or (line.startswith("ip ") and not raw[0].isspace()):
                entry = result.igmp.setdefault(vlan or "*", Igmp())
                entry.snooping, entry.querier = "Enabled", m[1].capitalize()
        elif m := re.fullmatch(r"ip multicast query-interval (\d{1,4})", line):
            result.igmp.setdefault("*", Igmp()).interval = f"{m[1]} s"
        elif vlan:
            entry = result.igmp.setdefault(vlan, Igmp())
            if line == "multicast disable-igmp-snoop":
                entry.snooping = entry.querier = "Disabled"
            elif m := re.fullmatch(rf"multicast querier-address ({_IPV4})", line):
                if _ip(m[1]):
                    addresses[vlan] = m[1]
            elif line.startswith("multicast router-port "):
                ports = _parse_port_list(line) + [f"lg{i}" for i in _expand_lag_list(line)]
                entry.routers = ", ".join(filter(None, [entry.routers, *ports]))
            elif line in {"multicast fast-leave-v2", "no multicast fast-leave-v2"}:
                entry.fast_leave = "Disabled" if line.startswith("no ") else "Enabled"
            elif line == "multicast fast-leave-v2 edge-ports":
                entry.fast_leave = "Edge ports only"
                result.gaps.append(f"VLAN {vlan} fast leave applies to edge ports only. Edge status unknown.")
        elif port:
            qos = result.qos.setdefault(port, Qos())
            if line == "trust dscp":
                qos.trust, qos.handling, qos.reason = "DSCP", "preserve", "DSCP classification"
            elif line == "no trust dscp":
                qos.trust, qos.handling, qos.reason = "DSCP disabled", "unknown", "Marking unknown"
            elif m := re.fullmatch(r"ip dscp-remark (\d{1,2})", line):
                if int(m[1]) <= 63:
                    remarks[port] = int(m[1])
            elif line.startswith(("ip access-group ", "mac access-group ")):
                acls.add(port)
            elif line.startswith("qos scheduler-profile "):
                qos.scheduling = "Custom scheduler profile"
                result.gaps.append(f"{port} scheduler profile details unknown")
        elif m := re.fullmatch(r"qos-tos map dscp-priority ((?:\d{1,2} )+)to ([0-7])", line):
            mappings.update({int(d): m[2] for d in m[1].split() if int(d) <= 63})
        elif m := re.fullmatch(r"qos mechanism (strict|weighted|mixed-sp-wrr)", line):
            result.qos.setdefault("*", Qos()).scheduling = _SCHEDULING[m[1]]
        elif line.startswith("ip dscp-remark "):
            result.gaps.append("DSCP remark outside a physical or LAG interface. Scope unknown.")

    for vid, address in addresses.items():
        entry = result.igmp[vid]
        mode = entry.querier or result.igmp.get("*", Igmp()).querier or "Mode unknown"
        entry.querier = f"{mode} ({address})"
    for name, value in remarks.items():
        qos = result.qos[name]
        qos.policy = f"Ingress IPv4 to DSCP {value}" + (" (best effort)" if not value else "")
        qos.handling = "reset" if not value else "unknown"
        qos.reason = qos.policy
    for name in acls:
        qos = result.qos[name]
        qos.handling, qos.reason = "unknown", "Check ACL precedence and marking"
        qos.policy = ", ".join(filter(None, [qos.policy, "ACL applied"]))
    if mappings:
        result.qos.setdefault("*", Qos()).mapping = _mapping(mappings)


def _multicast(text: str, result: Evidence) -> bool:
    """'My Query address' is local. A router port can also be learned via PIM."""
    current = None
    seen = False
    for raw in text.splitlines():
        line = raw.strip().lower()
        if m := re.search(r"\bintervals:\s*query\s*=\s*(\d{1,4})\b", line):
            result.igmp.setdefault("*", Igmp()).observed_interval = f"{m[1]} s"
        if m := re.match(r"vl(\d{1,4})\b", line):
            current = result.igmp.setdefault(m[1], Igmp())
            if re.search(r"\bno snoop\b", line):
                current.observed = "Disabled"
            elif re.search(r"\b(?:vlan|glb) cfg (?:active|passive)\b", line):
                current.observed = "Enabled"
                if "no rtr port" in line:
                    current.observed_routers = "None"
            else:
                result.gaps.append(f"show ip multicast could not identify VLAN {m[1]} snooping state")
            seen = True
        elif current and line.startswith("router ports:"):
            ports = re.findall(rf"\b({_PORT})\b", line)
            current.observed_routers = ", ".join(p.removeprefix("e") for p in ports)
        elif current and (m := re.match(rf"{_PORT}\s+has\s+\d+\s+grp,\s*non-qr\s+\(qr=({_IPV4}),", line)):
            if _ip(m[1]):
                current.active = m[1]
        elif current and (m := re.fullmatch(rf"(?:active|elected) querier(?: address)?:\s*({_IPV4}|none)", line)):
            if m[1] == "none" or _ip(m[1]):
                current.active = m[1].capitalize()
    return seen


def _groups(text: str, result: Evidence) -> bool:
    """Group counts and group-port counts describe different columns."""
    current = None
    counts = {}
    seen = {}
    lines = text.lower().splitlines()
    incomplete = False
    previous = ""
    index = 0
    while index < len(lines):
        raw = lines[index]
        line = raw.strip()
        index += 1
        if line.startswith("vl"):
            current = None
            previous = ""
            heading = re.fullmatch(r"vl(\d{1,4})\s*:\s*(\d+) groups?(?:,\s*(\d+) group-ports?)?(?:,.*)?", line)
            if not heading or not 1 <= int(heading[1]) <= 4094 or heading[1] in counts:
                incomplete = True
                continue
            vid, groups, ports = heading.groups()
            current = result.igmp.setdefault(vid, Igmp())
            counts[vid] = groups, ports
            seen[vid] = set()
            continue
        if not current:
            continue
        # Some tables omit a repeated group or wrap before the physical port.
        if row := re.fullmatch(rf"\d+\s+({_IPV4})(?:\s+(.+))?", line):
            group, details = row.groups()
            if not details and index < len(lines) and re.match(rf"\s+{_PORT}\b", lines[index]):
                details = lines[index].strip()
                index += 1
        elif previous and (row := re.fullmatch(rf"(?:\s*\d+\s{{2,}}|\s+)({_PORT}(?:\s+.*)?)", raw)):
            group, details = previous, row[1]
        else:
            previous = ""
            if re.match(r"\d", line):
                incomplete = True
            continue
        previous = ""
        if not _ip(group, group=True):
            incomplete = True
            continue
        seen[vid].add(group)
        if not details or not (port := re.fullmatch(rf"({_PORT})(?:\s+(.+))?", details)):
            current.groups.append(group)
            incomplete = True
            continue
        previous = group
        # Keep the filter direction. An excluded source must never look like
        # a positive (source, group) report. EX 0 has no address to retain.
        address = group
        src = re.fullmatch(rf"(?:yes|no)\s+(?:yes|no)\s+\S+\s+(in|inc|include|ex|exc|exclude)\s+({_IPV4})",
                           port[2] or "")
        if src:
            if valid_source(src[2]):
                address = f"({src[2]}, {group})" if src[1].startswith("in") else f"{group} excluding {src[2]}"
            else:
                incomplete = True
        current.groups.append(f"{address} on {port[1].removeprefix('e')}")
    for vid, (expected, ports) in counts.items():
        groups = result.igmp[vid].groups
        if expected != str(len(seen[vid])) or (ports is not None and ports != str(len(groups))):
            incomplete = True
        elif not groups:
            groups.append("None")
    return bool(counts) and not incomplete


def _mapping(values: dict[int, str]) -> str:
    """Show internal forwarding classes. The multicast queues can be shared."""
    parts = []
    for _, items in groupby(enumerate(sorted(values)), lambda i: (i[1] - i[0], values[i[1]])):
        numbers = [number for _, number in items]
        first, last = numbers[0], numbers[-1]
        label = str(first) if first == last else f"{first}-{last}"
        parts.append(f"{label} → TC{values[first]}")
    return "DSCP " + ", ".join(parts)


def _tos(text: str, result: Evidence) -> bool:
    reading = False
    values = {}
    for raw in text.splitlines():
        line = raw.strip().lower()
        if re.match(r"dscp(?:-priority|-->traffic-class) map", line):
            reading = True
        elif reading and "map" in line:
            break  # The second table maps traffic classes to 802.1p, not DSCP.
        elif reading and (m := re.fullmatch(r"([0-6])\s*\|\s*([0-7 ]+)", line)):
            start = 10 * int(m[1])
            row = m[2].split()
            if len(row) == min(10, 64 - start) and all(len(v) == 1 for v in row):
                values.update(enumerate(row, start))
    if values:
        result.qos.setdefault("*", Qos()).observed_mapping = _mapping(values)
    return len(values) == 64


def _profiles(text: str, result: Evidence) -> bool:
    parts, scope = [], ""
    for raw in text.splitlines():
        line = " ".join(raw.lower().split())
        if m := re.fullmatch(
            r"bandwidth scheduling mechanism: (mixed weighted priority with strict priority|"
            r"strict priority|weighted (?:priority|round[- ]robin))", line
        ):
            parts.append(m[1].capitalize())
        elif line in {"unicast traffic", "multicast traffic"}:
            scope = line.split()[0].capitalize() + " "
        elif m := re.fullmatch(
            r"profile (qosp[0-7](?:\+qosp[0-7])*)\s*: priority[0-7,()a-z]+ "
            r"(?:set as strict priority|bandwidth requested \d+% calculated (\d{1,3}%))", line
        ):
            parts.append(f"{scope}{m[1].replace('qosp', 'Q')} {m[2] or 'strict'}")
    if parts:
        result.qos.setdefault("*", Qos()).observed_scheduling = ", ".join(parts)
    return bool(parts)


def parse(data: ParsedSwitchData, config: str, outputs: dict[str, str]) -> Evidence:
    result = Evidence(vendor="Ruckus")
    _config(data, config, result)
    for command, parser in zip(COMMANDS, (_multicast, _groups, _tos, _profiles)):
        if command in outputs and not parser(outputs[command], result):
            result.gaps.append(f"{command} incomplete or unrecognised")
    # "0 grp" is the switch's own count. Use it only beside a group table that was read in full.
    if COMMANDS[1] in outputs and not any(gap.startswith(COMMANDS[1] + " ") for gap in result.gaps):
        for vid in re.findall(r"(?im)^\s*vl(\d{1,4})\s*:.*\b0\s+grp\b", outputs.get(COMMANDS[0], "")):
            if vid in result.igmp and not result.igmp[vid].groups:
                result.igmp[vid].groups.append("None")
    return result
