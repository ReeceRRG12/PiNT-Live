"""Create six synthetic polls for VLAN 20 from Stage Gi1/0/1 to Hall Gi1/0/8."""

from argparse import ArgumentParser
from datetime import datetime, timezone
from pathlib import Path

from pint_live.models import (
    InterfaceEntry, LagEntry, NeighborEntry, ParsedSwitchData, Poll, UnpolledSwitch, VlanEntry,
)
from pint_live.saved_poll import save_poll

CASES = ("consistent", "missing-tag", "native-mismatch", "loop", "blocked-member", "unreadable")


def _switch(number, name):
    return ParsedSwitchData(
        f"192.0.2.{number}", name, polled_at=datetime(2026, 12, 30, 11, 0, number, tzinfo=timezone.utc),
        vlans=[VlanEntry("1", "Default"), VlanEntry("20", "Production"), VlanEntry("30", "Control")],
    )


def _port(switch, port, *, access=False):
    native = "20" if access else "1"
    switch.interfaces.append(InterfaceEntry(
        port, "Up", "Forward", "Full", "1G", "No" if access else "Yes", native,
        untagged_vlan="20 (Production)" if access else "1 (Default)",
        tagged_vlans="" if access else "20 (Production), 30 (Control)",
    ))
    for vlan in switch.vlans:
        if vlan.vlan_id == native:
            vlan.untagged_ports.append(port)
        elif not access:
            vlan.tagged_ports.append(port)


def _bundle(switch, case):
    # The parent supplies all VLAN evidence. Each member has its own link and forwarding state.
    members = ["Gi1/0/23", "Gi1/0/24"]
    for port in members:
        blocked = case == "blocked-member" and port == members[1]
        switch.interfaces.append(InterfaceEntry(
            port, "Up", "Blocking" if blocked else "Forward", "Full", "1G", "", "",
        ))
    native = "99" if case == "native-mismatch" else "1"
    if native == "99":
        switch.vlans.append(VlanEntry("99", "Management"))
    tagged = ["30"] if case == "missing-tag" else ["20", "30"]
    for vlan in switch.vlans:
        if vlan.vlan_id == native:
            vlan.untagged_lags.append("7")
        if vlan.vlan_id in tagged:
            vlan.tagged_lags.append("7")
    switch.lags.append(LagEntry(
        "7", interface="Po7", deployed=True, members=members, link="Up", state="Forward", pvid=native,
        untagged_vlan=f"{native} ({switch.vlan_names[native]})",
        tagged_vlans=", ".join(f"{vid} ({switch.vlan_names[vid]})" for vid in tagged),
    ))


def _link(left, local, right, remote):
    for source, near, peer, far in ((left, local, right, remote), (right, remote, left, local)):
        source.neighbors.append(NeighborEntry(
            "LLDP", near, peer.hostname, peer.host, far, port_id=far, port_source="Port ID (interface name)",
        ))


def sample(case="consistent") -> Poll:
    if case not in CASES:
        raise ValueError(f"Unknown VLAN example {case!r}")
    stage, core, hall = _switch(1, "Stage"), _switch(2, "Core"), _switch(3, "Hall")
    _port(stage, "Gi1/0/1", access=True)
    _port(stage, "Gi1/0/24")
    _port(core, "Gi1/0/1")
    _port(hall, "Gi1/0/8", access=True)
    _bundle(core, "consistent")
    _bundle(hall, case)
    _link(stage, "Gi1/0/24", core, "Gi1/0/1")
    _link(core, "Po7", hall, "Po7")
    if case == "loop":
        _port(stage, "Gi1/0/22")
        _port(hall, "Gi1/0/22")
        _link(stage, "Gi1/0/22", hall, "Gi1/0/22")
    if case == "unreadable":
        # Only the neighbours' reports survive. Core supplied no configuration or return reports.
        return Poll([stage, hall], [UnpolledSwitch(core.host, "Timed out")])
    return Poll([stage, core, hall])


def write(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    for case in CASES:
        save_poll(sample(case), folder / f"{case}.json")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    write(parser.parse_args().directory)
