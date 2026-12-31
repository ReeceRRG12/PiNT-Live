"""IOS / IOS-XE AV evidence from selected Catalyst command layouts.

Only the explicitly recognised fields below can enter a saved poll. Never keep
a CLI line as a fallback value. Unresolved policy references block inheritance.
"""

import re
from ipaddress import IPv4Address
from itertools import groupby

from pint_live.av.group_strings import valid_source
from pint_live.av.models import Evidence, Igmp, Qos
from pint_live.models import InterfaceEntry, LagEntry, NeighborEntry, ParsedSwitchData
from pint_live.parsers.cisco_ios import _normalize_port, _parse_running_config, privilege_level
from pint_live.parsers.lldp_med import parse_med

_CDP = "show cdp neighbors detail"
_LLDP = "show lldp neighbors detail"
_BUNDLE = "show etherchannel summary"
_IGMP = "show ip igmp snooping"
_QUERIER = _IGMP + " querier detail"
_ROUTER = _IGMP + " mrouter"
_GROUPS = _IGMP + " groups"
_MLS = "show mls qos interface"
_QUEUES = _MLS + " queueing"
_MAP = "show mls qos maps dscp-output-q"
_POLICY = "show policy-map interface"
COMMANDS = (_CDP, _LLDP, _BUNDLE, _IGMP, _QUERIER, _ROUTER, _GROUPS, _MLS, _QUEUES, _MAP, _POLICY)

_PORT = r"[A-Za-z-]{1,32}\d[\d/.]{0,30}"
_NAME = r"[\w.:-]{1,128}"


def _c9300(data):
    return re.fullmatch(r"C9300[A-Z]*-.+", data.model, re.I) and data.firmware.startswith("17.12.")


def _ip(value: str, *, group=False) -> str:
    try:
        ip = IPv4Address(value)
    except ValueError:
        return ""
    return str(ip) if ip.is_multicast == group and not (ip.is_unspecified or ip.is_reserved) else ""


def _join(*parts: str) -> str:
    return ", ".join(filter(None, parts))


def _neighbours(data: ParsedSwitchData, output: str, cdp: bool) -> bool:
    output = "\n".join(output.splitlines())
    start = r"Device ID" if cdp else r"Local (?:Intf|Interface)"
    found = incomplete = False
    for block in re.split(rf"(?im)^(?=[ \t]*{start}[ \t]*:)", output):
        def field(key, pattern):
            match = re.search(rf"(?im)^[ \t]*(?:{key})[ \t]*:[ \t]*({pattern})[ \t]*$", block)
            return match[1] if match else ""

        platform = ""
        med = {}
        if not cdp:
            # Keep inventory and location under MED out of the identity fields.
            heading = re.search(r"(?im)^[ \t]*MED information[ \t]*:", block)
            if heading:
                med = parse_med(block[heading.start():].splitlines(), cisco=True)
                block = block[:heading.start()]
        if cdp:
            model = re.search(r'(?im)^[ \t]*Platform:[ \t]*([\w.+():/" -]{1,128})(?:,[ \t]*Capabilities:|[ \t]*$)', block)
            if model:
                platform = model[1].strip().strip('"')
            ports = re.search(rf"(?im)^[ \t]*Interface:[ \t]*({_PORT}(?::\d{{1,4}})?),\s*Port ID \(outgoing port\):[ \t]*([\w.:/ -]{{1,128}}?)[ \t]*$", block)
            if not ports:
                if partial := re.search(rf"(?im)^[ \t]*Interface:[ \t]*({_PORT})(?:,|[ \t]*$)", block):
                    data.neighbors.append(NeighborEntry("CDP", _normalize_port(partial[1]),
                                                        issue="Incomplete neighbour report"))
                    incomplete = True
                continue
            local, remote = ports.groups()
            name = field("Device ID", r"[\w.():-]{1,128}")
            cap = re.search(r"(?im)Capabilities:[ \t]*([a-z0-9_ -]+)$", block)
            capabilities = cap[1].strip() if cap else ""
        else:
            local, remote = field(start, _PORT), field("Port id", r"[\w.:/-]{1,128}")
            name = field("System Name", r"[\w.():-][\w.(): -]{0,127}").strip()
            if name.lower() == "not advertised":
                name = ""
            capabilities = field("Enabled Capabilities", r"[A-Z, ]+")
        address = _ip(field(r"IP(?:v4)?(?: address)?", r"[\d.]+"))
        if local:
            issue = "" if remote and (name or address) else "Incomplete neighbour report"
            # A device may send no name. That leaves its own report short, not the whole table.
            nameless = not cdp and remote and re.search(
                r"(?im)^[ \t]*System Name[ \t]*[-:][ \t]*(?:not advertised)?[ \t]*\n", block)
            incomplete |= bool(issue) and not nameless
            data.neighbors.append(NeighborEntry(
                "CDP" if cdp else "LLDP", _normalize_port(local), name, address,
                _normalize_port(remote), platform=platform, capabilities=capabilities,
                port_source="Port ID" if remote else "", issue=issue,
                **med,
            ))
            found = True
    return not incomplete and (found or bool(re.search(r"(?i)total .*entries.*:\s*0\b", output)))


