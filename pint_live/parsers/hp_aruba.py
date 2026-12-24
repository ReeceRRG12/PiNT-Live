"""Parsers for HP/Aruba ProCurve (ArubaOS-Switch / ProVision) CLI output."""

import re
from typing import Optional

from pint_live.models import InterfaceEntry, LagEntry, MacEntry, VlanEntry, ParsedSwitchData
from pint_live.parsers.common import unread_macs


# ---------------------------------------------------------------------------
# System info  (show system)
# ---------------------------------------------------------------------------
#
# System Name        : MySwitch
# Software revision  : WB.16.10.0012
# Chassis            : HP J9727A 2920-48G-PoE+ Switch

def _parse_system(output: str, data: ParsedSwitchData) -> None:
    for line in output.splitlines():
        if "System Name" in line and ":" in line:
            data.hostname = line.split(":", 1)[1].strip()
        elif "Software revision" in line and ":" in line:
            data.firmware = line.split(":", 1)[1].strip()
        elif "Chassis" in line and ":" in line:
            # e.g. "HP J9727A 2920-48G-PoE+ Switch"
            chassis = line.split(":", 1)[1].strip()
            # Try to pull model number out (e.g. "J9727A 2920-48G-PoE+")
            m = re.search(r"(J\d+\S*\s+\S+)", chassis, re.IGNORECASE)
            data.model = m.group(1) if m else chassis


# ---------------------------------------------------------------------------
# Interfaces  (show interfaces brief)
# ---------------------------------------------------------------------------
#
# HP ProCurve ArubaOS-Switch output:
#
#  Status and Counters - Port Status
#
#                           | Intrusion                           MDI  Flow Bcast
#   Port         Type       | Alert     Enabled Status Mode       Mode Ctrl Limit
#   ------------ ---------- + --------- ------- ------ ---------- ---- ---- -----
#   1            100/1000T  | No        Yes     Up     1000FDx    MDIX off  0
#   A8*          SFP+SR     | No        Yes     Up     10GigFD    NA   off  0
#   E3                      | No        Yes     Down   .               off  0
#   1/28-Trk1    SFP+SR     | No        Yes     Up     10GigFD    NA   off  0
#
# An asterisk marks a value set by RADIUS. An empty transceiver slot has no
# type, and its mode is a dot or blank. Members of a trunk carry its name, which
# add_trunks() takes off again.

_INTF_RE = re.compile(
    r"^\s*(?P<port>\S+?)\*?\s+"
    r"(?:(?P<type>\S+)\s+)?\|\s+"
    r"(?P<intrusion>\S+)\s+"
    r"(?P<enabled>\S+)\s+"
    r"(?P<link>Up|Down)"
    r"(?:\s+(?P<mode>\d\S*|Auto\S*))?",
    re.IGNORECASE,
)


def _parse_interfaces(output: str, data: ParsedSwitchData) -> None:
    for line in output.splitlines():
        m = _INTF_RE.match(line)
        if not m:
            continue
        enabled = m.group("enabled").lower()
        link_raw = m.group("link").capitalize()
        # If admin-disabled, override link state
        link = "Disabled" if enabled == "no" else link_raw
        speed, duplex = _split_mode(m.group("mode") or "")
        data.interfaces.append(InterfaceEntry(
            port=m.group("port"),
            link=link,
            state="Connected" if link == "Up" else link,
            duplex=duplex,
            speed=speed,
            tag="",
            pvid="",
            description="",
        ))


def _split_mode(mode: str) -> tuple[str, str]:
    """Parse '1000FDx' → ('1G', 'Full'), '100HDx' → ('100M', 'Half'), '10GigFD' → ('10G', 'Full')."""
    m = re.match(r"(\d+)(Gig)?(FD|HD)", mode, re.IGNORECASE)
    if not m:
        return mode, ""
    speed_mbps = int(m.group(1)) * (1000 if m.group(2) else 1)
    duplex = "Full" if m.group(3).upper() == "FD" else "Half"
    if speed_mbps >= 1000:
        speed = f"{speed_mbps / 1000:g}G"  # keeps 2.5G distinct from 2G
    else:
        speed = f"{speed_mbps}M"
    return speed, duplex


