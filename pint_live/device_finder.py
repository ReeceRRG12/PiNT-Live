"""Trace a device using only the poll and the address imports held in memory."""

from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import timedelta
from ipaddress import ip_address

from pint_live.arp import ArpTable, mac_cell_text, normalise_mac
from pint_live.av.topology import port_index, port_key, topology
from pint_live.models import MacEntry, ParsedSwitchData, Poll
from pint_live.port_rows import UP

MAX_CAPTURE_GAP = timedelta(minutes=5)
# These say nothing about where a MAC address was learned. A neighbour with
# conflicting fields is still shown on its own port.
_UNRELATED = ("show fdp neighbors detail", "show lldp neighbors detail had", "show version", "show system",
              "Optional collection")


@dataclass(eq=False)
class Sighting:
    switch: ParsedSwitchData
    entry: MacEntry
    port: str
    address: str
    time: str
    reason: str
    likely: bool = False


def _key(text):
    value = text.strip().casefold().rstrip(".")
    try:
        return str(ip_address(value))
    except ValueError:
        return value


class DeviceIndex:
    """Keep the original observation for every VLAN, including unresolved ports."""

    def __init__(self, poll: Poll, addresses: ArpTable | None):
        labels = defaultdict(dict)
        self.by_address = defaultdict(set)
        self.sightings = defaultdict(list)
        self.imported = bool(addresses)
        self.conflicts = set()
        if addresses:
            for record in addresses.observations:
                mac = normalise_mac(record.mac)
                if not mac:
                    continue
                for value in (record.ip, record.hostname):
                    if value:
                        self.by_address[_key(value)].add(mac)
                label = " · ".join(filter(None, (record.ip, record.hostname, record.ip_assignment)))
                labels[mac][label] = None
                # Another spelling of the name is an alias. Another address is a conflict.
                current = addresses.lookup(mac)
                if current and record.ip and _key(record.ip) != _key(current.ip):
                    self.conflicts.add(mac)

        evidence = {mac: "  /  ".join(items) for mac, items in labels.items()}
        groups = defaultdict(list)
        for end in topology(poll.switches):
            groups[id(end.switch)].append(end)
        newest = max((s.polled_at.astimezone() for s in poll.switches if s.polled_at), default=None)
        hosts = Counter(s.host.casefold() for s in poll.switches)
        for switch in poll.switches:
            ends = groups[id(switch)]
            ports = port_index(switch, ends)
            roles = {e: e.role for e in ends}
            rows = {port_key(r.entry.port, switch): r for e in ends for r in e.rows}
            devices = defaultdict(set)
            for entry in switch.mac_table:
                devices[port_key(entry.port, switch)].add(normalise_mac(entry.mac))
            stamp = switch.polled_at.astimezone() if switch.polled_at else None
            incomplete = any(not w.startswith(_UNRELATED) for w in switch.warnings)
            for entry in switch.mac_table:
                mac = normalise_mac(entry.mac)
                if not mac:
                    continue
                key = port_key(entry.port, switch)
                end, row = ports.get(key), rows.get(key)
                port = row.entry.port if end and row else ""
                role = roles.get(end) if port else ""
                reasons = []
                if not port:
                    reasons.append("Unknown or ambiguous port")
                elif role:
                    reasons.append("Uplink or bundle · " + role)
                elif row.neighbours:
                    reasons.append("Neighbour present")
                if incomplete:
                    reasons.append("Incomplete switch data")
                if int(mac[:2], 16) & 1 or mac == "000000000000":
                    reasons.append("Group or unspecified MAC")
                if len(devices[key]) > 1:
                    reasons.append("Shared segment")
                if port and row.state != UP:
                    reasons.append("Link not up")
                if not stamp:
                    reasons.append("Time unknown")
                elif newest - stamp > MAX_CAPTURE_GAP:
                    reasons.append("Stale within poll")
                if hosts[switch.host.casefold()] > 1:
                    reasons.append("Repeated switch address")
                if entry.entry_type.casefold() != "dynamic" and not switch.macs_untyped:
                    reasons.append(entry.entry_type or "Learning type unknown")
                address = evidence.get(mac, "No matching address import")
                sight = Sighting(switch, entry, port, address,
                                 stamp.isoformat(sep=" ", timespec="seconds") if stamp else "Unknown",
                                 " · ".join(reasons))
                self.sightings[mac].append((sight, bool(role)))

    def search(self, query: str) -> tuple[list[Sighting], str]:
        key = _key(query)
        if not key:
            return [], "Enter a complete MAC address, IP address or hostname."
        matches = set(self.by_address.get(key, ()))
        try:
            ip_address(key)
        except ValueError:
            mac = normalise_mac(mac_cell_text(query))
            if mac:
                matches.add(mac)
        else:
            mac = ""
        if not matches:
            if not self.imported:
                return [], "Load an ARP or DHCP export in Address data to search by IP or hostname."
            return [], "No address match. Check the site and import a current ARP or DHCP export."
        results = [pair for m in sorted(matches) for pair in self.sightings.get(m, ())]
        if not results:
            return [], "No port sighting in this poll. A missing MAC does not prove the device is absent."
        candidates = {(id(s.switch), s.port) for s, transit in results if not transit}
        vlans = {s.entry.vlan for s, transit in results if not transit and s.entry.vlan}
        conflict = not mac and bool(matches & self.conflicts)
        ambiguous = conflict or len(matches) > 1 or len(candidates) > 1 or len(vlans) > 1
        rows = []
        for s, _ in results:
            likely = not ambiguous and not s.reason
            reason = s.reason or ("Likely access port" if likely else "Possible access port")
            rows.append(replace(s, likely=likely, reason=reason))
        rows.sort(key=lambda r: not r.likely)
        if conflict:
            summary = "Conflicting address imports. Check the site and load current data before tracing a cable."
        elif len(matches) > 1:
            summary = f"Ambiguous match · {len(matches)} MACs in the address data. Check the alternatives."
        elif len(vlans) > 1:
            summary = "Different access VLANs reported. Check the site and VLAN evidence before tracing a cable."
        elif ambiguous:
            summary = "Multiple possible locations. Check the port evidence before tracing a cable."
        elif rows[0].likely:
            summary = ("One active access port with a single dynamically learnt MAC at capture. "
                       "Bundle and uplink sightings can carry traffic from elsewhere.")
        else:
            summary = "No unique access port supported by the evidence."
        return rows, summary