# What follows each port in the summary. A lost member is still part of the bundle.
# The second group keep their own settings, so they cannot inherit Po policy.
_IN_BUNDLE = {"P": "Up", "bndl": "Up", "D": "Down", "s": "Suspended", "susp": "Suspended", "w": "Waiting"}
_OUTSIDE = {"I": "Standalone", "H": "Hot standby", "hot-sby": "Hot standby", "u": "Unsuitable"}


def _bundles(data: ParsedSwitchData, output: str, config: str, trunks: set[str]) -> bool:
    channels = {}
    channel = None
    for line in output.splitlines():
        header = re.match(r"^\s*(\d{1,5})\s+(Po\d+)\(([A-Za-z]+)\)\s+(-+|LACP|PAgP)\s*(.*)", line)
        if header:
            number, port, flags, mode, line = header.groups()
            channel = LagEntry(number, interface=port, mode=mode, deployed="U" in flags,
                               link="Up" if "U" in flags else "Down")
            channels[port] = channel
        elif not re.match(rf"^\s+{_PORT}\(", line):
            channel = None
        if channel:
            for member, flags in re.findall(rf"({_PORT})\(([A-Za-z-]+)\)", line):
                name = _normalize_port(member)
                flag = flags.rstrip("d") or flags       # d marks the default port, as in Pd
                if flag in _IN_BUNDLE:
                    channel.members.append(name)
                channel.member_states[name] = _IN_BUNDLE.get(flag) or _OUTSIDE.get(flag, "Unknown")

    # Reuse the existing trunk parser if a Po is absent from the status table.
    # A summary alone does not establish switchport mode or VLAN membership.
    interfaces = {i.port: i for i in data.interfaces}
    missing = [InterfaceEntry(port, "", "", "", "", "Yes", "") for port in channels
               if port not in interfaces and port in trunks]
    if missing:
        _parse_running_config(config, ParsedSwitchData(host=data.host, interfaces=missing),
                              allow_defaults=privilege_level(data) == 15)
        interfaces.update((i.port, i) for i in missing)
    for name, lag in channels.items():
        if port := interfaces.get(name):
            lag.name, lag.speed, lag.duplex = port.description, port.speed, port.duplex
            lag.state, lag.pvid = port.state, port.pvid
            lag.untagged_vlan, lag.tagged_vlans = port.untagged_vlan, port.tagged_vlans
        data.lags.append(lag)
    data.interfaces = [i for i in data.interfaces if i.port not in channels]
    return bool(channels) or bool(re.search(r"(?i)groups in use:\s*0\b", output))


def _igmp_config(ev: Evidence, line: str) -> None:
    match = re.fullmatch(r"(no )?ip igmp snooping(?: vlan (\d{1,4}))?(?: (.*))?", line, re.I)
    if not match:
        return
    no, vlan, option = match.groups()
    igmp = ev.igmp.setdefault(vlan or "*", Igmp())
    state = "Disabled" if no else "Enabled"
    if not option:
        igmp.snooping = state
    elif option.lower() == "immediate-leave":
        igmp.fast_leave = state
    elif option.lower() == "querier":
        igmp.querier = state
    elif not no:
        if m := re.fullmatch(r"querier address ([\d.]+)", option, re.I):
            igmp.querier = _join(igmp.querier, _ip(m[1]))
        elif m := re.fullmatch(r"querier query-interval (\d{1,5})", option, re.I):
            igmp.interval = m[1] + " s"
        elif m := re.fullmatch(rf"mrouter interface ({_PORT})", option, re.I):
            igmp.routers = _join(igmp.routers, _normalize_port(m[1]))