# ---------------------------------------------------------------------------
# MAC address table  (show mac-address)
# ---------------------------------------------------------------------------
#
#  Status and Counters - Port Address Table
#
#   MAC Address    Located on Port
#   -------------  ---------------
#   001122-334455  1
#   aabbcc-112233  2
#
# Note: HP uses dashes not dots in MAC. Some models add a VLAN column.

_MAC_RE = re.compile(
    r"^\s*(?P<mac>[0-9a-f]{6}-[0-9a-f]{6})\s+(?P<port>\S+)(?:\s+(?P<vlan>\d+)\s*$)?",
    re.IGNORECASE,
)


def _normalise_mac(mac: str) -> str:
    """Convert HP 'aabbcc-112233' to standard 'AA:BB:CC:11:22:33' dotted format."""
    raw = mac.replace("-", "")
    return ".".join(raw[i:i+4] for i in range(0, 12, 4)).upper()


def _parse_mac_table(output: str, data: ParsedSwitchData) -> None:
    skipped = []
    for line in output.splitlines():
        m = _MAC_RE.match(line)
        if not m:
            skipped.append(line)
            continue
        data.mac_table.append(MacEntry(
            mac=_normalise_mac(m.group("mac")),
            port=m.group("port"),
            vlan=m.group("vlan") or "",
            entry_type="Dynamic",
        ))
    data.warnings += unread_macs("show mac-address", skipped)


# ---------------------------------------------------------------------------
# Running config — VLAN blocks + port assignments
# ---------------------------------------------------------------------------
#
# vlan 1
#    name "DEFAULT_VLAN"
#    untagged 1-24
#    tagged 25-28
#    exit
#
# vlan 10
#    name "USERS"
#    untagged 1-20
#    tagged 25-28
#    exit

_VLAN_HDR_RE  = re.compile(r"^vlan\s+(\d+)", re.IGNORECASE)
_VLAN_NAME_RE = re.compile(r'^\s+name\s+"?([^"]+)"?', re.IGNORECASE)
_UNTAGGED_RE  = re.compile(r"^\s+untagged\s+(.+)", re.IGNORECASE)
_TAGGED_RE    = re.compile(r"^\s+tagged\s+(.+)", re.IGNORECASE)
_PORT_NAME_RE = re.compile(r"^\s+name\s+(\S+)\s+\"(.+)\"", re.IGNORECASE)


_PORT_ID_RE = re.compile(r"^(.*?)(\d+)$")


def _expand_hp_port_range(range_str: str) -> list[str]:
    """Expand '1-24,26', 'A1-A4' or stacked '1/1-1/24' into individual port IDs."""
    ports = []
    for part in range_str.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            lo, hi = part.split("-", 1)
            lo_m, hi_m = _PORT_ID_RE.match(lo), _PORT_ID_RE.match(hi)
            # Only expand within one stack member, module or trunk group. The
            # ports between different prefixes are unknown, so keep the ends.
            if lo_m and hi_m and lo_m.group(1) == hi_m.group(1):
                ports.extend(
                    f"{lo_m.group(1)}{p}"
                    for p in range(int(lo_m.group(2)), int(hi_m.group(2)) + 1)
                )
            else:
                ports.extend([lo, hi])
        else:
            ports.append(part)
    return ports


def _parse_running_config(output: str, data: ParsedSwitchData) -> None:
    current_vlan: Optional[VlanEntry] = None

    for line in output.splitlines():
        stripped = line.strip()

        vh = _VLAN_HDR_RE.match(stripped)
        if vh:
            current_vlan = VlanEntry(vlan_id=vh.group(1), name="")
            data.vlans.append(current_vlan)
            continue

        if stripped.lower() == "exit":
            current_vlan = None
            continue

        if current_vlan is None:
            continue

        nm = _VLAN_NAME_RE.match(line)
        if nm:
            current_vlan.name = nm.group(1).strip()
            continue

        um = _UNTAGGED_RE.match(line)
        if um:
            current_vlan.untagged_ports.extend(_expand_hp_port_range(um.group(1)))
            continue

        tm = _TAGGED_RE.match(line)
        if tm:
            current_vlan.tagged_ports.extend(_expand_hp_port_range(tm.group(1)))


