"""Everything known about each port in one place, and searching it."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import cached_property

from pint_live.arp import ArpEntry, ArpTable
from pint_live.models import InterfaceEntry, LagEntry, MacEntry, NeighborEntry, ParsedSwitchData

UP, DOWN, DISABLED = "up", "down", "disabled"

_MAC_SEPARATORS = str.maketrans("", "", ":.-")
_VLAN_NUMBER = re.compile(r"(?:^|, |except )(\d+)(?= \(|,|$)")       # as in "20 (VOICE), 30 (GUEST)"


def link_state(link: str) -> str:
    """Sort a link into one of three states. FastIron also says 'Disable' and 'ERR-DIS'."""
    text = link.casefold()
    return UP if text == "up" else DISABLED if "dis" in text else DOWN


@dataclass
class PortRow:
    """A port, or a LAG's own interface, with what was learned on it."""
    switch: ParsedSwitchData
    entry: InterfaceEntry
    macs: list[MacEntry] = field(default_factory=list)
    neighbours: list[NeighborEntry] = field(default_factory=list)
    member_of: LagEntry | None = None
    lag: LagEntry | None = None         # set when this row is the LAG itself
    addresses: ArpTable | None = None

    @property
    def state(self) -> str:
        return link_state(self.entry.link)

    def device(self, mac: str) -> ArpEntry | None:
        """The address file entry for a MAC, if one is loaded and lists it."""
        return self.addresses.lookup(mac) if self.addresses is not None else None

    @cached_property
    def devices(self) -> dict[str, list[str]]:
        """Each MAC once, with the VLANs it was learned in. Those with a known address come first."""
        vlans: dict[str, list[str]] = {}
        for entry in self.macs:
            vlans.setdefault(entry.mac, []).append(entry.vlan)
        return {mac: list(dict.fromkeys(filter(None, vlans[mac]))) for mac in sorted(vlans, key=lambda mac: self.device(mac) is None)}

    def _about(self, mac: str) -> str:
        device = self.device(mac)
        if device is None:
            return mac if self.addresses is None else f"{mac} Unknown"
        return f"{mac} {device.ip} {device.hostname} {device.ip_assignment}"

    @cached_property
    def _text(self) -> str:
        """All that a search can find, including details too long for the table."""
        switch, entry = self.switch, self.entry
        parts = [
            switch.hostname, switch.host, switch.model, switch.firmware,
            entry.port, entry.link, entry.speed, entry.duplex, entry.untagged_vlan,
            entry.tagged_vlans, entry.description,
        ]
        if entry.voice_vlan:
            parts.append(f"Voice VLAN {entry.voice_vlan}")
        parts += map(self._about, self.devices)
        for lag in filter(None, (self.lag, self.member_of)):
            parts += [f"LAG {lag.lag_id}", lag.name]
        for neighbour in self.neighbours:
            parts += [neighbour.device_id, neighbour.management_ip, neighbour.remote_port, neighbour.platform]
        return _fold("\n".join(parts))

    def _in_vlan(self, number: str) -> bool:
        untagged, tagged = self.entry.untagged_vlan, self.entry.tagged_vlans
        # "All except" lists the ones it leaves out.
        return number in _VLAN_NUMBER.findall(untagged) or (number in _VLAN_NUMBER.findall(tagged)) != tagged.startswith("All")

    @cached_property
    def _carriage(self):
        """Read the IDs, ignoring commas and digits in parenthesised VLAN names."""
        entry = self.entry
        text = entry.tagged_vlans
        ids = set()
        depth = 0
        for token in re.finditer(r"[()]|(?:^|, |except )([0-9]{1,4})(?= \(|,|$)", text):
            if token[0] == "(":
                depth += 1
            elif token[0] == ")":
                depth -= 1
            elif depth == 0:
                ids.add(token[1])
        # Native VLANs can be pruned on IOS. An empty allowed list on a
        # trunk with an incomplete configuration is not evidence of carriage.
        # A port channel loses its tag flag, but only access ports have a
        # status-table PVID. A hidden allowed list must not imply access mode.
        ios_trunk = self.switch.av.vendor == "Cisco IOS" and (
            entry.tag == "Yes" or (self.lag is not None and not entry.pvid)
        )
        if not ios_trunk:
            for label in (entry.untagged_vlan, entry.voice_vlan or ""):
                if m := re.match(r"^([0-9]{1,4})(?: \(|$)", label):
                    ids.add(m[1])
        return ids, text.startswith("All")

    def carries(self, number: str) -> bool:
        ids, inverted = self._carriage
        if inverted:
            # A default all-VLAN trunk alone does not establish VLAN existence.
            return number not in ids and (number in self.switch.av.igmp or
                                          any(v.vlan_id == number for v in self.switch.vlans))
        return number in ids

    def _has(self, term: str) -> bool:
        numbered = re.fullmatch(r"(vlan|lag)(\d+)", term)
        if numbered:            # look for the whole number, as LAG 6 is not LAG 60
            kind, number = numbered.groups()
            return re.search(rf"\b{term}\b", self._text) is not None or kind == "vlan" and self._in_vlan(number)
        if term == "vlan" and (self.entry.untagged_vlan or self.entry.tagged_vlans or self.entry.voice_vlan):
            return True
        return term in self._text or any(has_mac(mac, term) for mac in self.devices)

    def matches(self, query: str) -> bool:
        """Whether every word is found somewhere on the port or its switch."""
        return all(map(self._has, _fold(query).split()))

    def macs_for(self, query: str) -> list[str]:
        """Its MACs, starting with any that were searched for."""
        macs = list(self.devices)
        for term in _fold(query).split():
            macs.sort(key=lambda mac: not (term in self._about(mac).casefold() or has_mac(mac, term)))
        return macs


def _fold(text: str) -> str:
    """Ignore capitals, and make "VLAN 20" and "LAG 6" one word each, if they are on one line."""
    return re.sub(r"\b(vlan|lag) +(?=\d)", r"\1", text.casefold())


def has_mac(mac: str, term: str) -> bool:
    """Find all or part of a MAC, whichever format it was typed or copied in."""
    digits = term.casefold().translate(_MAC_SEPARATORS)
    # Anything shorter is more likely to be part of an IP address or a VLAN list.
    if len(digits) < (4 if ":" in term else 6) or not re.fullmatch(r"[0-9a-f]+", digits):
        return False
    return digits in mac.casefold().translate(_MAC_SEPARATORS)


def port_rows(switch: ParsedSwitchData, addresses: ArpTable | None = None) -> list[PortRow]:
    """The switch's ports, then its LAGs, each with its own MACs and neighbours."""
    macs: dict[str, list[MacEntry]] = {}
    for mac in switch.mac_table:
        macs.setdefault(mac.port, []).append(mac)
    neighbours: dict[str, list[NeighborEntry]] = {}
    for neighbour in switch.neighbors:
        neighbours.setdefault(neighbour.local_port, []).append(neighbour)
    member_of = {port: lag for lag in switch.lags for port in lag.members}
    ports = len(switch.interfaces)
    by_interface = {lag.interface: lag for lag in switch.lags if lag.interface}
    return [
        PortRow(
            switch, entry, macs.get(entry.port, []), neighbours.get(entry.port, []),
            member_of.get(entry.port), by_interface.get(entry.port) if index >= ports else None, addresses,
        )
        for index, entry in enumerate(switch.ports_and_lags)
    ]
