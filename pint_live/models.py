"""Shared data models used across all vendor collectors and parsers."""

import re
from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property
from typing import Optional

from pint_live import __version__
from pint_live.av.models import Evidence
from pint_live.fibre import FibreData, Optic
from pint_live.poe import PowerData, PowerPort
from pint_live.poll_errors import reviewed_reason
from pint_live.port_history import CounterRun


@dataclass
class InterfaceEntry:
    port: str
    link: str           # Reported link, possibly missing or unrecognised
    state: str          # Forward / Blocking / Connected / NotConnect / etc.
    duplex: str
    speed: str
    tag: str            # Tagged / Untagged / No
    pvid: str           # Raw PVID from interface table (fallback)
    description: str = ""
    untagged_vlan: str = ""   # e.g. "10 (USERS)"
    tagged_vlans: str = ""    # e.g. "1 (DEFAULT), 20 (MGMT)"
    # A complete IOS access block with no voice setting has an empty string.
    # Older polls and unreadable or missing blocks leave it unknown.
    voice_vlan: Optional[str] = None


def is_port_channel(port: str) -> bool:
    """Cisco lists these among its ports. An AV poll moves them to the LAGs."""
    return re.fullmatch(r"po\d+", port, re.I) is not None


@dataclass
class MacEntry:
    mac: str
    port: str
    vlan: str
    entry_type: str     # Dynamic / Static


@dataclass
class VlanEntry:
    vlan_id: str
    name: str
    tagged_ports: list[str] = field(default_factory=list)
    untagged_ports: list[str] = field(default_factory=list)
    tagged_lags: list[str] = field(default_factory=list)
    untagged_lags: list[str] = field(default_factory=list)


@dataclass
class LagEntry:
    lag_id: str
    name: str = ""
    mode: str = ""
    deployed: bool = False
    interface: str = ""
    trunk_type: str = ""
    lacp_key: str = ""
    members: list[str] = field(default_factory=list)
    member_states: dict[str, str] = field(default_factory=dict)
    untagged_vlan: str = ""
    tagged_vlans: str = ""
    # Reported for the LAG as a whole. Polls saved by older versions lack these.
    link: str = ""
    state: str = ""
    duplex: str = ""
    speed: str = ""
    pvid: str = ""          # FastIron can report this on the LAG itself

    @property
    def outside(self) -> list[str]:
        """Ports set for the LAG but not in it, such as a Cisco port running on its own."""
        return [port for port in self.member_states if port not in self.members]


# Kept in the poll so that Compare does not report these neighbours as removed.
FDP_EMPTY = "show fdp neighbors detail listed nothing. FDP may be off"


@dataclass
class NeighborEntry:
    protocol: str
    local_port: str
    device_id: str = ""
    management_ip: str = ""
    remote_port: str = ""
    platform: str = ""
    capabilities: str = ""
    port_id: str = ""
    port_source: str = ""
    port_description: str = ""
    issue: str = ""
    med_device: str = ""
    med_policy: str = ""
    med_power: str = ""

    @property
    def via_fdp(self) -> bool:
        # FastIron detail can include intercepted CDP. FDP may pass through
        # intermediate switches, so even a matching reverse sighting is weak.
        return self.protocol in {"CDP/FDP", "FDP"}

    @property
    def discovery_limit(self) -> str:
        """Evidence that cannot identify a switch peer, including in saved polls."""
        if self.protocol not in {"LLDP", "CDP"} and not self.via_fdp:
            return "Unsupported discovery protocol"
        if self.med_device.startswith("Endpoint Class"):
            return "LLDP-MED endpoint"
        if (self.med_device or self.med_policy or self.med_power) and self.med_device != "Network Connectivity":
            return "LLDP-MED device type unverified"
        return ""

    @property
    def contradicts_itself(self) -> bool:
        return self.issue == "Conflicting neighbour report"

    @property
    def port_limit(self) -> str:
        """A MAC address or a local number does not name the neighbour's port."""
        if self.protocol == "LLDP" and self.port_source in {"Port ID (MAC address)", "Other port ID"}:
            return self.issue or "Unverified LLDP port ID"
        return ""

    @property
    def limit(self) -> str:
        return self.discovery_limit or self.port_limit or self.issue

    @property
    def describes_port(self) -> bool:
        """FastIron's port ID is a MAC address, and its description names the port.

        Trust the description only if the polled peer has that port.
        """
        return self.port_limit == "Unverified port description"

    @property
    def evidence_note(self) -> str:
        if self.via_fdp:
            return " · ".join(filter(None, (self.issue, "Direct link unverified")))
        return self.limit

    @property
    def med_advertisement(self) -> str:
        return " · ".join(filter(None, (self.med_device, self.med_policy, self.med_power)))


@dataclass
class PortExpectation:
    port: str
    speed_mbps: int | None = None
    duplex: str = ""