def _group_ports(text: str) -> tuple[list[str], bool]:
    """Do not keep arbitrary column text or mistake a version for a port."""
    ports = []
    complete = True
    for token in re.split(r"[,\s]+", text.strip(" ,")):
        port = _normalize_port(token)
        if re.fullmatch(r"(?:Gi|Te|Fa|Fo|Fou|Hu|Tw|Twe|Fi|Fif|Ap|Po|Eth?|Ethernet)"
                        r"\d{1,5}(?:/\d{1,5}){0,3}(?:\.\d{1,4})?", port, re.I):
            ports.append(port)
        else:
            complete = False
    return ports, complete


def _groups(ev: Evidence, output: str) -> bool:
    """A group row owns only the contiguous port column wrapped beneath it."""
    lines = output.splitlines()
    index = 0
    found = incomplete = False
    while index < len(lines):
        line = lines[index].strip()
        index += 1
        if empty := re.fullmatch(r"Vlan\s*(\d{1,4})\s*:\s*(?:0 groups?|no groups?)", line, re.I):
            if 1 <= int(empty[1]) <= 4094:
                ev.igmp.setdefault(empty[1], Igmp()).groups.append("None")
                found = True
            else:
                incomplete = True
            continue
        # The source must be explicit. Never infer one from a router or querier.
        row = re.fullmatch(
            r"(\d{1,4})\s+(?:\(([\d.]+|\*)\s*,\s*([\d.]+)\)|([\d.]+))\s+"
            r"(?:igmp|static|user|I|S)(?:\s+v[123])?(?:\s+(.+))?", line, re.I)
        if not row:
            if re.match(r"(?:\d|Vlan\s*\d)", line, re.I):
                incomplete = True
            continue
        vlan, source, pair_group, simple_group, column = row.groups()
        group = _ip(pair_group or simple_group, group=True)
        if not 1 <= int(vlan) <= 4094 or not group or (source and source != "*" and not valid_source(source)):
            incomplete = True
            continue
        ports, recognised = _group_ports(column) if column else ([], True)
        pending = not column or column.endswith(",")
        while recognised and index < len(lines):
            next_line = lines[index]
            if not next_line.strip() or not (pending or next_line[0].isspace()):
                break
            more, valid = _group_ports(next_line.strip())
            if not valid:
                break
            ports.extend(more)
            pending = next_line.rstrip().endswith(",")
            index += 1
        incomplete |= pending or not recognised
        members = _join(*dict.fromkeys(ports))
        if source:
            entry = f"({source}, {group})" + (f" on {members}" if members else "")
        else:
            entry = f"{group} ({members or 'ports unknown'})"
        ev.igmp.setdefault(vlan, Igmp()).groups.append(entry)
        found = True
    return found and not incomplete


def _igmp(ev: Evidence, command: str, output: str) -> bool:
    if command == _GROUPS:
        return _groups(ev, output)
    vlan, found = "*", False
    for line in map(str.strip, output.splitlines()):
        if m := re.fullmatch(r"Vlan\s*(\d{1,4})(?::(?:\s*IGMP switch querier status)?)?", line, re.I):
            if 1 <= int(m[1]) <= 4094:
                vlan = m[1]
                continue
        if command in (_IGMP, _QUERIER) and re.match(r"vlan\s*\d", line, re.I):
            # Do not attribute an unfamiliar section to the preceding VLAN.
            vlan = ""
            warning = f"{command} had an unreadable VLAN heading"
            if warning not in ev.gaps:
                ev.gaps.append(warning)
            continue
        if line.lower().startswith("global igmp"):
            vlan = "*"
            continue
        if command in (_IGMP, _QUERIER):
            if not vlan:
                continue
            item = ev.igmp.setdefault(vlan, Igmp())
            if m := re.fullmatch(r"IGMP snooping(?: Oper State)?\s*:\s*(Enabled|Disabled)", line, re.I):
                item.observed = m[1].capitalize()
            elif m := re.fullmatch(r"IGMPv2 immediate leave\s*:\s*(Enabled|Disabled)", line, re.I):
                item.observed_fast_leave = m[1].capitalize()
            elif m := re.fullmatch(r"query[- ]interval(?: \(sec\))?\s*:\s*(\d{1,5})", line, re.I):
                # Local querier settings can be visible even when another device won.
                item.interval = item.interval or m[1] + " s"
            elif m := re.fullmatch(r"admin state\s*:\s*(Enabled|Disabled)(?: \(state inherited\))?", line, re.I):
                if not item.querier:
                    item.querier = m[1].capitalize()
            elif m := re.fullmatch(r"source IP address\s*:\s*([\d.]+)", line, re.I):
                if (address := _ip(m[1])) and address not in item.querier.split(", "):
                    item.querier = _join(item.querier, address)
            elif m := re.fullmatch(r"(?:elected querier is |active querier\s*:\s*)([\d.]+|none)(?: on port \S+| \(this switch querier\))?", line, re.I):
                item.active = "None" if m[1].lower() == "none" else _ip(m[1])
            elif command == _QUERIER and (m := re.fullmatch(
                    r"(\d{1,4})\s+([\d.]+|none)(?:\s+v[123]\s+\S+)?", line, re.I)):
                item = ev.igmp.setdefault(m[1], Igmp())
                item.active = "None" if m[2].lower() == "none" else _ip(m[2])
            else:
                continue
        elif command == _ROUTER and (m := re.fullmatch(r"(\d{1,4})\s+(.+)", line)):
            ports = re.findall(rf"(?:^|[,\s])({_PORT}|Router)(?:\((?:dynamic|static)\))?(?=$|[,\s])", m[2], re.I)
            if not ports:
                continue
            item = ev.igmp.setdefault(m[1], Igmp())
            item.observed_routers = _join(item.observed_routers, *map(_normalize_port, ports))
        else:
            continue
        found = True
    return found


