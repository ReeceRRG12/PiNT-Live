"""Parsers for Ruckus ICX (FastIron OS) CLI output."""

import re
from collections.abc import Iterator
from ipaddress import ip_address
from typing import Optional

from pint_live.models import InterfaceEntry, LagEntry, MacEntry, NeighborEntry, VlanEntry, ParsedSwitchData
from pint_live.parsers.common import complete_table, interface_numbers, paged, read_refusal, unread_macs
from pint_live.parsers.fdp import parse_fdp
from pint_live.parsers.lldp_med import parse_med


# ---------------------------------------------------------------------------
# Version / hostname
# ---------------------------------------------------------------------------

def _parse_version(output: str, data: ParsedSwitchData) -> None:
    for line in output.splitlines():
        if "System Name:" in line:
            data.hostname = line.split(":", 1)[1].strip()
        elif m := re.search(r"\bHW:\s+((?:Stackable\s+)?(?:Ruckus\b|ICX).*)", line, re.IGNORECASE):
            data.model = m.group(1).strip()
        elif "SW: Version" in line:
            m = re.search(r"Version\s+(\S+)", line)
            if m:
                data.firmware = m.group(1)


# ---------------------------------------------------------------------------
# Interfaces  (show interfaces brief)
# ---------------------------------------------------------------------------
#
# Port    Link    State   Dupl Speed Trunk Tag Pvid Pri MAC             Name
# 1/1/1   Up      Forward Full 1G    None  No  1    0   cc4e.24ab.cdef
# 1/1/48  Up      Forward Full 1G    1     No  1    0   cc4e.24ab.cdef uplink-sw2
# lg1     Up      Forward Full 2G    1     Yes N/A  0   cc4e.24ab.cdef
#
# A breakout cable splits port 1/2/4 into 1/2/4:1 to 1/2/4:4.

_FULL_PORT = r"\d+/\d+/\d+(?::\d)?"
_PORT = rf"(?:{_FULL_PORT}|\d+(?:/\d+)?)"

_INTF_RE = re.compile(
    rf"^(?P<port>{_PORT}|lg(?P<lag_id>\d+))\s+"
    r"(?P<link>\S+)\s+"
    r"(?P<state>\S+)\s+"
    r"(?P<duplex>\S+)\s+"
    r"(?P<speed>\S+)\s+"
    r"(?P<trunk>\S+)\s+"
    r"(?P<tag>\S+)\s+"
    r"(?P<pvid>\S+)\s+"
    r"(?P<pri>\S+)\s+"
    r"(?P<mac>[0-9a-f]{4}\.[0-9a-f]{4}\.[0-9a-f]{4}|N/A|None|-)"
    r"(?:\s+(?P<name>.+))?$",
    re.IGNORECASE,
)


def _parse_interfaces(output: str, data: ParsedSwitchData) -> None:
    incomplete = False
    seen, ambiguous = set(), set()
    for line in output.splitlines():
        m = _INTF_RE.match(line.strip())
        if not m:
            if not incomplete and re.match(r"^\s*(?:\d+(?:/\S+)?|lg\d+)(?:\s|$)", line, re.I):
                data.warnings.append("show interfaces brief had an unreadable port row")
                incomplete = True
            continue
        if m.group("lag_id"):
            continue
        if m["port"] in seen:
            ambiguous.add(m["port"])
            continue
        seen.add(m["port"])
        data.interfaces.append(InterfaceEntry(
            port=m.group("port"),
            link=m.group("link").capitalize(),
            state=m.group("state").capitalize(),
            duplex=m.group("duplex"),
            speed=m.group("speed"),
            tag=m.group("tag"),
            pvid=m.group("pvid"),
            description=(m.group("name") or "").strip(),
        ))
    if ambiguous:
        data.interfaces = [item for item in data.interfaces if item.port not in ambiguous]
        data.warnings.append("show interfaces brief repeated a physical port. Ambiguous rows omitted")


# ---------------------------------------------------------------------------
# MAC address table  (show mac-address)
# ---------------------------------------------------------------------------
#
# MAC-Address     Port  Type    Vlan
# cc4e.24ab.cdef  1/1/1 Dynamic 1
# 0011.2233.4455  1/1/2 Static  100

