"""Create three offline polls for Multicast groups using the VLAN example's map."""

from argparse import ArgumentParser
from pathlib import Path

from pint_live.av.models import Evidence, Igmp
from pint_live.models import InterfaceEntry, Poll
from pint_live.saved_poll import save_poll
from scripts.vlan_example import sample as vlan_sample

CASES = ("shared", "legacy", "ordinary")
GROUP = "239.20.0.1"


def sample(case="shared") -> Poll:
    if case not in CASES:
        raise ValueError(f"Unknown multicast example {case!r}")
    poll = vlan_sample()
    stage, core, hall = poll.switches
    for port, vid in (("Gi1/0/9", "20"), ("Gi1/0/10", "30")):
        vlan = next(v for v in hall.vlans if v.vlan_id == vid)
        vlan.untagged_ports.append(port)
        hall.interfaces.append(InterfaceEntry(
            port, "Up", "Forward", "Full", "1G", "No", vid, untagged_vlan=f"{vid} ({vlan.name})",
        ))
    if case == "ordinary":
        return poll

    poll.av_vlans = ["20", "30"]
    if case == "legacy":
        # Simulate a saved poll with partial coverage and a string of unknown layout.
        poll.app_version = "1.8.0"
        poll.switches = [stage]
        stage.neighbors.clear()
        stage.av = Evidence(vendor="Cisco IOS", igmp={
            "20": Igmp(groups=[f"{GROUP} (ports unknown)", "unresolved entry on Gi1/0/1"]),
        })
        return poll

    poll.expect_querier = ["20", "30"]
    for switch in poll.switches:
        switch.av = Evidence(vendor="Cisco IOS", igmp={
            "20": Igmp(snooping="Enabled", observed="Enabled", active="192.0.2.20"),
            "30": Igmp(snooping="Enabled", observed="Enabled", active="192.0.2.30"),
        })
    stage.av.gaps.append("show ip igmp snooping groups refused, unsupported or incomplete")

    # Two reports on the same logical uplink reveal one member port at Core.
    # The two downstream ports are known only from Hall's own evidence.
    core.av.igmp["20"].groups = [f"{GROUP} (Po7)", f"{GROUP} (Po7)"]
    core.av.igmp["20"].observed_routers = "Gi1/0/1"
    hall.av.igmp["20"].groups = [f"{GROUP} (Gi1/0/8, Gi1/0/9)"]
    hall.av.igmp["20"].observed_routers = "Po7"

    core.av.igmp["30"].groups = ["None"]
    hall.av.igmp["30"].groups = [f"(192.0.2.7, {GROUP}) on Gi1/0/10"]
    return poll


def write(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    for case in CASES:
        save_poll(sample(case), folder / f"{case}.json")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    write(parser.parse_args().directory)
