"""Per-port evidence from the saved or current switch inventory. No active probes."""

from __future__ import annotations

from dataclasses import dataclass
import re

from pint_live.av.topology import End, port_key
from pint_live.models import InterfaceEntry, LagEntry, ParsedSwitchData
from pint_live.port_rows import vlan_labels


_NATIVE_UNREAD = "Allowed VLAN, native setting unknown"


@dataclass(frozen=True)
class PortEvidence:
    membership: str
    native: str
    state: str
    detail: str
    warning: str = ""
    no_native: bool = False     # Read in full, with no untagged VLAN on the port.


def _incomplete(switch: ParsedSwitchData) -> bool:
    return any(re.search(r"running.config|vlan|privilege", w, re.I) for w in switch.warnings)


def _valid(vid: str, switch: ParsedSwitchData) -> bool:
    return bool(re.fullmatch(r"[1-9][0-9]{0,3}", vid)) and (
        int(vid) <= 4094 or (vid == "4095" and vid in switch.vlan_names)
    )


def _ids(text: str, switch: ParsedSwitchData) -> set[str] | None:
    """A parsed prefix cannot establish that a later VLAN was omitted."""
    labels = vlan_labels(text, switch.vlan_names)
    if ", ".join(labels.values()) != text:
        return None
    for vid, label in labels.items():
        if not _valid(vid, switch):
            return None
        name = switch.vlan_names.get(vid)
        if label != vid and not (name and label == f"{vid} ({name})"):
            if not label.endswith(")") or label.count("(") != label.count(")"):
                return None
    return set(labels)


def _membership(entry: InterfaceEntry | LagEntry, switch: ParsedSwitchData, vid: str) -> tuple[str, str, str]:
    """Keep native configuration distinct from an allowed list and raw PVID."""
    access = _ids(entry.untagged_vlan, switch)
    if access is None or len(access) > 1:
        return "Unknown", "", "Unclear untagged VLAN"
    native = next(iter(access), "")
    if native and _valid(entry.pvid, switch) and entry.pvid != native:
        return "Conflict", "", "PVID differs from untagged VLAN"

    tags = entry.tagged_vlans
    all_tags = tags in ("All", "All (1-4094)")
    except_tags = tags.startswith("All except ")
    ids = set() if all_tags or tags == "None" else _ids(tags.removeprefix("All except "), switch)
    if ids is None or (except_tags and not ids):
        return "Unknown", native, "Incomplete tagged list"
    allowed = vid in ids
    if all_tags or except_tags:
        allowed = vid not in ids and int(vid) <= 4094
        if allowed and vid not in switch.vlan_names and vid not in switch.av.igmp:
            return "Unknown", native, "Allowed by default, VLAN presence unknown"
    # IOS stores an allowed list, which can include or exclude the native VLAN.
    # Ordinary polls may not carry an AV vendor name.
    trunk = (entry.interface.casefold().startswith("po") if isinstance(entry, LagEntry)
             else entry.tag.casefold() == "yes")
    ios = all_tags or except_tags or (trunk and (switch.av.vendor == "Cisco IOS" or not entry.pvid))
    voice = entry.voice_vlan if isinstance(entry, InterfaceEntry) else None
    voice_match = bool(voice and _ids(voice, switch) == {vid})
    if native == vid:
        if voice_match or (allowed and not ios):
            return "Conflict", native, "VLAN listed as tagged and untagged"
        if not ios or allowed:
            return "Untagged", native, ""
        if not tags:
            return "Unknown", native, "Native VLAN known, allowed list missing"
    if allowed:
        if ios and not native:
            return "Unknown", "", _NATIVE_UNREAD
        return "Tagged", native, ""
    if voice_match:
        return "Tagged", native, ""
    # An access port has only its own VLAN, and on IOS perhaps a voice VLAN.
    voice_unread = isinstance(entry, InterfaceEntry) and voice is None and entry.port[:2].isalpha()
    if tags or (native and not trunk and not voice_unread):
        if _incomplete(switch):
            return "Unknown", native, "Incomplete VLAN evidence"
        return "Excluded", native, ""
    return "Unknown", native, "VLAN membership unknown"


def _no_native(entry: InterfaceEntry | LagEntry, switch: ParsedSwitchData) -> bool:
    """A complete configuration lists every untagged VLAN, so none listed means none."""
    return not (entry.untagged_vlan or _valid(entry.pvid, switch) or _incomplete(switch))


def _state(link: str, state: str, reported: str = "") -> str:
    """Link up and IOS connected do not establish forwarding.

    Connected is all that Cisco and HP/Aruba polls can say. Live reads no spanning tree there.
    """
    values = {value.casefold() for value in (link, state, reported)}
    down = values & {"down", "disabled", "disable", "err-dis", "err-disabled", "notconnect", "suspended"}
    blocked = values & {"block", "blocked", "blocking", "discard", "discarding", "blk"}
    forward = values & {"forward", "forwarding", "fwd"}
    if (down and (forward or values & {"up", "connected"})) or (forward and blocked):
        return "Conflict"
    if down:
        return "Down"
    if blocked:
        return "Blocked"
    if forward:
        return "Forwarding"
    return "Connected" if "connected" in values else "Unknown"


def _display(value: str) -> str:
    return (value[:100] + "…" if len(value) > 100 else value) or "unknown"