_MAC_RE = re.compile(
    r"^(?P<mac>[0-9a-f]{4}\.[0-9a-f]{4}\.[0-9a-f]{4})\s+"
    r"(?P<port>\S+)\s+"
    r"(?P<type>\S+)\s+"
    r"(?P<vlan>\d+)(?=\s|$)",
    re.IGNORECASE,
)


def _parse_mac_table(output: str, data: ParsedSwitchData) -> None:
    skipped = []
    age_first = False
    for line in output.splitlines():
        if re.search(r"(?i)\bPort\s+Age\s+VLAN\s+Type\b", line):
            age_first = True
            continue
        m = _MAC_RE.match(line.strip())
        if not m:
            skipped.append(line)
            continue
        kind = m.group("type")
        if age_first:
            fields = line.split()
            kind = fields[4] if len(fields) > 4 else ""
        data.mac_table.append(MacEntry(
            mac=m.group("mac").upper(),
            port=m.group("port"),
            vlan=m.group("vlan"),
            entry_type=kind.capitalize(),
        ))
    data.warnings += unread_macs("show mac-address", skipped)


# ---------------------------------------------------------------------------
# Running config — VLAN blocks
# ---------------------------------------------------------------------------
#
# Ruckus running config VLAN block format:
#
# vlan 10 name USERS by port
#  tagged ethe 1/1/48
#  untagged ethe 1/1/1 to 1/1/24
# !
# vlan 20 name SERVERS by port
#  tagged ethe 1/1/48
#  untagged ethe 1/1/25 to 1/1/47
# !

_VLAN_HDR_RE  = re.compile(
    r'^vlan\s+(\d+)(?:\s+name\s+(?:"([^"]*)"|(.+?)(?=\s+by\s+port\b|\s*$)))?',
    re.IGNORECASE,
)
_PORT_LIST_RE = re.compile(
    rf"(?<!\S)(?:e(?:the)?\s+({_PORT})|({_FULL_PORT}))(?=\s|$)"
    rf"(?:\s+to\s+({_PORT})(?=\s|$)|(?!\s+to\b))", re.IGNORECASE,
)
_HOSTNAME_RE  = re.compile(r'^hostname\s+["\']?(.+?)["\']?$', re.IGNORECASE)
_LAG_SHOW_HDR_RE = re.compile(
    r'^===\s+LAG\s+"([^"]+)"\s+ID\s+(\d+)\s+\((\S+)\s+(\S+)\)\s+===',
    re.IGNORECASE,
)
_LAG_CFG_HDR_RE = re.compile(r"^lag\s+(.+?)\s+(dynamic|static)\s+id\s+(\d+)$", re.IGNORECASE)
_LAG_REF_RE = re.compile(r"\blag\s+(\d+)(?:\s+to\s+(\d+))?", re.IGNORECASE)


def _expand_port_range(start: str, end: Optional[str]) -> list[str]:
    """Expand 'slot/mod/start to slot/mod/end' into individual port IDs."""
    if end is None:
        return [start]
    s_parts = start.split("/")
    e_parts = end.split("/")
    (first, _, sub), (last, _, last_sub) = s_parts[-1].partition(":"), e_parts[-1].partition(":")
    # Only expand if slot and module match
    if s_parts[:-1] != e_parts[:-1] or bool(sub) != bool(last_sub):
        return [start, end]
    ports = ["/".join([*s_parts[:-1], str(p)]) for p in interface_numbers(first, last)]
    if not sub or not ports:
        return ports
    parts = [f"{port}:{n}" for port in ports for n in range(1, 5)]
    return parts[parts.index(start):parts.index(end) + 1] if {start, end} <= set(parts) else [start, end]


def _parse_port_list(line: str) -> list[str]:
    """Extract all port IDs from a tagged/untagged line, expanding ranges."""
    ports = []
    # Short port IDs need an Ethernet prefix to distinguish LAG numbers.
    for match in _PORT_LIST_RE.finditer(line.replace(",", " ")):
        start, end = match[1] or match[2], match[3]
        if end is None or start.count("/") == end.count("/"):
            ports.extend(_expand_port_range(start, end))
    return ports


def _expand_lag_list(line: str) -> list[str]:
    """Extract LAG IDs from text such as 'lag 1 to 2 lag 6 lag 9 to 11'."""
    lag_ids = []
    for match in _LAG_REF_RE.finditer(line):
        start, end = match.groups()
        lag_ids.extend(str(lag_id) for lag_id in interface_numbers(start, end or start))
    return lag_ids


