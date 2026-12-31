"""Read ProVision / ArubaOS-Switch IGMP, global QoS classifiers and LLDP tables."""

import re
from ipaddress import IPv4Address

from pint_live.av.models import THIS_SWITCH, Evidence, Igmp, Qos
from pint_live.models import NeighborEntry, ParsedSwitchData
from pint_live.parsers.hp_aruba import _expand_hp_port_range


COMMANDS = (
    "show ip igmp",
    "show ip igmp config",
    "show qos type-of-service",
    "show qos queue-config",
    "show bandwidth output",
    "show lldp info remote-device",
)
_LLDP = COMMANDS[-1]
_LLDP_HEADING = re.compile(r"(PortId)[ \t]+(PortDescr)[ \t]+(SysName)", re.I)
_MAX_DETAIL = 96    # ports read one at a time when the table shortens a row

_PORT = r"(?:trk|(?:\d{1,3}/)?[a-z]?)\d{1,4}"
_PORT_LIST = rf"{_PORT}(?:[,-] *{_PORT})*"


def _igmp_setting(igmp: Igmp, line: str, ports: dict[str, str]) -> None:
    state = "Disabled" if line.startswith("no ") else "Enabled"
    command = line.removeprefix("no ")
    if command == "ip igmp":
        igmp.snooping = state
    elif command == "ip igmp querier":
        igmp.querier = state
    elif match := re.fullmatch(r"ip igmp query[ -]interval (\d{1,5})", line):
        igmp.interval = f"{match[1]} s"
    elif match := re.fullmatch(rf"ip igmp (forced)?fastleave ({_PORT_LIST})", command):
        members = [ports[p] for p in _expand_hp_port_range(match[2]) if p in ports]
        if match[1]:
            # Automatic Fast-Leave is single-client aware. Only forced mode
            # shortens the wait for other receivers on a shared port.
            if state == "Enabled":
                igmp.fast_ports.extend(members)
            else:
                igmp.fast_ports = [p for p in igmp.fast_ports if p not in members]
        elif members:
            setting = f"Automatic {state.lower()} on {', '.join(members)}"
            igmp.fast_leave = ", ".join(filter(None, (igmp.fast_leave, setting)))


def _igmp_config(output: str, evidence: Evidence) -> None:
    # Querier Allowed is a setting, even when this switch won the election.
    # Some versions put Forward with High Priority between the other two.
    headings = " ".join(line for line in output.splitlines() if not re.match(r"\s*\d", line))
    priority = r"\s+(?:Yes|No)" if re.search(r"Forward|Priority", headings, re.I) else ""
    read = False
    for line in output.splitlines():
        row = re.fullmatch(rf"\s*(\d{{1,4}})\s+\S.{{0,64}}?\s+(Yes|No){priority}\s+(Yes|No)"
                           r"(?:\s+[123])?(?:\s+(\d{2,5}))?\s*", line, re.I)
        if row and 1 <= int(row[1]) <= 4094:
            igmp = evidence.igmp.setdefault(row[1], Igmp())
            igmp.snooping = "Enabled" if row[2].lower() == "yes" else "Disabled"
            igmp.querier = "Enabled" if row[3].lower() == "yes" else "Disabled"
            igmp.interval = f"{row[4]} s" if row[4] else igmp.interval
            read = True
    if output and not read:
        evidence.gaps.append("show ip igmp config format unknown")


def _address(text: str) -> str:
    try:
        address = IPv4Address(text)
    except ValueError:
        return ""
    return "" if address.is_unspecified or address.is_multicast or address.is_reserved else str(address)


