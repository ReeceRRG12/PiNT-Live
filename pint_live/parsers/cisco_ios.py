"""Parsers for Cisco IOS / IOS-XE CLI output."""

import re
from typing import Optional

from pint_live.models import InterfaceEntry, MacEntry, VlanEntry, ParsedSwitchData
from pint_live.parsers.common import complete_table, unread_macs


# ---------------------------------------------------------------------------
# Version / hostname
# ---------------------------------------------------------------------------
#
# show version output includes:
#   hostname uptime is 2 weeks ...
#   Cisco IOS Software ... Version 15.2(7)E4 ...
#   cisco WS-C2960X-48FPS-L (PowerPC) ...

def _parse_version(output: str, data: ParsedSwitchData) -> None:
    for line in output.splitlines():
        # First non-blank line is typically: "<hostname> uptime is ..."
        if not data.hostname and "uptime is" in line.lower():
            data.hostname = line.split()[0].strip()
        if not data.model:
            # Hardware lines put the processor/revision in parentheses after
            # the model. Software banners such as "Cisco IOS Software" do not.
            m = re.match(r"^\s*cisco\s+(\S+)\s+\(", line, re.IGNORECASE)
            if m:
                data.model = m.group(1)
        if not data.firmware:
            m = re.search(r"Version\s+([\w().]+(?::\d{6})?)", line)
            if m:
                data.firmware = m.group(1)
    if not data.model and (m := re.search(r"(?im)^[ \t]*Model Number[ \t]*:[ \t]*([\w.+-]+)[ \t]*\r?$", output)):
        data.model = m[1]


# ---------------------------------------------------------------------------
# Interfaces  (show interfaces status)
# ---------------------------------------------------------------------------
#
# Port      Name               Status       Vlan       Duplex  Speed Type
# Gi1/0/1   UPLINK-SW2         connected    trunk        full   1000 10/100/1000BaseTX
# Gi1/0/2                      notconnect   1            auto   auto 10/100/1000BaseTX
# Gi1/0/3   SERVER             connected    20           full    100 10/100/1000BaseTX
# Te1/0/1                      connected    trunk        full  10000 SFP-10GBase-SR

# Keep the switch's operating state distinct from the link category used for
# counts and filters. A monitoring port can have a link without forwarding.
_STATUS_MAP = {
    "connected":    ("Up", "Connected"),
    "notconnect":   ("Down", "Down"),
    "disabled":     ("Disabled", "Disabled"),
    "err-disabled": ("Disabled", "Disabled"),
    "inactive":     ("Down", "Down"),
    "monitoring":   ("Up", "Monitoring"),
    "suspended":    ("Down", "Suspended"),
}

# IOS truncates names to the 18-character column, so a full one is followed by
# a single space. The name is matched greedily so that the last status word on
# the line is the real one, even when the name itself contains "disabled" etc.
_INTF_RE = re.compile(
    r"^(?P<port>\S+)\s+"
    r"(?:(?P<name>\S.*)\s+)?"
    rf"(?P<status>{'|'.join(_STATUS_MAP)})(?::(?:\s+TDR?)?)?\s+"
    r"(?P<vlan>pvlan\s+prom|\S+)\s+"
    r"(?P<duplex>\S+)\s+"
    r"(?P<speed>\S+)",
    re.IGNORECASE,
)


def _parse_interfaces(output: str, data: ParsedSwitchData) -> None:
    incomplete = False
    for line in output.splitlines():
        if fc := re.fullmatch(r"(fc\d+/\d+)\s+is\s+(up|down)(?:\s+(?:Port mode is \w+|\([^()]+\)))?", line.strip(), re.I):
            state = fc[2].capitalize()
            data.interfaces.append(InterfaceEntry(fc[1], state, state, "", "", "", ""))
            continue
        m = _INTF_RE.match(line.strip())
        if not m:
            if not incomplete and re.match(r"^\s*[A-Za-z-]+\d+(?:/\d+)*(?:\s|$)", line, re.I):
                data.warnings.append("show interfaces status had an unreadable port row")
                incomplete = True
            continue
        link, state = _STATUS_MAP[m.group("status").lower()]
        vlan = m.group("vlan")  # may be a number or "trunk"
        data.interfaces.append(InterfaceEntry(
            port=m.group("port"),
            link=link,
            state=state,
            duplex=m.group("duplex").capitalize(),
            speed=m.group("speed"),
            tag="Yes" if vlan.lower() == "trunk" else "No",
            pvid="" if vlan.lower() == "trunk" else vlan,
            description=(m.group("name") or "").strip(),
        ))