def _parse_lag_output(output: str, data: ParsedSwitchData) -> None:
    """Parse operational LAG details from ``show lag``."""
    current: Optional[LagEntry] = None
    reading_member_table = False
    wrapped_ports = False

    for line in output.splitlines():
        stripped = line.strip().lstrip("- ").strip()
        if wrapped_ports and line[:1].isspace():
            continuation = stripped.replace(",", " ").strip()
            if re.fullmatch(rf"{_FULL_PORT}(?:\s+{_FULL_PORT})*", continuation):
                current.members.extend(p for p in continuation.split() if p not in current.members)
                continue
        wrapped_ports = False
        header = _LAG_SHOW_HDR_RE.match(stripped)
        if header:
            current = LagEntry(
                lag_id=header.group(2),
                name=header.group(1),
                mode=header.group(3).capitalize(),
                deployed=header.group(4).lower() == "deployed",
            )
            data.lags.append(current)
            reading_member_table = False
            continue
        if current is None:
            continue
        if stripped.startswith("Ports:"):
            wrapped_ports = True
            current.members = _parse_port_list(stripped.split(":", 1)[1])
        elif stripped.startswith("Lag Interface:"):
            current.interface = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("Trunk Type:"):
            current.trunk_type = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("LACP Key:"):
            current.lacp_key = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("Port") and "Link" in stripped and "State" in stripped:
            reading_member_table = True
        elif stripped.startswith("Port") and "[Sys P]" in stripped:
            reading_member_table = False
        elif reading_member_table:
            member = re.match(rf"^({_FULL_PORT})\s+(Up|Down)\b", stripped, re.IGNORECASE)
            if member:
                current.member_states[member.group(1)] = member.group(2).capitalize()
                if member.group(1) not in current.members:
                    current.members.append(member.group(1))


def _parse_lag_config(output: str, data: ParsedSwitchData) -> None:
    """Backfill configured LAG names/members when operational output is absent."""
    lag_map = {lag.lag_id: lag for lag in data.lags}
    current: Optional[LagEntry] = None
    for line in output.splitlines():
        stripped = line.strip().lstrip("- ").strip()
        header = _LAG_CFG_HDR_RE.match(stripped)
        if header:
            lag_id = header.group(3)
            current = lag_map.get(lag_id)
            if current is None:
                current = LagEntry(lag_id=lag_id)
                data.lags.append(current)
                lag_map[lag_id] = current
            current.name = current.name or header.group(1).strip('"')
            current.mode = current.mode or header.group(2).capitalize()
            continue
        if stripped == "!":
            current = None
            continue
        if current is not None and stripped.startswith("ports "):
            members = _parse_port_list(stripped[6:])
            if members and not current.members:
                current.members = members


def _parse_lag_interfaces(output: str, data: ParsedSwitchData) -> None:
    """Add what ``show interfaces brief`` reports for each LAG as a whole.

    The lgN name is what ties a LAG to its MACs, and ``show lag`` can be empty.
    """
    lag_map = {lag.lag_id: lag for lag in data.lags}
    for line in output.splitlines():
        m = _INTF_RE.match(line.strip())
        if not m or not m.group("lag_id"):
            continue
        lag = lag_map.get(m.group("lag_id"))
        if lag is None:
            lag = LagEntry(lag_id=m.group("lag_id"), name=(m.group("name") or "").strip())
            data.lags.append(lag)
        lag.interface = m.group("port")
        lag.link = m.group("link").capitalize()
        lag.state = m.group("state").capitalize()
        lag.duplex = m.group("duplex")
        lag.speed = m.group("speed")
        lag.pvid = m.group("pvid")