def _igmp_status(output: str, evidence: Evidence, addresses: dict[str, str]) -> None:
    igmp, vlan = None, ""
    groups = port_column = False
    read = incomplete = False
    lines = output.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        index += 1
        if re.match(r"VLAN(?:\s+ID\b|\s*\d|\s*:)", line, re.I):
            # A damaged or unfamiliar heading still ends the preceding scope.
            match = re.fullmatch(r"VLAN ID\s*:\s*(\d{1,4})", line, re.I)
            if match and 1 <= int(match[1]) <= 4094:
                vlan = match[1]
                igmp = evidence.igmp.setdefault(vlan, Igmp())
            else:
                igmp = None
                incomplete = True
            groups = False
        elif igmp is None:
            continue
        elif match := re.fullmatch(r"Querier Address(?: \[this switch\])?\s*:\s*(\S.*)", line, re.I):
            # ProCurve can say who it is in words, and leave out its own address.
            querier = match[1].lower()
            if querier in ("none", "no querier detected yet"):
                igmp.active = "None"
            elif querier == "this switch is querier":
                igmp.active = _address(addresses.get(vlan, "")) or THIS_SWITCH
            elif address := _address(querier):
                igmp.active = address
            else:
                continue
            read = True
            igmp.observed = "Enabled"
        elif line.lower() == "igmp is not enabled":
            igmp.observed = "Disabled"
            read = True
        elif match := re.fullmatch(rf"Ports with multicast routers\s*:\s*({_PORT_LIST}|None)", line, re.I):
            igmp.observed_routers = match[1]
        elif re.fullmatch(r"Active Group Addresses\s*:\s*(?:None|0)", line, re.I):
            igmp.groups.append("None")
            groups = False
        elif line.lower().startswith("active group addresses"):
            groups = True
            port_column = bool(re.search(r"\bPorts\s+Reports\s+Queries\s*$", line, re.I))
        elif groups and line.lower() in {"none", "no active groups"}:
            igmp.groups.append("None")
            groups = False
        elif groups and (fields := line.split()) and fields[0].count(".") == 3:
            try:
                address = IPv4Address(fields[0])
            except ValueError:
                incomplete = True
                continue
            if not address.is_multicast:
                incomplete = True
                continue
            # A tracking-only table reports no ports. Never read an expiry,
            # report count or query count as a numeric interface.
            group = str(address)
            if port_column and len(fields) > 1 and fields[1].lower() in {"filter", "standard", "static"}:
                parts = [line]
                while parts[-1].endswith(",") and index < len(lines):
                    more = lines[index].strip()
                    if not re.fullmatch(rf"{_PORT_LIST}(?:,|\s+\d+\s+\d+)?", more, re.I):
                        break
                    parts.append(more)
                    index += 1
                row = re.sub(r",\s+", ",", " ".join(parts)).split()
                if (len(row) >= 6 and row[-1].isdigit() and row[-2].isdigit()
                        and re.fullmatch(_PORT_LIST, row[-3], re.I)):
                    group += f" on {row[-3]}"
                else:
                    incomplete = True
            igmp.groups.append(group)
        elif groups and line and not re.fullmatch(r"[-\s=]+", line):
            groups = False
    if incomplete:
        evidence.gaps.append("show ip igmp group table incomplete or unrecognised")
    if output and not read and not re.search(r"Total VLANs with IGMP enabled\s*:\s*0\b", output, re.I):
        evidence.gaps.append("show ip igmp missing a recognised querier status")


def _codepoint(token: str) -> int | None:
    if re.fullmatch(r"[01]{6}", token):
        return int(token, 2)
    if re.fullmatch(r"\d{1,2}", token) and int(token) <= 63:
        return int(token)
    if token == "ef":
        return 46
    if re.fullmatch(r"cs[0-7]", token):
        return 8 * int(token[2])
    if re.fullmatch(r"af[1-4][1-3]", token):
        return 8 * int(token[2]) + 2 * int(token[3])
    return None


def _queues(output: str, evidence: Evidence) -> dict[str, str]:
    queues = {}
    for line in output.splitlines():
        row = re.fullmatch(r"\s*([1-8])\s+([0-7](?:[-,] *[0-7])*)(?:\s+\d{1,3}%?)?\s*", line)
        if row:
            for priority in _expand_hp_port_range(row[2].replace(" ", "")):
                if priority in queues and row[1] != queues[priority]:
                    evidence.gaps.append("show qos queue-config contains conflicting priorities")
                    return {}
                queues[priority] = row[1]
    if output and not queues:
        evidence.gaps.append("show qos queue-config format unknown")
    return queues


def _bandwidth(values: list[str]) -> str:
    if values == ["disabled"]:
        return "Minimum bandwidth disabled"
    if len(values) in (2, 4, 8) and all(re.fullmatch(r"[0-9]{1,2}|100|strict", value) for value in values):
        return "Minimum bandwidth " + ", ".join(
            f"Q{number} {value}" + ("%" if value.isdecimal() else "")
            for number, value in enumerate(values, 1)
        )
    return ""