@dataclass
class ParsedSwitchData:
    host: str
    hostname: str = ""
    model: str = ""
    firmware: str = ""
    interfaces: list[InterfaceEntry] = field(default_factory=list)
    mac_table: list[MacEntry] = field(default_factory=list)
    vlans: list[VlanEntry] = field(default_factory=list)
    lags: list[LagEntry] = field(default_factory=list)
    neighbors: list[NeighborEntry] = field(default_factory=list)
    raw_outputs: dict[str, str] = field(default_factory=dict)
    polled_at: Optional[datetime] = None
    warnings: list[str] = field(default_factory=list)   # why data may be incomplete

    av: Evidence = field(default_factory=Evidence)
    power: PowerData = field(default_factory=PowerData)
    expectations: list[PortExpectation] = field(default_factory=list)
    counter_runs: list[CounterRun] = field(default_factory=list)
    fibre: FibreData = field(default_factory=FibreData)

    @cached_property
    def fibre_ports(self) -> dict[str, list[Optic]]:
        """Index module and lane evidence once for the map and Results."""
        from collections import Counter, defaultdict
        from pint_live.av.topology import port_key

        counts = Counter(port_key(i.port, self) for i in self.interfaces)
        readings = defaultdict(list)
        for optic in self.fibre.optics:
            key = port_key(optic.port, self)
            if key and counts[key] == 1:
                readings[key].append(optic)
        return dict(readings)

    @cached_property
    def power_ports(self) -> dict[str, PowerPort]:
        """Do not attach ambiguous names to a physical socket."""
        from collections import Counter
        from pint_live.av.topology import port_key

        keys = Counter(port_key(i.port, self) for i in self.interfaces)
        readings = {}
        for port in self.power.ports:
            key = port_key(port.name, self)
            readings[key] = port if key not in readings else None
        return {i.port: p for i in self.interfaces if (key := port_key(i.port, self))
                and keys[key] == 1 and (p := readings.get(key)) is not None}

    @cached_property
    def vlan_names(self) -> dict[str, str]:
        """Share the label index across rows of this poll without saving it."""
        return {v.vlan_id: v.name for v in self.vlans}

    @property
    def problems(self) -> list[str]:
        """What could not be read. A Ruckus switch with FDP off, its default, is still complete."""
        return [warning for warning in self.warnings if warning != FDP_EMPTY]

    @property
    def macs_untyped(self) -> bool:
        """HP lists the addresses it has learned, with no type column."""
        return not any(m.entry_type for m in self.mac_table)

    @property
    def physical_ports(self) -> list[InterfaceEntry]:
        """The ports to count. An ordinary Cisco poll lists its port-channels with them."""
        return [i for i in self.interfaces if not is_port_channel(i.port)]

    @property
    def ports_and_lags(self) -> list[InterfaceEntry]:
        """The ports, then a row for each LAG.

        MACs learned on a LAG are listed against the LAG, not against its ports.
        LAGs stay out of ``interfaces`` so that port totals count only real ports.
        """
        from pint_live.port_rows import DISABLED, DOWN, UP, link_state

        # Older polls can lack a bundle reading. An empty or partial member
        # list cannot establish that every link is down.
        states = {i.port: link_state(i.link) for i in self.interfaces} if self.lags else {}

        def bundle_link(lag):
            if lag.link:
                return lag.link
            members = {states.get(port) for port in lag.members}
            if UP in members:
                return "Up"
            return "Down" if members and members <= {DOWN, DISABLED} else ""

        return self.interfaces + [
            InterfaceEntry(
                port=lag.interface,
                link=bundle_link(lag),
                state=lag.state, duplex=lag.duplex, speed=lag.speed, tag="", pvid=lag.pvid,
                description=lag.name, untagged_vlan=lag.untagged_vlan, tagged_vlans=lag.tagged_vlans,
            )
            for lag in sorted(self.lags, key=lambda lag: int(lag.lag_id)) if lag.interface
        ]


@dataclass
class UnpolledSwitch:
    """A switch that was due to be polled but returned nothing."""
    host: str
    reason: str

    def __post_init__(self):
        # Includes older saved polls and the workspace's retry comparisons.
        self.reason = reviewed_reason(self.reason)


@dataclass
class Poll:
    """One polling run: the switches that answered and those that did not."""
    switches: list[ParsedSwitchData]
    unpolled: list[UnpolledSwitch] = field(default_factory=list)
    app_version: str = __version__      # parsing can differ between versions

    av_vlans: list[str] = field(default_factory=list)
    expect_querier: list[str] = field(default_factory=list)

    @property
    def taken_at(self) -> datetime:
        """When the first switch answered, with a UTC offset so polls sort correctly."""
        return min(switch.polled_at.astimezone() for switch in self.switches)