def _parse_running_config(output: str, data: ParsedSwitchData) -> set[str]:
    """Return interfaces explicitly removed from untagged membership."""
    excluded: set[str] = set()
    current_vlan: Optional[VlanEntry] = None

    for line in output.splitlines():
        stripped = line.strip()

        # Some FastIron versions omit "System Name" from show version but
        # include the configured hostname in show running-config.
        if not data.hostname:
            hostname_match = _HOSTNAME_RE.match(stripped)
            if hostname_match:
                data.hostname = hostname_match.group(1).strip()

        vlan_match = _VLAN_HDR_RE.match(stripped)
        if vlan_match:
            current_vlan = VlanEntry(
                vlan_id=vlan_match.group(1),
                name=(vlan_match.group(2) or vlan_match.group(3) or "").strip(),
            )
            data.vlans.append(current_vlan)
            continue

        if current_vlan is None or not stripped:
            continue
        # FastIron records ports that carry only tagged traffic in the default VLAN.
        command = stripped.split(None, 1)[0].lower()
        if re.match(r"no\s+untagged\b", stripped, re.IGNORECASE):
            excluded.update(_parse_port_list(stripped))
            excluded.update(f"lg{i}" for i in _expand_lag_list(stripped))
        elif command == "tagged":
            current_vlan.tagged_ports.extend(_parse_port_list(stripped))
            current_vlan.tagged_lags.extend(_expand_lag_list(stripped))
        elif command == "untagged":
            current_vlan.untagged_ports.extend(_parse_port_list(stripped))
            current_vlan.untagged_lags.extend(_expand_lag_list(stripped))
        elif stripped == "!" or not line[0].isspace():
            current_vlan = None
    return excluded


def _parse_port_names(output: str, data: ParsedSwitchData) -> None:
    """Restore names that 'show interfaces brief' cuts to 15 characters."""
    names: dict[str, set[str]] = {}
    port = ""
    for line in output.splitlines():
        words = line.strip()
        if match := re.fullmatch(rf"interface\s+ethernet\s+({_PORT})", words, re.I):
            port = match[1]
        elif match := re.fullmatch(rf"port-name\s+(\S.*?)\s+ethernet\s+({_PORT})", words, re.I):
            names.setdefault(match[2], set()).add(match[1].strip('"'))      # inside a LAG
        elif port and (match := re.fullmatch(r"port-name\s+(\S.*)", words, re.I)):
            names.setdefault(port, set()).add(match[1].strip('"'))
        elif words == "!" or (words and not line[0].isspace()):
            port = ""
    for item in data.interfaces:
        full = names.get(item.port, set())
        # The live table decides whether a name exists. The configuration only completes it.
        if len(full) == 1 and item.description and (name := next(iter(full))).startswith(item.description):
            item.description = name


def _enrich_vlans(data: ParsedSwitchData, excluded: set[str]) -> None:
    """Apply VLAN configuration and reported PVIDs to ports and LAGs alike."""
    lag_members = {lag.lag_id: lag.members for lag in data.lags}
    for lag_id, members in lag_members.items():
        if f"lg{lag_id}" in excluded:
            excluded.update(members)

    def with_members(ports: list[str], lag_ids: list[str]) -> set[str]:
        result = set(ports)
        for lag_id in lag_ids:
            result.add(f"lg{lag_id}")
            result.update(lag_members.get(lag_id, []))
        return result

    labels: dict[str, str] = {}
    untagged: dict[str, str] = {}
    tagged: dict[str, list[str]] = {}
    for vlan in data.vlans:
        labels[vlan.vlan_id] = vlan.vlan_id + (f" ({vlan.name})" if vlan.name else "")
        for port in with_members(vlan.untagged_ports, vlan.untagged_lags):
            untagged.setdefault(port, vlan.vlan_id)
        for port in with_members(vlan.tagged_ports, vlan.tagged_lags):
            tagged.setdefault(port, []).append(vlan.vlan_id)

    def assign(port: str, entry: InterfaceEntry | LagEntry) -> None:
        tags = tagged.get(port, [])
        entry.tagged_vlans = ", ".join(labels[tag] for tag in tags)
        vid = untagged.get(port, "")
        # FastIron can omit the untagged VLAN even on a port carrying tags.
        # Use only this interface's reported PVID when the configuration allows it.
        if not vid and port not in excluded and re.fullmatch(r"[0-9]{1,4}", entry.pvid):
            number = int(entry.pvid)
            # FastIron also allows 4095 as a configured default VLAN.
            valid = 1 <= number <= 4094 or (number == 4095 and "4095" in labels)
            if valid and str(number) not in tags:
                vid = str(number)
        entry.untagged_vlan = labels.get(vid, vid)

    for intf in data.interfaces:
        assign(intf.port, intf)
    for lag in data.lags:
        assign(f"lg{lag.lag_id}", lag)