def _description(entry: InterfaceEntry | LagEntry) -> str:
    tags = _display(entry.tagged_vlans)
    text = f"Tagged/allowed {tags} · untagged {_display(entry.untagged_vlan)} · PVID {_display(entry.pvid)}"
    if isinstance(entry, InterfaceEntry) and entry.voice_vlan:
        text += f" · voice {_display(entry.voice_vlan)}"
    return text


def describe(end: End, vlan: str, port: str = "") -> PortEvidence:
    """Inspect the logical connection, or one specifically selected member."""
    switch = end.switch
    if not _valid(vlan, switch):
        raise ValueError("Choose a valid VLAN ID.")
    if not end.rows:
        return PortEvidence("Unknown", "", "Unknown", end.port, "No port inventory")
    selected = None
    if port:
        key = port_key(port, switch)
        matches = [row for row in end.rows if port_key(row.entry.port, switch) == key]
        if len(matches) != 1:
            return PortEvidence("Unknown", "", "Unknown", port, "Unknown or ambiguous port")
        selected = matches[0]
    lag = end.rows[0].lag or end.rows[0].member_of
    if not lag:
        if len(end.rows) != 1:
            return PortEvidence("Unknown", "", "Unknown", end.port, "Ambiguous port")
        entry = end.rows[0].entry
        membership, native, warning = _membership(entry, switch, vlan)
        state = _state(entry.link, entry.state)
        detail = (f"{entry.port} · link {_display(entry.link)} · state {_display(entry.state)}\n"
                  f"{_description(entry)}")
        if warning:
            detail += "\n" + warning
        return PortEvidence(membership, native, state, detail, warning, _no_native(entry, switch))

    # The inventory can derive the parent link from its members. Use the actual
    # LAG fields so an absent parent status stays unknown, even on reopened polls.
    warnings = []
    selected_member = selected.entry if selected and selected.member_of else None
    own_vlan = not (lag.untagged_vlan or lag.tagged_vlans)
    vlans = lag
    if own_vlan:
        # Older FastIron has no row for the LAG. Use its members if they all agree.
        entries = [r.entry for r in end.rows if r.member_of]
        if len({(e.untagged_vlan, e.tagged_vlans, e.tag, e.pvid) for e in entries}) == 1:
            vlans = entries[0]
        vlans = selected_member or vlans
    membership, native, warning = _membership(vlans, switch, vlan)
    if warning:
        warnings.append(warning)
    state = _state(lag.link, lag.state)
    source = lag.interface or end.port
    lines = [f"Parent bundle {source} · link {_display(lag.link)} · state {_display(lag.state)}",
             _description(lag)]
    states = {}
    ports = {r.entry.port: r.entry for r in end.rows if r.member_of}
    members = []
    if not lag.members or set(ports) != set(lag.members) or len(ports) != len(lag.members):
        warnings.append("Incomplete bundle inventory")
    for name in lag.members:
        member = ports.get(name)
        reported = lag.member_states.get(name, "")
        link, raw = (member.link, member.state) if member else ("", "")
        states[name] = _state(link, raw, reported)
        item = f"{name} {_display(link)}/{_display(raw)}"
        if reported and reported != link:
            item += f" (bundle reports {reported})"
        members.append(item)
        if not member:
            continue
        if selected_member is member:
            lines.append(f"Selected member {name} · {_description(member)}")
        if vlans is not lag or not (member.tagged_vlans or member.untagged_vlan):
            continue
        mode, access, issue = _membership(member, switch, vlan)
        if mode == "Conflict" or (mode != "Unknown" and membership not in ("Unknown", mode)):
            membership = "Conflict"
            warnings.append(f"Member {name} differs from parent VLAN membership")
        if access and native and access != native:
            native = ""
            membership = "Conflict"
            warnings.append(f"Member {name} differs from parent native VLAN")
        if issue == _NATIVE_UNREAD and native:
            continue                            # IOS lists only what a member sets itself. The rest is the parent's.
        if issue and (mode == "Conflict" or member.tagged_vlans or not access):
            warnings.append(f"{name} · {issue}")
    if members:
        lines.append("Members (link/state) " + ", ".join(members))
    if vlans is not lag and not selected_member:
        lines.append(f"VLANs reported by all members · {_description(vlans)}")

    if selected_member:
        if state in ("Down", "Blocked", "Conflict"):
            warnings.append(f"Parent bundle {source} · {state}")
        state = states.get(selected_member.port, "Unknown")
        if not own_vlan:
            lines.append(f"VLAN evidence from parent {source}")
    elif states:
        known = set(states.values())
        if known in ({"Forwarding"}, {"Connected"}) and state == "Unknown" and not warnings:
            state, = known
            lines.append(f"{state} reported by all members")
        elif known <= {"Down", "Blocked"}:
            state = "Conflict" if state == "Forwarding" else ("Blocked" if "Blocked" in known else "Down")
    for status in ("Blocked", "Down", "Unknown", "Conflict"):
        affected = [name for name, value in states.items() if value == status]
        if affected:
            warnings.append(f"{status} member " + ", ".join(affected))
    warning = " · ".join(warnings)
    if warning:
        lines.append(warning)
    return PortEvidence(membership, native, state, "\n".join(lines), warning, _no_native(vlans, switch))