# Common Dante clock/audio and AES67 clock/media markings. A policy name or a
# reset on a different class is insufficient evidence of an AV marking change.
_AV = {34, 46, 56}
_DSCP = {"ef": 46, "af41": 34, "cs7": 56, "default": 0, "cs0": 0}


def _dscp(word: str) -> int:
    return int(word) if re.fullmatch(r"[0-9]{1,2}", word) else _DSCP.get(word.lower(), -1)


def _matches(lines: list[str], match_any: bool) -> set[int]:
    """Resolve plain DSCP matches. Other classifiers might overlap a later rule."""
    codes = set()
    for line in lines:
        if line.lower().startswith("description "):
            continue
        match = re.fullmatch(r"match (?:ip )?dscp ([a-z0-9 ]+)", line, re.I)
        if not match or (codes and not match_any):
            return set()
        codes.update(_dscp(word) for word in match[1].split())
    return codes


def _policy(name: str, body: list[str], classes: dict[str, set[int]]) -> Qos:
    """Resolve simple MQC policies in first-match order. Never expand ACLs."""
    policy = Qos(handling="unknown", policy=name)
    rules = {}
    current = None
    for line in body:
        if match := re.fullmatch(rf"class ({_NAME})", line, re.I):
            current = rules.setdefault(match[1], [])
        elif line.lower().startswith("class "):
            return policy
        elif current is not None:
            current.append(line)
    remaining = _AV.copy()
    preserved = set()
    for label, actions in rules.items():
        matched = remaining.copy() if label == "class-default" else classes.get(label, set())
        if not matched:
            # An unresolved earlier match might take any of the priority codes.
            remaining.clear()
        selected = matched & remaining
        remaining -= selected
        scope = "DSCP " + "/".join(map(str, sorted(selected))) if selected else label
        for action in actions:
            if m := re.fullmatch(r"set (?:ip )?dscp ([a-z0-9]+)", action, re.I):
                value = _dscp(m[1])
                if value < 0 or value > 63:
                    continue
                detail = f"{scope} → DSCP {value}"
                policy.policy = _join(policy.policy, detail)
                if selected and value == 0:
                    policy.handling, policy.reason = "reset", f"{name} {detail} (best effort)"
                elif selected == {value}:
                    preserved |= selected
            elif action.lower() == "trust dscp":
                policy.policy = _join(policy.policy, f"{scope} trusts DSCP")
                preserved |= selected
            elif m := re.fullmatch(r"(priority|bandwidth)(?: (level|percent|remaining percent))?(?: (\d+))?", action, re.I):
                kind, units, number = m.groups()
                summary = " ".join(filter(None, (label, kind, units, number)))
                policy.scheduling = _join(policy.scheduling, summary)
    if preserved == _AV and policy.handling != "reset":
        policy.handling, policy.reason = "preserve", f"{name} preserves DSCP 34/46/56"
    return policy