# ---------------------------------------------------------------------------
# LLDP, CDP and FDP neighbours
# ---------------------------------------------------------------------------

_NEIGHBOR_FIELD_RE = re.compile(r"^\s*([^:]+?)\s*:\s*(.*?)\s*$")


def _neighbor_key(label: str) -> Optional[str]:
    """Map FastIron LLDP labels (which vary by release) to our model."""
    key = re.sub(r"[^a-z0-9]+", " ", label.lower()).strip()
    if key in {"local port", "local interface", "local intf", "port"}:
        return "local_port"
    if key in {"neighbor", "neighbour"}:
        return "neighbor"
    if key == "system name":
        return "system_name"
    # An interface ID and a configurable description are distinct evidence.
    if key == "chassis id" or (key.startswith("chassis id ") and "(" in label):
        return "chassis_id"
    if key == "port description":
        return "port_description"
    if key.startswith("port id ") and "(" in label:
        return "port_id"
    if key in {"device id", "device identifier"}:
        return "device_id"
    if key in {
        "port id", "port identifier", "remote port",
        "remote interface", "interface",
    }:
        return "remote_port"
    if (
        key in {"management address", "management ip", "ip address", "ipv4 address", "address"}
        or key.startswith("management address ipv")
    ):
        return "management_ip"
    if key in {"system description", "platform", "device platform"}:
        return "platform"
    if key in {"system capabilities", "enabled capabilities", "capabilities", "capability"}:
        return "capabilities"
    return None


def _clean_neighbor_ip(value: str) -> str:
    # A subtype label, free text or a link-local address is not a unique
    # management identity. Never copy an arbitrary Address field into a poll.
    value = re.sub(r"^IPv[46]\s*:\s*", "", value, flags=re.I)
    try:
        address = ip_address(value)
    except ValueError:
        return ""
    if "%" in value or address.is_unspecified or address.is_multicast or address.is_loopback or address.is_link_local:
        return ""
    return str(address)


def _clean_neighbor_value(value: str) -> str:
    """Remove matching CLI quotes without altering punctuation inside values."""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        return value[1:-1]
    return value


def _unwrapped(output: str) -> Iterator[str]:
    """Older versions wrap long quoted text, with a backslash at the end of each line."""
    text = ""
    for line in output.splitlines():
        if text:
            if line[:1].isspace() and not re.match(r"\s*[+-]\s", line):
                line = text + line.strip()
            else:
                yield text
            text = ""
        # A value that ends here also has its closing quote. LLDP allows 255 characters.
        if re.search(r':\s*".*\\\s*$', line) and len(line) < 1024:
            text = line.rstrip()[:-1]
        else:
            yield line
    if text:
        yield text