# ---------------------------------------------------------------------------
# Trunks, HP's name for LAGs
# ---------------------------------------------------------------------------
#
# trunk 1/28,3/28 trk1 lacp

_MEMBER_RE = re.compile(r"^(?P<port>\S+)-(?P<trunk>Trk(?P<id>\d+))$", re.IGNORECASE)
_TRUNK_RE  = re.compile(r"^trunk\s+(?P<ports>\S+)\s+trk(?P<id>\d+)(?:\s+(?P<mode>\S+))?", re.IGNORECASE)


def add_trunks(data: ParsedSwitchData) -> None:
    """List each trunk as a LAG and give its members their own port names.

    MACs and VLANs belong to the trunk, so a member called '1/28-Trk1' matched neither.
    Polls saved before v1.0.0 still have those names and pass through here too.
    """
    trunks = {lag.lag_id: lag for lag in data.lags}
    members = [(intf, match) for intf in data.interfaces if (match := _MEMBER_RE.match(intf.port))]
    for intf, member in members:
        trunk = trunks.get(member.group("id"))
        if trunk is None:
            trunk = trunks[member.group("id")] = LagEntry(member.group("id"), deployed=True)
            data.lags.append(trunk)
        trunk.interface = trunk.interface or member.group("trunk")
        intf.port = member.group("port")
        if intf.port not in trunk.members:
            trunk.members.append(intf.port)
        trunk.member_states[intf.port] = intf.link
    if members:
        _enrich_interfaces(data)


def _parse_trunk_config(output: str, data: ParsedSwitchData) -> None:
    """Read each trunk's mode, and any trunk whose ports are not listed as members."""
    for line in output.splitlines():
        m = _TRUNK_RE.match(line.strip())
        if m:
            data.lags.append(LagEntry(
                m.group("id"), mode=(m.group("mode") or "").upper(), deployed=True,
                interface=f"Trk{m.group('id')}", members=_expand_hp_port_range(m.group("ports")),
            ))


def _enrich_interfaces(data: ParsedSwitchData) -> None:
    """Give ports and trunks their VLANs. A trunk's VLANs apply to its members too."""
    # HP writes both 'trk1' and 'Trk1', so names are compared without their case.
    port_vlans: dict[str, list[tuple[str, bool]]] = {}
    for vlan in data.vlans:
        label = f"{vlan.vlan_id}" + (f" ({vlan.name})" if vlan.name else "")
        for port in vlan.untagged_ports:
            port_vlans.setdefault(port.casefold(), []).append((label, False))
        for port in vlan.tagged_ports:
            port_vlans.setdefault(port.casefold(), []).append((label, True))

    trunk_of = {port: lag.interface for lag in data.lags for port in lag.members}
    for item, name in [
        *((intf, trunk_of.get(intf.port, intf.port)) for intf in data.interfaces),
        *((lag, lag.interface) for lag in data.lags),
    ]:
        entries = port_vlans.get(name.casefold(), [])
        access = [label for label, tagged in entries if not tagged]
        item.untagged_vlan = access[0] if access else ""
        item.tagged_vlans  = ", ".join(label for label, tagged in entries if tagged)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def parse(raw) -> ParsedSwitchData:
    """Parse an HP/Aruba RawSwitchData into structured ParsedSwitchData."""
    data = ParsedSwitchData(host=raw.host)
    _parse_system(raw.system_output, data)
    _parse_interfaces(raw.interfaces_output, data)
    _parse_mac_table(raw.mac_table_output, data)
    _parse_running_config(raw.running_config_output, data)
    _parse_trunk_config(raw.running_config_output, data)
    _enrich_interfaces(data)
    add_trunks(data)
    data.raw_outputs = {
        "show system": raw.system_output,
        "show interfaces brief": raw.interfaces_output,
        "show mac-address": raw.mac_table_output,
        "show running-config": raw.running_config_output,
    }
    return data