def _port_policy(qos: Qos, line: str, scope: str = "Source port") -> None:
    if line.startswith("bandwidth-min output "):
        qos.scheduling = _bandwidth(line.split()[2:])
    elif match := re.fullmatch(r"qos priority ([0-7])", line):
        qos.policy = ", ".join(filter(None, (qos.policy, f"{scope} priority {match[1]}")))
    elif line.startswith(("qos dscp ", "service-policy ")):
        # Source-port classification can be superseded by higher-precedence
        # ToS, application or device classifiers. Do not assert a reset here.
        dscp = _codepoint(line.split()[-1]) if line.startswith("qos dscp ") else None
        policy = f"{scope} marks DSCP {dscp}" if dscp is not None else f"{scope} service policy unresolved"
        qos.policy = ", ".join(filter(None, (qos.policy, policy)))
        qos.handling = "unknown"
        qos.reason = "Verify the precedence of overlapping classifiers"


def _running(config: str, ports: dict[str, str], data: ParsedSwitchData,
             evidence: Evidence) -> tuple[list[str], dict[str, str]]:
    """Return the global QoS lines and the switch's own address in each VLAN."""
    vlan_ports = {v.vlan_id: v.tagged_ports + v.untagged_ports for v in data.vlans}
    global_qos, addresses = [], {}
    vlan, interfaces = "", []
    for source in config.splitlines():
        line = " ".join(source.lower().split())
        if not line:
            continue
        if not source[0].isspace() or line in ("exit", "!"):
            vlan, interfaces = "", []
        if match := re.fullmatch(r"vlan (\d{1,4})", line):
            if 1 <= int(match[1]) <= 4094:
                vlan = match[1]
        elif match := re.fullmatch(rf"interface ({_PORT_LIST})", line):
            interfaces = [ports[p] for p in _expand_hp_port_range(match[1]) if p in ports]
        elif vlan and (match := re.fullmatch(r"ip address ([\d.]+)(?: [\d.]+|/\d+)", line)):
            addresses.setdefault(vlan, match[1])
        elif vlan and line.startswith(("ip igmp", "no ip igmp")):
            _igmp_setting(evidence.igmp.setdefault(vlan, Igmp()), line, ports)
        elif vlan and line.startswith(("qos ", "service-policy ")):
            for label in vlan_ports.get(vlan, []):
                if port := ports.get(label.lower()):
                    _port_policy(evidence.qos.setdefault(port, Qos()), line, f"VLAN {vlan}")
        elif interfaces and line.startswith(("qos ", "bandwidth-min ", "service-policy ")):
            for port in interfaces:
                _port_policy(evidence.qos.setdefault(port, Qos()), line)
        elif not source[0].isspace() and line.startswith(("qos ", "no qos ")):
            global_qos.append(line)
    for igmp in evidence.igmp.values():
        if igmp.fast_ports:
            igmp.fast_leave = ", ".join(filter(None, (igmp.fast_leave, "Forced")))
    return global_qos, addresses