# ---------------------------------------------------------------------------
# MAC address table  (show mac address-table)
# ---------------------------------------------------------------------------
#
# The columns depend on the model. Most fixed switches print:
#
# Vlan    Mac Address       Type        Ports
# ----    -----------       --------    -----
#  All    0100.0ccc.cccc    STATIC      CPU
#   20    aabb.cc11.2233    DYNAMIC     Gi1/0/3
#
# Catalyst 6500, which repeats the table for each forwarding engine:
#
#      vlan   mac address    type   learn    age                 ports
# *      20 aabb.cc11.2233  dynamic  Yes        5     Po1
#    R   20 0011.2233.4455   static   No       -      Router
#
# Catalyst 4500:
#
#  vlan     mac address     type        protocols               port
#   20      aabb.cc11.2233   dynamic ip,ipx,assigned,other Port-channel1
#
# Older models:
#
# Destination Address  Address Type  VLAN  Destination Port
# aabb.cc11.2233       Dynamic         20  FastEthernet0/3

_MAC_RE = re.compile(r"(?<!\S)[0-9a-f]{4}\.[0-9a-f]{4}\.[0-9a-f]{4}(?!\S)", re.IGNORECASE)
_MAC_PORT_RE = re.compile(r"(?!ipv)[a-z][\w-]*\d[\d/.]*", re.IGNORECASE)     # ipv6 is a protocol
# Shown in place of a port: the switch's own addresses, and blocked ones.
_NOT_PORTS = {"cpu", "router", "route", "switch", "drop"}


def _mac_lines(output: str):
    """A long list of ports can continue on indented lines with no MAC column."""
    current = ""
    for line in output.splitlines():
        if current and re.match(r"^[ \t]{4,}\S", line):
            words = line.replace(",", " ").split()
            if words and all(_MAC_PORT_RE.fullmatch(word) for word in words):
                current += " " + line.strip()
                continue
        if current:
            yield current
        current = line if _MAC_RE.search(line) else ""
    if current:
        yield current


def _parse_mac_table(output: str, data: ParsedSwitchData) -> None:
    seen: set[tuple[str, str, str]] = set()
    unread = []
    for line in _mac_lines(output):
        found = _MAC_RE.search(line)
        if not found:
            continue
        mac = found.group().upper()
        if int(mac[1], 16) & 1:
            continue    # multicast or broadcast, so where to send it rather than a device
        before = line[:found.start()].split()
        entry_type, *rest = line[found.end():].replace(",", " ").split() or [""]
        ports = [_normalize_port(word) for word in rest if _MAC_PORT_RE.fullmatch(word)]
        if not ports and _NOT_PORTS.isdisjoint(word.lower() for word in rest):
            unread.append(line)
        # The VLAN is just before the MAC, or after the type on older models.
        vlan = next((word for word in (before[-1:] or rest) if word.isdigit()), "")
        for port in ports:
            if (mac, vlan, port) in seen:
                continue
            seen.add((mac, vlan, port))
            data.mac_table.append(MacEntry(
                mac=mac, port=port, vlan=vlan, entry_type=entry_type.capitalize(),
            ))
    data.warnings += unread_macs("show mac address-table", unread)


# ---------------------------------------------------------------------------
# VLAN names  (show vlan brief)
# ---------------------------------------------------------------------------
#
# VLAN Name                             Status    Ports
# ---- -------------------------------- --------- -------------------------------
# 1    default                          active    Gi1/0/2, Gi1/0/3
# 20   SERVERS                          active
# 30   VLAN0030                         active
# 1002 fddi-default                     act/unsup

# Matched greedily, so that a name containing "active" is still read in full.
_VLAN_BRIEF_RE = re.compile(
    r"^(\d+)\s+(\S.*)\s+(?:active|suspended|(?:act|sus)/\S+)(?:\s|$)", re.IGNORECASE,
)


