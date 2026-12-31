"""Compare two polls and report what changed on each switch and port.

Missing evidence is never reported as a change. A switch that was not polled is
Unknown, and a blank detail counts only if the switch answered the command that
supplies it.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from pint_live.av.topology import port_key
from pint_live.models import InterfaceEntry, LagEntry, ParsedSwitchData, Poll, UnpolledSwitch, is_port_channel
from pint_live.parsers.hp_aruba import firmware_revision
from pint_live.port_rows import UP, link_state, vlan_labels


COMPARED    = "Compared"
UNKNOWN     = "Unknown"
ONLY_BEFORE = "Only polled before"   # not "removed": the later poll never asked
ONLY_AFTER  = "Only polled after"

NOTHING = "—"

_CONFIG = "show running-config"
_VLANS = "show vlan brief"           # Cisco only
_MACS = "show mac"                   # each vendor's MAC command starts with this
# FastIron lists CDP neighbours with its own protocol's. Versions before 1.0.0
# asked it for them with Cisco's command, which it refused.
_CDP = ("show cdp neighbors detail", "show fdp neighbors detail")
_NEIGHBOUR_COMMANDS = {
    "LLDP": ("show lldp neighbors detail", "show lldp info remote-device"),
    "CDP": _CDP, "CDP/FDP": _CDP, "FDP": _CDP,
}
_BUNDLES = "show etherchannel summary"
_AV_INVENTORY = (_BUNDLES, "show lldp", "show cdp")


@dataclass
class Change:
    """One detail of a port that differs between the polls."""
    kind: str
    before: str
    after: str


@dataclass
class PortChange:
    """A port that differs, with its MAC differences kept apart from the rest."""
    port: str
    description: str = ""
    changes: list[Change] = field(default_factory=list)
    macs_gone: list[str] = field(default_factory=list)
    macs_new: list[str] = field(default_factory=list)
    is_lag: bool = False

    def add(self, kind: str, before: str, after: str) -> None:
        self.changes.append(Change(kind, before or NOTHING, after or NOTHING))


@dataclass
class SwitchComparison:
    name: str
    host: str
    status: str = COMPARED
    notes: list[str] = field(default_factory=list)
    changed: list[PortChange] = field(default_factory=list)
    # MAC tables age out, so these say little on their own and are listed apart.
    mac_only: list[PortChange] = field(default_factory=list)
    port_count: int = 0


@dataclass
class Comparison:
    before: Poll
    after: Poll
    switches: list[SwitchComparison]


def compare_polls(one: Poll, other: Poll) -> Comparison:
    """Compare two polls, given in either order. The earlier one is 'before'."""
    before, after = sorted((one, other), key=lambda poll: poll.taken_at)
    versions = before.app_version, after.app_version
    return Comparison(before, after, [
        _compare_switch(earlier, later, versions) for earlier, later in matched_switches(before, after)
    ])


# ── Matching switches ──────────────────────────────────────────────────────

_Entry = ParsedSwitchData | UnpolledSwitch


def _entries(poll: Poll) -> dict[str, _Entry]:
    """Index one entry per address, in poll order.

    An address can be polled twice in one run. The latest result is used, and
    a failure only counts when no attempt succeeded.
    """
    entries: dict[str, _Entry] = {}
    for item in [*poll.switches, *poll.unpolled]:
        key = item.host.casefold()
        kept = entries.get(key)
        if kept is None or (
            isinstance(item, ParsedSwitchData)
            and item.polled_at.astimezone() >= kept.polled_at.astimezone()
        ):
            entries[key] = item
    return entries


def _unique_names(entries: dict[str, _Entry]) -> dict[str, str]:
    """Map each switch name used at only one address to that address."""
    names = [(_name(entry), key) for key, entry in entries.items() if _name(entry)]
    uses = Counter(name for name, _ in names)
    return {name: key for name, key in names if uses[name] == 1}


def _name(entry: _Entry | None) -> str:
    return getattr(entry, "hostname", "").casefold()


def matched_switches(before: Poll, after: Poll) -> list[tuple[_Entry | None, _Entry | None]]:
    """Pair the entries for each switch, with None where a poll did not include it.

    A cutover can move a switch to a new management address, or give its old
    address to a different switch, so a unique name outranks the address. The
    address then covers switches that were renamed, replaced or not polled.
    """
    earlier, later = _entries(before), _entries(after)
    earlier_names, later_names = _unique_names(earlier), _unique_names(later)
    matches: dict[str, str] = {}    # later address -> earlier address
    used: set[str] = set()

    def match(later_key: str, earlier_key: str | None) -> None:
        if earlier_key in earlier and later_key not in matches and earlier_key not in used:
            matches[later_key] = earlier_key
            used.add(earlier_key)

    for key in later:
        if _name(later[key]) and _name(later[key]) == _name(earlier.get(key)):
            match(key, key)
    for name, key in later_names.items():
        match(key, earlier_names.get(name))
    for key in later:
        match(key, key)

    pairs = [(earlier.get(matches.get(key)), entry) for key, entry in later.items()]
    pairs += [(entry, None) for key, entry in earlier.items() if key not in used]
    return pairs


# ── Comparing one switch ───────────────────────────────────────────────────

def _compare_switch(
    before: _Entry | None, after: _Entry | None, versions: tuple[str, str],
) -> SwitchComparison:
    polled = [item for item in (after, before) if isinstance(item, ParsedSwitchData)]
    shown = polled[0] if polled else after or before
    result = SwitchComparison(
        name=next((switch.hostname for switch in polled if switch.hostname), shown.host),
        host=shown.host,
    )
    for poll, item in (("earlier", before), ("later", after)):
        if item is None:
            result.notes.append(f"Not in the {poll} poll's switch list")
        elif isinstance(item, UnpolledSwitch):
            result.notes.append(f"Not polled in the {poll} poll: {item.reason}")
    if len(polled) < 2:
        if isinstance(before, UnpolledSwitch) or isinstance(after, UnpolledSwitch):
            result.status = UNKNOWN
        else:
            result.status = ONLY_AFTER if before is None else ONLY_BEFORE
        return result

    result.notes += _switch_notes(before, after)
    ports = {interface.port for interface in before.interfaces}
    if ports.isdisjoint(interface.port for interface in after.interfaces):
        # Typically replacement hardware that numbers its ports differently.
        result.status = UNKNOWN
        result.notes.append("No port names in common, so the ports could not be compared")
        return result
    _compare_ports(before, after, result, versions)
    return result


def _missing(switch: ParsedSwitchData, command: str | tuple[str, ...]) -> bool:
    """Whether the poll recorded that this command gave nothing usable."""
    return any(warning.startswith(command) for warning in switch.warnings + switch.av.gaps)


def _known(value: str, switch: ParsedSwitchData, *commands: str) -> bool:
    """A blank value means 'none' only if a command that supplies it worked."""
    return bool(value) or not all(_missing(switch, command) for command in commands)


def _switch_notes(before: ParsedSwitchData, after: ParsedSwitchData) -> list[str]:
    """Describe differences that belong to the switch rather than to one port."""
    notes = []
    for label, old, new in (
        ("Address", before.host, after.host),
        ("Name", before.hostname, after.hostname),
        ("Model", before.model, after.model),
        ("Firmware", firmware_revision(before.firmware), firmware_revision(after.firmware)),
    ):
        if old and new and old.casefold() != new.casefold():
            notes.append(f"{label} changed from {old} to {new}")

    if not any(
        _missing(switch, command) for switch in (before, after) for command in (_CONFIG, _VLANS)
    ):
        old_vlans = {vlan.vlan_id: vlan.name for vlan in before.vlans}
        new_vlans = {vlan.vlan_id: vlan.name for vlan in after.vlans}
        for label, found in (
            ("added", [_vlan_label(i, name) for i, name in new_vlans.items() if i not in old_vlans]),
            ("removed", [_vlan_label(i, name) for i, name in old_vlans.items() if i not in new_vlans]),
            ("renamed", [
                f"{_vlan_label(i, name)} to {_vlan_label(i, new_vlans[i])}"
                for i, name in old_vlans.items() if i in new_vlans and name != new_vlans[i]
            ]),
        ):
            if found:
                notes.append(f"VLANs {label}: {', '.join(found)}")

    # Some switches never support LLDP or CDP. Mention that only when it could
    # explain a difference, not when both polls went without it.
    routine = {
        warning for warning in set(before.warnings) & set(after.warnings)
        if any(warning.startswith(commands) for commands in _NEIGHBOUR_COMMANDS.values())
    }
    for poll, switch in (("earlier", before), ("later", after)):
        warnings = [warning for warning in switch.warnings if warning not in routine]
        warnings.extend(gap for gap in switch.av.gaps if gap.startswith(_AV_INVENTORY))
        if warnings:
            notes.append(
                f"Incomplete in the {poll} poll: {'; '.join(warnings)}. "
                "Missing details are not counted as changes"
            )
    return notes


def _compare_ports(
    before: ParsedSwitchData, after: ParsedSwitchData, result: SwitchComparison, versions: tuple[str, str],
) -> None:
    old_ports = {interface.port: interface for interface in before.interfaces}
    new_ports = {interface.port: interface for interface in after.interfaces}
    # A Cisco Po from the status table moves into lags when the optional
    # summary succeeds. Neither representation is a new physical port.
    vendors = {before.av.vendor, after.av.vendor}
    old_groups = {lag.interface: lag for lag in before.lags if lag.interface}
    new_groups = {lag.interface: lag for lag in after.lags if lag.interface}
    cisco = "Cisco IOS" in vendors
    if cisco:
        for ports, groups in ((old_ports, old_groups), (new_ports, new_groups)):
            for port in list(ports):
                if is_port_channel(port):
                    item = ports.pop(port)
                    groups.setdefault(port, LagEntry(
                        port[2:], name=item.description, interface=port, pvid=item.pvid,
                        tagged_vlans=item.tagged_vlans, untagged_vlan=item.untagged_vlan,
                    ))
    mixed = len(vendors) > 1 and bool(vendors & {"Cisco IOS", "HP/Aruba"})
    if mixed:
        result.notes.append("AV coverage differs. Extra neighbours and Cisco bundle membership are unknown")
    old_lags, new_lags = _lag_members(before), _lag_members(after)
    protocols = [
        protocol for protocol, commands in _NEIGHBOUR_COMMANDS.items()
        if not mixed and not _missing(before, commands) and not _missing(after, commands)
    ]
    # Before v1.6.0 a Ruckus poll kept the neighbour's port description, not its port ID.
    with_port = not any(re.match(r"(?:0|1\.[0-5])\.", version) for version in versions)
    old_seen, new_seen = (_neighbours(switch, protocols, with_port) for switch in (before, after))
    macs_known = not _missing(before, _MACS) and not _missing(after, _MACS)
    old_macs = _macs(before) if macs_known else {}
    new_macs = _macs(after) if macs_known else {}
    result.port_count = sum(not is_port_channel(port) for port in old_ports.keys() | new_ports.keys())

    # A LAG can have its own PVID even when it has not learned any MACs.
    # Compare shared interfaces, leaving presence and link counts to physical ports.
    lag_names = {name: lag.name for name, lag in (old_groups | new_groups).items()}
    # HP trunks are called TrkN. Only Ruckus also asks for 'show lag',
    # so its lack of a warning tells us nothing about HP membership.
    hp_trunks = any(name.casefold().startswith("trk") for name in lag_names)
    lag_commands = (_CONFIG,) if hp_trunks else ("show lag", _CONFIG)
    if cisco:
        lag_commands = (_BUNDLES,)
        if mixed:
            old_lags, new_lags = {}, {}

    def listed(lag_id: str, port: InterfaceEntry, version: str) -> bool:
        # Before v2.2.1 a Cisco port that was down was left out of its bundle.
        return bool(lag_id) or not (cisco and _before_221(version) and link_state(port.link) != UP)

    for port in dict.fromkeys([*new_ports, *old_ports, *new_macs, *old_macs, *lag_names]):
        old, new = old_ports.get(port), new_ports.get(port)
        was_macs, now_macs = old_macs.get(port, {}), new_macs.get(port, {})
        found = PortChange(
            port, (new or old).description if new or old else lag_names.get(port, ""),
            macs_gone=[mac for mac in was_macs if mac not in now_macs],
            macs_new=[mac for mac in now_macs if mac not in was_macs],
            is_lag=port in lag_names and not (old or new) or is_port_channel(port),
        )
        if old and new:
            _compare_interface(old, new, before, after, found, versions)
            (old_id, old_lag), (new_id, new_lag) = (
                lags.get(port, ("", "")) for lags in (old_lags, new_lags)
            )
            if (old_id != new_id and _known(old_id, before, *lag_commands)
                    and _known(new_id, after, *lag_commands)
                    and listed(old_id, old, versions[0]) and listed(new_id, new, versions[1])):
                found.add("LAG", old_lag, new_lag)
            was, now = old_seen.get(port, []), new_seen.get(port, [])
            if _neighbours_differ(was, now):
                found.add("Neighbour", *(", ".join(label for _, label in seen) for seen in (was, now)))
        elif new and not _missing(before, "show interfaces "):
            found.add("Port", "Not present", f"Present, {new.link}")
        elif old and not _missing(after, "show interfaces "):
            found.add("Port", f"Present, {old.link}", "Not present")
        elif port in old_groups and port in new_groups:
            was, now = old_groups[port], new_groups[port]
            if port.casefold().startswith(("lg", "po")):
                _compare_vlans(was, now, before, after, found, versions)
            elif port.casefold().startswith("trk"):
                _compare_description(was.name, now.name, before, after, found, versions, hp=True)

        if found.changes:
            result.changed.append(found)
        elif found.macs_gone or found.macs_new:
            result.mac_only.append(found)


def _before_102(version: str) -> bool:
    return version.startswith("0.") or version in ("1.0.0", "1.0.1")


def _before_222(version: str) -> bool:
    return _before_221(version) or version == "2.2.1"


def _before_221(version: str) -> bool:
    return re.match(r"(?:[01]|2\.[01])\.|2\.2\.0", version) is not None


def _maybe_trunk(port: InterfaceEntry | LagEntry, other: InterfaceEntry | LagEntry,
                 switch: ParsedSwitchData, version: str) -> bool:
    """Whether a Cisco trunk may be listed under its access VLAN because it is down.

    Since v2.2.1 the configuration settles that, if it could be read.
    """
    return (isinstance(port, InterfaceEntry) and isinstance(other, InterfaceEntry)
            and port.port[:2].isalpha() and (port.tag, other.tag) == ("No", "Yes") and link_state(port.link) != UP
            and (_before_221(version) or _missing(switch, _CONFIG)))


def _vlan_known(
    port: InterfaceEntry | LagEntry, switch: ParsedSwitchData, version: str, *, tagged: bool,
) -> bool:
    value = port.tagged_vlans if tagged else port.untagged_vlan
    # Older FastIron polls omitted untagged membership on tagged ports and LAGs.
    if not tagged and not value and _before_102(version):
        if isinstance(port, LagEntry) or (port.pvid and (port.tag.casefold() == "yes" or port.tagged_vlans)):
            return False
    if isinstance(port, LagEntry) and port.interface.casefold().startswith("po"):
        return bool(value)
    if isinstance(port, InterfaceEntry) and port.tag == "Yes" and not port.pvid:  # IOS trunk
        # A complete trunk always has a native VLAN and an allowed list (even "None").
        # Older polls kept partial numbers and defaults, with no record of which
        # interface was cut short. Skip those trunks if the poll flagged the config.
        return bool(value) and not (version in ("0.9.4", "1.0.0") and _missing(switch, _CONFIG))
    return _known(value, switch, _CONFIG)


def _compare_interface(
    old: InterfaceEntry, new: InterfaceEntry,
    before: ParsedSwitchData, after: ParsedSwitchData, found: PortChange, versions: tuple[str, str],
) -> None:
    if old.link.casefold() != new.link.casefold():
        found.add("Link", old.link, new.link)
    elif old.link.casefold() == "up":
        # These always change with the link, so they matter only if it stayed up.
        was, now = f"{old.speed} {old.duplex}".strip(), f"{new.speed} {new.duplex}".strip()
        if was != now:
            found.add("Speed", was, now)
        if old.state != new.state:
            found.add("State", old.state, new.state)

    _compare_vlans(old, new, before, after, found, versions)
    # Only complete IOS access blocks have a known voice setting, including no setting.
    if (old.voice_vlan is not None and new.voice_vlan is not None
            and old.voice_vlan.partition(" ")[0] != new.voice_vlan.partition(" ")[0]):
        found.add("Voice VLAN", old.voice_vlan, new.voice_vlan)
    _compare_description(old.description, new.description, before, after, found, versions,
                         hp=not (old.tag or old.pvid or new.tag or new.pvid))


def _compare_description(
    old: str, new: str, before: ParsedSwitchData, after: ParsedSwitchData,
    found: PortChange, versions: tuple[str, str], *, hp: bool,
) -> None:
    # HP polls before 1.0.2 never read port names. Cisco status truncates them.
    if hp and any(_before_102(version) for version in versions):
        return
    # Ruckus polls before 2.2.2 cut port names to 15 characters, which could end in a space.
    cut, full = (new, old) if _before_222(versions[1]) else (old, new)
    if (not hp and found.port[:1].isdigit() and _before_222(versions[0]) != _before_222(versions[1])
            and len(cut) in (14, 15) and full.startswith(cut)):
        return
    if old != new and not _missing(before, _CONFIG) and not _missing(after, _CONFIG):
        found.add("Description", old, new)


def _compare_vlans(
    old: InterfaceEntry | LagEntry, new: InterfaceEntry | LagEntry,
    before: ParsedSwitchData, after: ParsedSwitchData, found: PortChange, versions: tuple[str, str],
) -> None:
    if _maybe_trunk(old, new, before, versions[0]) or _maybe_trunk(new, old, after, versions[1]):
        return
    # Compare VLANs by ID, so renaming one does not flag every port that uses it.
    if (old.untagged_vlan.split(" ")[0] != new.untagged_vlan.split(" ")[0]
            and _vlan_known(old, before, versions[0], tagged=False)
            and _vlan_known(new, after, versions[1], tagged=False)):
        found.add("Untagged VLAN", old.untagged_vlan, new.untagged_vlan)

    old_scope, old_tags = _tagged(old.tagged_vlans, before.vlan_names)
    new_scope, new_tags = _tagged(new.tagged_vlans, after.vlan_names)
    if ((old_scope, old_tags.keys()) != (new_scope, new_tags.keys())
            and _vlan_known(old, before, versions[0], tagged=True)
            and _vlan_known(new, after, versions[1], tagged=True)):
        if old_scope or new_scope:
            found.add("Tagged VLANs", old.tagged_vlans, new.tagged_vlans)
        else:
            # Trunks can carry dozens of VLANs, so show only the differences.
            removed = [label for i, label in old_tags.items() if i not in new_tags]
            added = [label for i, label in new_tags.items() if i not in old_tags]
            found.add(
                "Tagged VLANs",
                f"Removed: {', '.join(removed)}" if removed else "",
                f"Added: {', '.join(added)}" if added else "",
            )


# ── Per-port lookups ───────────────────────────────────────────────────────


def _vlan_label(vlan_id: str, name: str) -> str:
    return f"{vlan_id} ({name})" if name else vlan_id


def _tagged(text: str, names: dict[str, str]) -> tuple[str, dict[str, str]]:
    """Split a tagged VLAN list into IDs and labels.

    Cisco trunks can also read 'All (1-4094)' or 'All except 5, 6', which the
    first value returned identifies.
    """
    scope = next((words for words in ("All except", "All") if text.startswith(words)), "")
    return scope, vlan_labels(text, names)


def _macs(switch: ParsedSwitchData) -> dict[str, dict[str, None]]:
    """Index port to MACs, in order. One MAC can be listed once per VLAN."""
    ports: dict[str, dict[str, None]] = {}
    for entry in switch.mac_table:
        ports.setdefault(entry.port, {})[entry.mac] = None
    return ports


def _lag_members(switch: ParsedSwitchData) -> dict[str, tuple[str, str]]:
    """Index port to the ID and label of the LAG it belongs to."""
    return {
        port: (lag.lag_id, f"LAG {_vlan_label(lag.lag_id, lag.name)}")
        for lag in switch.lags for port in lag.members
    }


def _neighbours(
    switch: ParsedSwitchData, protocols: list[str], with_port: bool,
) -> dict[str, list[tuple[tuple[str, ...], str]]]:
    """Index port to each neighbour's identity and the text that describes it."""
    ports: dict[str, list[tuple[tuple[str, ...], str]]] = {}
    for neighbour in switch.neighbors:
        if neighbour.protocol in protocols:
            device = neighbour.device_id or neighbour.platform or "Unnamed device"
            label = " ".join(part for part in (
                device, neighbour.remote_port,
                f"({neighbour.management_ip})" if neighbour.management_ip else "",
            ) if part)
            key = (neighbour.device_id, device, port_key(neighbour.remote_port) if with_port else "",
                   neighbour.management_ip, neighbour.issue == "Incomplete neighbour report" and not (
                       neighbour.device_id or neighbour.management_ip or neighbour.remote_port))
            ports.setdefault(neighbour.local_port, []).append((key, label))
    return ports


def _neighbours_differ(was: list[tuple], now: list[tuple]) -> bool:
    """Compare only what both polls could read.

    A report can omit its address, so a named neighbour that gains or loses one
    is the same. A report that identifies nothing could be any neighbour the other poll names.
    """
    def index(seen):
        peers: dict[tuple, set[str]] = {}
        for (name, device, port, address, incomplete), _ in seen:
            if incomplete:
                continue
            # Without a name, the address is the only thing that identifies the neighbour.
            peers.setdefault((device, port, "" if name else address), set()).update({address} - {""})
        return peers

    old, new = index(was), index(now)
    old_partial, new_partial = (any(key[-1] for key, _ in seen) for seen in (was, now))
    return bool(
        old.keys() - new.keys() and not new_partial
        or new.keys() - old.keys() and not old_partial
        or any(old[peer] and new[peer] and old[peer] != new[peer] for peer in old.keys() & new.keys()))