def _parse_neighbors(output: str, protocol: str, data: ParsedSwitchData) -> None:
    """FastIron can list several Neighbor blocks under one Local port heading."""
    local_port = ""
    current: dict[str, str] = {}
    med_lines: list[str] = []
    in_med = announced = False

    def flush() -> None:
        nonlocal in_med, announced
        med = parse_med(med_lines) if med_lines and (current or announced) else {}
        med_lines.clear()
        in_med = announced = False
        if not current and not med:
            return
        typed = current.get("port_id", "")
        description = current.get("port_description", "")
        source = current.get("port_source", "")
        explicit = current.get("remote_port", "")
        # A MAC or local ID is not an interface name. Keep its descriptive
        # label visible without letting it establish a physical connection.
        if source == "Port ID (interface name)":
            remote, issue = typed, ""
        elif explicit:
            remote, source, issue = explicit, "Remote port", ""
        else:
            remote = description or typed
            issue = "Unverified port description" if description else ""
            if description and not typed:
                source = "Port description"
        if current.get("conflict"):
            remote = ""
            issue = "Conflicting neighbour report"
            warning = "show lldp neighbors detail had conflicting neighbour fields"
            if warning not in data.warnings:
                data.warnings.append(warning)
        data.neighbors.append(NeighborEntry(
            protocol=protocol,
            local_port=local_port,
            device_id=current.get("system_name") or current.get("device_id") or current.get("chassis_id", ""),
            management_ip=current.get("management_ip", ""),
            remote_port=remote,
            port_id=typed, port_source=source, port_description=description, issue=issue,
            platform=current.get("platform", ""),
            capabilities=current.get("capabilities", ""),
            **med,
        ))
        current.clear()

    for line in _unwrapped(output):
        # MED inventory and location subfields can also say "Address".
        # Only explicit LLDP headings may resume identity parsing.
        if re.match(r"^\s*[+-]\s*MED\b", line, re.I):
            in_med = True
        elif in_med and re.match(r"^\s*(?:[+-]|local (?:port|interface|intf)\s*:|neighbou?r\s*:|"
                                 r"chassis id\b|system name\s*:|device id\s*:)", line, re.I):
            in_med = False
            med_lines.append("----")
        if in_med:
            if local_port:
                med_lines.append(line)
            continue
        match = _NEIGHBOR_FIELD_RE.match(line)
        if not match:
            continue
        label, value = match.groups()
        key = _neighbor_key(label)
        value = _clean_neighbor_value(value)
        if value.lower() in {"not advertised", "none", "n/a"}:
            value = ""
        if key == "local_port":
            flush()
            local_port = value
        elif key == "neighbor":
            flush()
            announced = True
        elif local_port:
            # A repeated identity can start another neighbour without a heading.
            if key in {"chassis_id", "device_id", "system_name"} and key in current:
                flush()
            if key == "capabilities" and label.lower().startswith("enabled"):
                current[key] = value    # A host may support bridging without doing it.
                continue
            if not key or not value:
                continue
            if key == "management_ip":
                value = _clean_neighbor_ip(value)
                if not value or current.get("address_conflict"):
                    continue
                prior = current.get(key)
                if prior and prior != value:
                    if (":" in prior) == (":" in value):
                        current.pop(key)
                        current["address_conflict"] = current["conflict"] = "yes"
                        continue
                    if ":" in value:
                        continue  # Prefer the IPv4 address in a dual-stack report.
            if key in {"port_id", "remote_port"} and key in current and value != current[key]:
                current["conflict"] = "yes"
            if key not in current or key == "management_ip":
                current[key] = value
                if key == "port_id":
                    kind = re.sub(r"[^a-z0-9]+", " ", label.lower()).strip()
                    current["port_source"] = ("Port ID (interface name)" if kind == "port id interface name"
                                              else "Port ID (MAC address)" if kind == "port id mac address"
                                              else "Other port ID")
    flush()


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def parse(raw) -> ParsedSwitchData:
    """Parse a RawSwitchData object into structured ParsedSwitchData."""
    data = ParsedSwitchData(host=raw.host)
    _parse_version(complete_table(raw.version_output), data)
    _parse_interfaces(complete_table(raw.interfaces_output), data)
    _parse_mac_table(complete_table(raw.mac_table_output), data)
    _parse_lag_output(complete_table(getattr(raw, "lag_output", "")), data)
    config = complete_table(raw.running_config_output)
    _parse_lag_config(config, data)
    _parse_lag_interfaces(complete_table(raw.interfaces_output), data)
    excluded = _parse_running_config(config, data)
    _parse_port_names(config, data)
    _parse_neighbors(complete_table(getattr(raw, "lldp_neighbors_output", "")), "LLDP", data)
    # The historical attribute stores FastIron's mixed table, not a Cisco read.
    # The polling layer reports refused commands and stopped pages separately.
    if hasattr(raw, "cdp_neighbors_output"):
        detail = raw.cdp_neighbors_output
        if not paged(detail) and (len(detail.splitlines()) > 6 or not read_refusal(detail)):
            parse_fdp(detail, data)
    # A discarded page may have contained an exclusion or a tagged PVID.
    # Retain the observed PVID, but do not infer untagged membership from it.
    if config == raw.running_config_output:
        _enrich_vlans(data, excluded)
    data.raw_outputs = {
        "show version": raw.version_output,
        "show interfaces brief": raw.interfaces_output,
        "show mac-address": raw.mac_table_output,
        "show lag": getattr(raw, "lag_output", ""),
        "show lldp neighbors detail": getattr(raw, "lldp_neighbors_output", ""),
        "show fdp neighbors detail": getattr(raw, "cdp_neighbors_output", ""),
        "show running-config": raw.running_config_output,
    }
    return data