def _global_qos(lines: list[str], output: str, queues: dict[str, str], evidence: Evidence) -> None:
    # The show commands describe current settings. They cannot verify DSCP
    # on the wire. In particular, a configured map alone never enables ToS.
    qos = Qos()
    priorities, remarks = {}, {}
    incomplete_table = False
    ambiguous = False
    for line in lines:
        if line == "qos type-of-service diff-services":
            qos.trust = "DSCP (Diff-services)"
        elif line in ("qos type-of-service ip-precedence", "no qos type-of-service"):
            qos.trust = "ToS disabled" if line.startswith("no") else "IP precedence"
        elif row := re.fullmatch(r"qos dscp-map (\S+) priority ([0-7])(?: .*)?", line):
            if (code := _codepoint(row[1])) is not None:
                priorities[code] = row[2]
        elif row := re.fullmatch(r"qos type-of-service diff-services (\S+) dscp (\S+)", line):
            code, target = _codepoint(row[1]), _codepoint(row[2])
            if code is not None and target is not None:
                remarks[code] = target
            else:
                ambiguous = True
        elif line.startswith(("qos type-of-service ", "qos udp-port ", "qos tcp-port ", "qos device-priority ")):
            ambiguous = True

    mode = re.search(r"^ *(?:Type of Service|DSCP-based Prioritization) *: *(Differentiated Services|IP Precedence|Disabled) *$", output, re.I | re.M)
    if mode:
        setting = {"differentiated services": "DSCP (Diff-services)", "ip precedence": "IP precedence",
                   "disabled": "ToS disabled"}[mode[1].lower()]
        if qos.trust and setting != qos.trust:
            ambiguous = True
        qos.trust = setting
        if setting.startswith("DSCP"):
            table = re.findall(r"^ *([01]{6}) +([01]{6})? *\| *(No-override|[0-7]) *$", output, re.I | re.M)
            if not table:
                evidence.gaps.append("show qos type-of-service codepoints unknown")
                ambiguous = True
            incomplete_table = not {34, 46, 56}.issubset(int(row[0], 2) for row in table)
            for raw, replacement, priority in table:
                code = int(raw, 2)
                priorities[code] = priority
                target = int(replacement, 2) if replacement else code
                if code in remarks and target != remarks[code]:
                    ambiguous = True
                if target != code:
                    remarks[code] = target
    elif output:
        evidence.gaps.append("show qos type-of-service format unknown")
        ambiguous = True

    qos.mapping = ", ".join(
        f"DSCP {code} to 802.1p {priority}" + (f" to Q{queues[priority]}" if priority in queues else "")
        for code, priority in sorted(priorities.items())
    )
    if queues and not priorities:
        qos.mapping = ", ".join(f"802.1p {p} to Q{q}" for p, q in sorted(queues.items()))
    qos.policy = ", ".join(f"DSCP {code} to {value}" for code, value in sorted(remarks.items()))
    if ambiguous:
        qos.handling = "unknown"
        qos.reason = "ToS evidence incomplete or overlapping classifiers"
        evidence.gaps.append(qos.reason)
    elif qos.trust.startswith("DSCP"):
        qos.handling, qos.reason = "preserve", "Diff-services classification"
        for code in (56, 46, 34):
            if code in remarks and remarks[code] != code:
                qos.reason = f"Diff-services marks DSCP {code} to {remarks[code]}"
                qos.handling = "unknown"
                if remarks[code] == 0:
                    qos.handling = "reset"
                    qos.reason += " (best effort)"
                    break
    elif remarks or qos.trust:
        qos.handling, qos.reason = "unknown", "Active DSCP classification unconfirmed"
    if incomplete_table and qos.handling == "preserve":
        qos.handling = "unknown"
        qos.reason = "show qos type-of-service omitted AV codepoints"
        evidence.gaps.append(qos.reason)
    if qos != Qos():
        evidence.qos["*"] = qos


def _lldp_rows(output: str):
    """Yield the port, chassis ID, port ID, description and name of each table row."""
    # Slice by the header. Both chassis ID and port description can contain spaces.
    columns = None
    for line in output.splitlines():
        if match := _LLDP_HEADING.search(line):
            columns = match.start(1), match.start(2), match.start(3)
        elif columns and "|" in line:
            a, b, c = columns
            port, bar, _ = line.partition("|")
            yield port.strip(), line[len(port) + len(bar):a].strip(), line[a:b].strip(), line[b:c].strip(), line[c:].strip()


def follow_ups(command: str, output: str) -> list[str]:
    """Ask for the full report only on ports whose row was cut short."""
    if command != _LLDP:
        return []
    # The description matters only when the port ID is a MAC address.
    ports = [port for port, _, remote, description, device in _lldp_rows(output)
             if re.fullmatch(_PORT, port, re.I)
             and ("..." in remote or "..." in device or ("..." in description and " " in remote))]
    return [f"{_LLDP} {port}" for port in dict.fromkeys(ports)][:_MAX_DETAIL]