def _parse_vlans(output: str, data: ParsedSwitchData) -> None:
    """Read every VLAN's name, including those the configuration leaves out.

    A VTP server or client keeps its VLANs in a separate file, so none of them
    appear in ``show running-config``.
    """
    for line in output.splitlines():
        m = _VLAN_BRIEF_RE.match(line)
        if not m or 1002 <= int(m.group(1)) <= 1005:
            continue    # 1002 to 1005 are always present and cannot carry traffic
        vlan_id, name = m.group(1), m.group(2).strip()
        # IOS invents this name for an unnamed VLAN and omits it from the configuration.
        unnamed = name == f"VLAN{int(vlan_id):04d}"
        data.vlans.append(VlanEntry(vlan_id=vlan_id, name="" if unnamed else name))


# ---------------------------------------------------------------------------
# Running config — VLAN names + interface VLAN assignments
# ---------------------------------------------------------------------------
#
# vlan 10
#  name USERS
# !
# interface GigabitEthernet1/0/1
#  description UPLINK
#  switchport trunk native vlan 1
#  switchport trunk allowed vlan 1,10,20
#  switchport mode trunk
# !
# interface GigabitEthernet1/0/3
#  description SERVER
#  switchport access vlan 20
#  switchport mode access
# !

_VLAN_ID_RE   = re.compile(r"^vlan\s+(\d[\d,\s-]*)$", re.IGNORECASE)
_VLAN_NAME_RE = re.compile(r"^\s+name\s+(.+)$", re.IGNORECASE)
_INTF_HDR_RE  = re.compile(r"^interface\s+(\S+)", re.IGNORECASE)
_ACCESS_RE    = re.compile(r"switchport\s+access\s+vlan\s+(\d+)", re.IGNORECASE)
_VOICE_RE     = re.compile(r"(no\s+)?switchport\s+voice\s+vlan(?:\s+(.+))?", re.IGNORECASE)
_NATIVE_RE    = re.compile(r"switchport\s+trunk\s+native\s+vlan\s+(\d+)", re.IGNORECASE)
_ALLOWED_RE   = re.compile(
    r"^(no\s+)?switchport\s+trunk\s+allowed\s+vlan(?:\s+(.+))?$", re.IGNORECASE,
)
_DESC_RE      = re.compile(r"^\s+description\s+(.+)$", re.IGNORECASE)
_ALL_VLANS    = frozenset(range(1, 4095))


def _expand_cisco_vlan_list(vlan_str: str) -> set[int]:
    """Expand '1,10,20-25,30' into individual VLAN IDs."""
    result = set()
    for part in vlan_str.split(","):
        match = re.fullmatch(r"(\d+)(?:-(\d+))?", part.strip())
        if not match:
            raise ValueError("Invalid VLAN list")
        lo = int(match.group(1))
        hi = int(match.group(2) or lo)
        if not 1 <= lo <= hi <= 4094:
            raise ValueError("VLAN IDs must be between 1 and 4094")
        result.update(range(lo, hi + 1))
    return result


def _apply_allowed_vlans(current: set[int] | frozenset[int] | None, expression: str) -> set[int]:
    """Apply an IOS allowed-VLAN command to the preceding list, in order."""
    expression = expression.strip().lower()
    if expression == "all":
        return set(_ALL_VLANS)
    if expression == "none":
        return set()
    parts = expression.split(maxsplit=1)
    operation = parts[0] if parts else ""
    if operation in {"add", "remove", "except"}:
        vlans = _expand_cisco_vlan_list(parts[1] if len(parts) > 1 else "")
        if operation == "except":
            return set(_ALL_VLANS - vlans)
        if current is None:
            raise ValueError("Cannot change an unknown allowed VLAN list")
        return set(current) | vlans if operation == "add" else set(current) - vlans
    return _expand_cisco_vlan_list(expression)


def _normalize_port(name: str) -> str:
    """Abbreviate interface name to match show interfaces status output (e.g. Gi1/0/1)."""
    abbrevs = [
        ("GigabitEthernet", "Gi"),
        ("TenGigabitEthernet", "Te"),
        ("FastEthernet", "Fa"),
        ("TwentyFiveGigE", "Twe"),
        ("FortyGigabitEthernet", "Fo"),
        ("FiftyGigE", "Fif"),
        ("HundredGigE", "Hu"),
        ("FourHundredGigE", "Fou"),
        ("TwoGigabitEthernet", "Tw"),
        ("FiveGigabitEthernet", "Fi"),
        ("AppGigabitEthernet", "Ap"),
        ("Port-channel", "Po"),
    ]
    for full, short in abbrevs:
        if name.lower().startswith(full.lower()):
            return short + name[len(full):]
    return name