def _port_qos(lines: list[str], policies: dict[str, Qos]) -> Qos:
    qos = Qos()
    handling = {}
    for line in lines:
        if m := re.fullmatch(r"(no )?(?:(?:mls |auto )?qos )?trust (dscp|cos|ip-precedence)", line, re.I):
            qos.trust = ("No " if m[1] else "") + m[2].upper()
            if qos.trust == "DSCP":
                handling["preserve"] = "DSCP trust configured"
            else:
                handling["unknown"] = "DSCP treatment unresolved"
        elif m := re.fullmatch(rf"service-policy (input|output) ({_NAME})", line, re.I):
            direction, name = m.groups()
            rule = policies.get(name, Qos(policy=name, handling="unknown"))
            qos.policy = _join(qos.policy, direction + " " + rule.policy)
            qos.scheduling = _join(qos.scheduling, rule.scheduling)
            if rule.handling == "unknown":
                handling["unknown"] = f"{direction} {name} marking unresolved"
            else:
                handling[rule.handling] = direction + " " + rule.reason
        elif line.lower() == "priority-queue out":
            qos.scheduling = _join(qos.scheduling, "Egress priority queue")
        elif m := re.fullmatch(r"srr-queue bandwidth (share|shape) ((?:\d+ ){3}\d+)", line, re.I):
            qos.scheduling = _join(qos.scheduling, f"SRR {m[1]} {m[2]}")
        elif re.match(r"(?:no )?(?:service-policy|(?:mls |auto )?qos|trust|source template)\b", line, re.I):
            handling["unknown"] = "Other QoS settings or template, marking unresolved"
    for value in ("reset", "unknown", "preserve"):
        if value in handling:
            qos.handling, qos.reason = value, handling[value]
            break
    return qos


def _config(ev: Evidence, data: ParsedSwitchData, config: str) -> set[str]:
    classes, policy_maps, ports, templates = {}, {}, {}, {}
    match_any = set()
    current = None
    for line in config.splitlines():
        if not line.strip():
            continue
        if line[0].isspace():
            if current is not None:
                current.append(line.strip())
            continue
        line = line.strip()
        current = None
        if m := re.fullmatch(rf"class-map(?: match-(any|all))? ({_NAME})", line, re.I):
            current = classes[m[2]] = []
            if (m[1] or "").lower() == "any":
                match_any.add(m[2])
        elif m := re.fullmatch(rf"policy-map ({_NAME})", line, re.I):
            current = policy_maps[m[1]] = []
        elif m := re.fullmatch(rf"template ({_NAME})", line, re.I):
            current = templates[m[1]] = []
        elif m := re.fullmatch(rf"interface ({_PORT})", line, re.I):
            current = ports[_normalize_port(m[1])] = []
        elif m := re.fullmatch(
                r"mls qos srr-queue output dscp-map queue (\d+) threshold (\d+) ([\d ]+)", line, re.I):
            qos = ev.qos.setdefault("*", Qos())
            qos.mapping = _join(qos.mapping, f"DSCP {m[3]} → Q{m[1]} T{m[2]}")
        else:
            _igmp_config(ev, line)

    if current is not None:
        # The prompt can be seen halfway through a reference or a DSCP number.
        # Discard this final block if there is no following header or delimiter.
        current.clear()
        ev.gaps.append("Unfinished final IOS configuration block ignored")
    # Only this documented family/version default, and only with a complete
    # configuration. It says nothing about priority scheduling or counter data.
    dynamic = re.search(r"(?im)^autoconf enable\b", config)
    if (_c9300(data) and privilege_level(data) == 15
            and config.rstrip().endswith("\nend") and not dynamic
            and not re.search(r"(?im)^(?:no )?mls qos\b", config)):
        default = ev.qos.setdefault("*", Qos())
        default.platform_default = True
        default.trust = "DSCP (C9300 IOS XE 17.12 default)"
        default.handling = "preserve"
        default.reason = "C9300 IOS XE 17.12 wired default preserves DSCP"
    mls_disabled = re.search(r"(?im)^no mls qos[ \t]*$", config)
    if mls_disabled:
        ev.qos.setdefault("*", Qos()).trust = "MLS QoS disabled"
    codes = {name: _matches(lines, name in match_any) for name, lines in classes.items()}
    policies = {name: _policy(name, body, codes) for name, body in policy_maps.items()}
    for port, lines in ports.items():
        sources = [m[1] for line in lines if (m := re.fullmatch(rf"source template ({_NAME})", line, re.I))]
        # Follow one static source with no direct QoS overlay. Multiple sources,
        # dynamic bindings and unresolved references cannot establish treatment.
        qos = _port_qos(lines, policies)
        if len(sources) == 1 and sources[0] in templates and not dynamic:
            direct = _port_qos([line for line in lines if not line.lower().startswith("source template ")], policies)
            if direct == Qos():
                qos = _port_qos(templates[sources[0]], policies)
                if qos.reason:
                    qos.reason = f"Template {sources[0]} · {qos.reason}"
                if qos.trust:
                    qos.trust += f" (template {sources[0]})"
                if qos.policy:
                    qos.policy = f"Template {sources[0]} · {qos.policy}"
        if qos != Qos():
            if mls_disabled and qos.handling:
                qos.handling, qos.reason = "unknown", "MLS QoS disabled globally, verify effective policy"
            ev.qos[port] = qos
    return {name for name, lines in ports.items() if "switchport mode trunk" in lines}