def _lldp_details(output: str, port: str) -> list[dict[str, str]]:
    """Split a port's full report into its neighbours."""
    fields = {"local port": "", "chassisid": "chassis", "portid": "remote", "sysname": "device",
              "portdescr": "description"}
    reports = []
    for line in output.splitlines():
        label, colon, value = line.partition(":")
        label, value = label.strip().lower(), value.strip()
        if not colon or label not in fields:
            continue
        if label == "local port":
            reports.append({} if value.lower() == port.lower() else None)
        elif reports and reports[-1] is not None and reports[-1].setdefault(fields[label], value) != value:
            reports[-1] = None
    return [report for report in reports if report]


def _full_report(row: tuple[str, ...], details: list[dict[str, str]]) -> dict[str, str] | None:
    """Return the one full report that agrees with everything visible in a shortened row."""
    def agrees(cell, value):
        return value.startswith(cell[:-3].rstrip()) if cell.endswith("...") else value == cell

    _, chassis, remote, description, device = row
    matches = [
        report for report in details
        if all(agrees(cell, report.get(key, "")) for key, cell in (
            ("chassis", chassis), ("remote", remote), ("description", description), ("device", device)))
    ]
    if len(matches) != 1 or any("..." in matches[0].get(key, "") for key in ("remote", "device")):
        return None
    return matches[0]


def _lldp(data: ParsedSwitchData, output: str, ports: dict[str, str], evidence: Evidence,
          outputs: dict[str, str] | None = None) -> None:
    # Do not mistake a truncated port or system name for a peer.
    unread = False
    for row in _lldp_rows(output):
        label, _, remote, description, device = row
        port = ports.get(label.lower())
        if port and (detail := (outputs or {}).get(f"{_LLDP} {label}", "")):
            if report := _full_report(row, _lldp_details(detail, label)):
                # The report's management address stays out. A routing switch can
                # advertise a different address from the one that was polled.
                remote, device = report.get("remote", ""), report.get("device", "")
                description = report.get("description", "")
        is_mac = re.fullmatch(r"(?:[0-9a-f]{2} ){5}[0-9a-f]{2}", remote, re.I)
        if port and not device and is_mac:
            # The remote port is visible. A missing system name cannot identify a peer.
            data.neighbors.append(NeighborEntry("LLDP", port, remote_port=remote))
            unread = True
            continue
        named = re.fullmatch(r"[\w.-][\w. -]{0,127}", device) and "..." not in device
        if port and named and is_mac and description and "..." not in description:
            # As on FastIron, the port ID is a MAC address and the description
            # names the port. The Map accepts it only if the peer has that port.
            data.neighbors.append(NeighborEntry(
                "LLDP", port, device_id=device, remote_port=description, port_id=remote,
                port_source="Port ID (MAC address)", port_description=description,
                issue="Unverified port description"))
            continue
        if not port or not named or "..." in remote or not re.fullmatch(r"[\w./:-]{1,64}", remote):
            if port:
                data.neighbors.append(NeighborEntry("LLDP", port, issue="Incomplete neighbour report"))
            unread = True
            continue
        data.neighbors.append(NeighborEntry("LLDP", port, device_id=device, remote_port=remote,
                                            port_source="Port ID"))
    # A heading with no rows is a complete reply. Nothing was heard.
    if output and (unread or not _LLDP_HEADING.search(output)):
        evidence.gaps.append("show lldp info remote-device has unreadable or incomplete neighbours")


def parse(data: ParsedSwitchData, config: str, outputs: dict[str, str]) -> Evidence:
    evidence = Evidence(vendor="HP/Aruba")
    ports = {item.port.lower(): item.port for item in data.ports_and_lags}
    global_qos, addresses = _running(config, ports, data, evidence)
    _igmp_config(outputs.get("show ip igmp config", ""), evidence)
    _igmp_status(outputs.get("show ip igmp", ""), evidence, addresses)
    queues = _queues(outputs.get("show qos queue-config", ""), evidence)
    _global_qos(global_qos, outputs.get("show qos type-of-service", ""), queues, evidence)
    output = outputs.get("show bandwidth output", "")
    read = False
    for line in output.lower().splitlines():
        fields = line.split()
        if fields and fields[0] in ports and (setting := _bandwidth(fields[1:])):
            evidence.qos.setdefault(ports[fields[0]], Qos()).scheduling = setting
            read = True
    if output and not read:
        evidence.gaps.append("show bandwidth output format unknown")
    _lldp(data, outputs.get(_LLDP, ""), ports, evidence, outputs)
    return evidence