def _voice_vlan(command: str, vlans: dict[str, VlanEntry]) -> Optional[str]:
    """Return an IOS VLAN ID or signalling mode. None means the value is uncertain."""
    value = command.casefold()
    if value in {"dot1p", "none", "untagged"}:
        return value
    if re.fullmatch(r"[0-9]{1,4}", value) and 1 <= int(value) <= 4094:
        return str(int(value))
    words = command.split(maxsplit=1)
    if len(words) == 2 and words[0].casefold() == "name":
        # show vlan brief's generated name is hidden from display, but is still a valid reference.
        matches = [vid for vid, vlan in vlans.items()
                   if (vlan.name or f"VLAN{int(vid):04d}") == words[1] and 1 <= int(vid) <= 4094]
        if len(matches) == 1:
            return matches[0]
    return None


def privilege_level(data: ParsedSwitchData) -> Optional[int]:
    """An absent, refused or ambiguous reply cannot establish full access."""
    reply = data.raw_outputs.get("show privilege", "")
    match = re.fullmatch(r"Current[ \t]+privilege[ \t]+level[ \t]+is[ \t]+([0-9]|1[0-5])",
                         reply.strip(), re.IGNORECASE)
    return int(match[1]) if match else None


def _parse_running_config(output: str, data: ParsedSwitchData, *, allow_defaults: bool) -> None:
    # First pass: add any VLANs and names that ``show vlan brief`` did not supply
    vlan_map = {vlan.vlan_id: vlan for vlan in data.vlans}
    current_vlan: Optional[VlanEntry] = None
    for line in output.splitlines():
        stripped = line.strip()
        vm = _VLAN_ID_RE.match(stripped)
        if vm:
            current_vlan = None
            try:
                vlan_ids = sorted(_expand_cisco_vlan_list(vm.group(1)))
            except ValueError:
                continue
            for vlan_id in map(str, vlan_ids):
                vlan_map.setdefault(vlan_id, VlanEntry(vlan_id=vlan_id, name=""))
            # Unnamed VLANs can share a line, such as "vlan 20,30-40".
            if len(vlan_ids) == 1:
                current_vlan = vlan_map[str(vlan_ids[0])]
            continue
        if stripped == "!" or (stripped and not line.startswith(" ")):
            current_vlan = None
            continue
        if current_vlan:
            nm = _VLAN_NAME_RE.match(line)
            if nm:
                current_vlan.name = nm.group(1).strip()

    data.vlans = list(vlan_map.values())

    # Second pass: collect per-interface VLAN assignments and descriptions
    # Build a lookup of VLAN settings and descriptions by normalised port name.
    intf_config: dict[str, dict] = {}
    current_intf: Optional[str] = None
    for line in output.splitlines():
        stripped = line.strip()
        im = _INTF_HDR_RE.match(stripped)
        if im:
            current_intf = _normalize_port(im.group(1))
            intf_config[current_intf] = {}
            continue
        if stripped == "!" or (stripped and not line.startswith(" ")):
            current_intf = None
            continue
        if current_intf is None:
            continue
        if re.match(r"channel-group\s+\d+\b", stripped, re.I):
            intf_config[current_intf]["member"] = True
        if re.fullmatch(r"switchport\s+mode\s+trunk", stripped, re.I):
            intf_config[current_intf]["trunk"] = True
        am = _ACCESS_RE.search(stripped)
        if am:
            intf_config[current_intf]["access"] = am.group(1)
        voice = _VOICE_RE.fullmatch(stripped)
        if voice:
            intf_config[current_intf]["voice"] = (
                "" if voice.group(1) else _voice_vlan(voice.group(2) or "", vlan_map)
            )
        nm = _NATIVE_RE.fullmatch(stripped)
        if nm:
            intf_config[current_intf]["native"] = nm.group(1)
        alm = _ALLOWED_RE.search(stripped)
        if alm:
            # channel-group may occur later. Defer modifiers until membership is known.
            intf_config[current_intf].setdefault("allowed_commands", []).append(alm.groups())
        dm = _DESC_RE.match(line)
        if dm:
            intf_config[current_intf]["description"] = dm.group(1).strip()

    # Enrich interfaces
    def vlan_label(vid: str) -> str:
        entry = vlan_map.get(vid)
        return f"{vid} ({entry.name})" if entry and entry.name else vid

    for intf in data.interfaces:
        cfg = intf_config.get(intf.port, {})
        # The status table truncates names to 18 characters, so prefer the
        # full description from the running config when there is one.
        if cfg.get("description"):
            intf.description = cfg["description"]
        # Some models list a trunk that is down under its access VLAN.
        if cfg.get("trunk") and intf.link != "Up" and intf.pvid.isdecimal():
            intf.tag, intf.pvid = "Yes", ""
        # An unfinished trunk can end halfway through a VLAN number or before
        # a later "allowed vlan add". Use only complete interface blocks.
        if intf.tag == "Yes" and intf.port == current_intf:
            continue
        default_list = _ALL_VLANS if allow_defaults and not cfg.get("member") else None
        for negate, expression in cfg.get("allowed_commands", ()):
            if negate and expression is None:
                cfg["allowed"] = set(_ALL_VLANS)
            elif not negate and expression:
                try:
                    cfg["allowed"] = _apply_allowed_vlans(cfg.get("allowed", default_list), expression)
                except ValueError:
                    # A damaged modifier cannot establish a default allowed list.
                    cfg["allowed_unreadable"] = True
        # IOS omits default trunk settings from a complete configuration.
        # A member may inherit Po settings. Do not replace those with trunk defaults.
        if allow_defaults and intf.tag == "Yes" and intf.port in intf_config and not cfg.get("member"):
            cfg.setdefault("native", "1")
            if not cfg.get("allowed_unreadable"):
                cfg.setdefault("allowed", set(_ALL_VLANS))
        # Access and trunk settings can coexist in the saved configuration.
        # Use the observed port mode so an inactive access setting cannot
        # override a trunk's native VLAN, or vice versa. The status table also
        # supplies access VLANs omitted from running-config (including defaults).
        if intf.tag == "Yes":
            if "native" in cfg:
                intf.untagged_vlan = vlan_label(cfg["native"])
        elif intf.pvid.isdecimal() and 1 <= int(intf.pvid) <= 4094:
            intf.untagged_vlan = vlan_label(intf.pvid)
            # The voice setting belongs to an access port. A cut can leave
            # a plausible but incomplete number on the last line.
            if intf.port in intf_config and intf.port != current_intf:
                voice = cfg.get("voice", "" if allow_defaults else None)
                intf.voice_vlan = vlan_label(voice) if voice else voice
        if intf.tag == "Yes" and "allowed" in cfg:
            allowed = cfg["allowed"]
            if allowed == _ALL_VLANS:
                intf.tagged_vlans = "All (1-4094)"
            elif not allowed:
                intf.tagged_vlans = "None"
            elif len(allowed) > len(_ALL_VLANS) // 2:
                intf.tagged_vlans = "All except " + ", ".join(
                    vlan_label(str(v)) for v in sorted(_ALL_VLANS - allowed)
                )
            else:
                intf.tagged_vlans = ", ".join(vlan_label(str(v)) for v in sorted(allowed))


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def parse(raw) -> ParsedSwitchData:
    """Parse a Cisco IOS RawSwitchData into structured ParsedSwitchData."""
    data = ParsedSwitchData(host=raw.host)
    _parse_version(complete_table(raw.version_output), data)
    _parse_interfaces(complete_table(raw.interfaces_output), data)
    _parse_mac_table(complete_table(raw.mac_table_output), data)
    _parse_vlans(complete_table(getattr(raw, "vlans_output", "")), data)
    data.raw_outputs = {
        "show version": raw.version_output,
        "show interfaces status": raw.interfaces_output,
        "show mac address-table": raw.mac_table_output,
        "show vlan brief": getattr(raw, "vlans_output", ""),
        "show privilege": getattr(raw, "privilege_output", ""),
        "show running-config": raw.running_config_output,
    }
    level = privilege_level(data)
    if level != 15:
        reason = "privilege level unknown" if level is None else f"privilege level {level}"
        data.warnings.append(f"show running-config may hide settings ({reason})")
    _parse_running_config(complete_table(raw.running_config_output), data, allow_defaults=level == 15)
    return data