def _qos(ev: Evidence, command: str, output: str) -> bool:
    port, found = "", False
    mapping = {}
    for line in map(str.strip, output.splitlines()):
        if command == _MAP:
            if m := re.fullmatch(r"([0-6])\s*:\s*((?:\d\d-\d\d\s*){1,10})", line):
                start = int(m[1]) * 10
                for code, pair in enumerate(m[2].split(), start):
                    if code <= 63:
                        mapping[code] = tuple(map(int, pair.split("-")))
            continue
        if re.fullmatch(rf"{_PORT}(?::\d{{1,4}})?", line.rstrip(":")):
            port = _normalize_port(line.rstrip(":"))
            continue
        if command == _POLICY and re.match(r"^[a-z-]+\d", line, re.I):
            port = ""
        if not port:
            continue
        qos = ev.qos.setdefault(port, Qos())
        if m := re.fullmatch(r"trust state\s*:\s*(?:trust )?(dscp|cos|ip-precedence|not trusted|untrusted)", line, re.I):
            qos.observed = m[1].upper()
            # Trust state does not supersede an attached remarking policy.
            if not qos.policy:
                qos.observed_handling = "preserve" if qos.observed == "DSCP" else "unknown"
        elif m := re.fullmatch(r"Egress Priority Queue\s*:\s*(enabled|disabled)", line, re.I):
            qos.observed_scheduling = _join(qos.observed_scheduling, f"Egress priority {m[1]}")
        elif m := re.fullmatch(r"(Shared|Shaped) queue weights(?: \(absolute\))?\s*:\s*([\d ]+)", line, re.I):
            qos.observed_scheduling = _join(qos.observed_scheduling, f"{m[1]} {m[2]}")
        elif m := re.fullmatch(rf"Service-policy (input|output):\s*({_NAME}(?: \(\d{{1,10}}\))?)", line, re.I):
            attached = f"{m[1]} {m[2]}"
            qos.observed_policy = _join(qos.observed_policy, attached)
            if attached not in qos.policy.replace(" · ", ", ").split(", "):
                qos.observed_handling = "unknown"
                qos.reason = "Observed service policy unresolved"
        else:
            continue
        found = True
    if mapping:
        summary = []
        for (_, (queue, threshold)), items in groupby(
                enumerate(sorted(mapping)), lambda pair: (pair[1] - pair[0], mapping[pair[1]])):
            codes = [value for _, value in items]
            label = str(codes[0]) if len(codes) == 1 else f"{codes[0]}-{codes[-1]}"
            summary.append(f"{label} → Q{queue} T{threshold}")
        ev.qos.setdefault("*", Qos()).observed_mapping = "DSCP " + ", ".join(summary)
        return len(mapping) == 64
    return found


def parse(data: ParsedSwitchData, config: str, outputs: dict[str, str]) -> Evidence:
    ev = Evidence(vendor="Cisco IOS")
    trunks = _config(ev, data, config) if config else set()
    for command in COMMANDS:
        if command not in outputs:
            continue
        output = outputs[command]
        if command in (_CDP, _LLDP):
            read = _neighbours(data, output, command == _CDP)
        elif command == _BUNDLE:
            read = _bundles(data, output, config, trunks)
        elif command.startswith(_IGMP):
            read = _igmp(ev, command, output)
        else:
            read = _qos(ev, command, output)
        if not read:
            ev.gaps.append(f"{command} incomplete or no recognised entries")
    # On the C9300, IOS XE 17.12 supports policies on physical
    # EtherChannel members. A Po-only policy cannot establish forwarding.
    if _c9300(data):
        for port, qos in ev.qos.items():
            if port.startswith("Po") and (qos.policy or qos.trust or qos.observed_policy or qos.observed):
                qos.handling, qos.observed_handling = "unknown", ""
                qos.reason = "C9300 EtherChannel QoS must be checked on the members"
                ev.gaps.append(f"{port} · {qos.reason}")
    return ev
