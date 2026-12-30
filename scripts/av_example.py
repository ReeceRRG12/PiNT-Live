"""Replay a synthetic AV network through Live's normal job, parser and export paths.

Run from the project root with python -m scripts.av_example OUTPUT_DIRECTORY.
This module has no network session factory. All responses are invented.
"""

from argparse import ArgumentParser
from pathlib import Path
from threading import Event

from pint_live.av.report import analyse
from pint_live.core.polling import run_poll
from pint_live.core.workspace import Workspace
from pint_live.exporters.excel import export
from pint_live.saved_poll import save_poll

STAGE, CORE, BOOTH = "192.0.2.11", "192.0.2.12", "192.0.2.13"
VENDORS = {STAGE: "Cisco IOS", CORE: "Ruckus", BOOTH: "HP/Aruba"}


def stage(healthy):
    if healthy:
        classes = "\n".join(f"class-map match-any AV-{code}\n match dscp {code}\n!" for code in (34, 46, 56))
        actions = "\n".join(f" class AV-{code}\n  set dscp {code}" for code in (34, 46, 56))
    else:
        classes = "class-map match-any AUDIO\n match dscp af41 ef cs7\n!"
        actions = " class AUDIO\n  set dscp default"
    active = "192.0.2.2 v2 Gi1/0/3" if healthy else "None"
    return {
        "show version": "STAGE uptime is 2 hours\nCisco IOS XE Software, Version 17.12.1\ncisco C9300-24T (X86)",
        "show interfaces status": "\n".join(
            f"{port} connected trunk full 1000" for port in ("Gi1/0/1", "Gi1/0/2", "Gi1/0/3", "Po2")
        ),
        "show mac address-table": "20 0200.0000.0001 DYNAMIC Po2",
        "show privilege": "Current privilege level is 15",
        "show vlan brief": "20 Audio active\n30 Clock active",
        "show running-config": f"""Current configuration
hostname STAGE
enable secret 5 synthetic-config-marker
ip igmp snooping
ip igmp snooping vlan 20 querier
ip igmp snooping vlan 20 querier address 192.0.2.1
ip igmp snooping vlan 20 querier query-interval 125
!
{classes}
policy-map AUDIO-IN
{actions}
!
interface GigabitEthernet1/0/1
 channel-group 2 mode active
 service-policy input AUDIO-IN
!
interface GigabitEthernet1/0/2
 channel-group 2 mode active
 service-policy input AUDIO-IN
!
interface Port-channel2
 switchport mode trunk
 switchport trunk allowed vlan 20
!
interface GigabitEthernet1/0/3
 switchport mode trunk
 switchport trunk allowed vlan 20,30
!
end""",
        "show cdp neighbors detail": "Total cdp entries displayed : 0",
        "show lldp neighbors detail": """Local Intf: Gi1/0/1
Port id: 1/1/20
System Name: CORE
Enabled Capabilities: B
Local Intf: Gi1/0/3
Port id: 1
System Name: BOOTH
Enabled Capabilities: B""",
        "show etherchannel summary": "2 Po2(SU) LACP Gi1/0/1(P) Gi1/0/2(P)",
        "show ip igmp snooping": "\n".join(
            f"Vlan {v}:\n IGMP snooping : Enabled\n IGMPv2 immediate leave : Disabled" for v in (20, 30)
        ),
        "show ip igmp snooping querier detail": f"20 192.0.2.1 v2 Switch\n30 {active}",
        "show ip igmp snooping mrouter": "20 Po2(dynamic)",
        "show ip igmp snooping groups": "20 239.69.1.1 igmp v2 Po2, Gi1/0/3",
        "show policy-map interface": "\n".join(
            f"GigabitEthernet1/0/{i}\n Service-policy input: AUDIO-IN" for i in (1, 2)
        ),
        # Legacy MLS is not available on this simulated IOS XE platform.
        "show mls qos interface": "% Invalid input detected",
        "show mls qos interface queueing": "% Invalid input detected",
        "show mls qos maps dscp-output-q": "% Invalid input detected",
    }


def core(healthy):
    mode = "passive" if healthy else "disable-igmp-snoop"
    summary = "VL20: dft V2, vlan cfg passive, 1 grp, 0 (*G) cache, rtr ports," if healthy else "VL20 no snoop: disabled"
    return {
        "show version": "System Name: CORE\nHW: Stackable ICX7150-24P\nSW: Version 09.0.10h",
        "show interfaces brief": "\n".join(
            f"{port} Up Forward Full 1G 6 Yes 1 0 0200.0000.0002" for port in ("1/1/20", "1/1/21", "lg6")
        ),
        "show mac-address": "0200.0000.0003 lg6 Dynamic 20",
        "show lag": "",
        "show lldp neighbors detail": "Local port: 1/1/20\nSystem name: STAGE\nPort ID: GigabitEthernet1/0/1",
        "show fdp neighbors detail": "No entries found.",
        "show running-config": f"""lag STAGE dynamic id 6
 ports ethe 1/1/20 to 1/1/21
!
vlan 20 name Audio by port
 tagged lag 6
 multicast {mode}
!
interface lag 6
 trust dscp
!
end""",
        "show ip multicast": f"Version=2, Intervals: Query=125, Group Age=260\n{summary}",
        "show ip multicast group": ("VL20 : 1 groups, 1 group-port\n1 239.69.1.1 lg6 no no 250 EX 0"
                                    if healthy else "VL20 : 0 groups, 0 group-ports"),
        "show qos-tos": "DSCP-->Traffic-Class map: (DSCP = d1d2)\n" + "\n".join(
            f"{n//10} | " + " ".join(str(d//8) for d in range(n, min(n+10, 64))) for n in range(0, 64, 10)
        ),
        "show qos-profiles all": """bandwidth scheduling mechanism: mixed weighted priority with strict priority
Multicast Traffic
Profile qosp7+qosp6 : Priority7(Highest),6 Set as strict priority""",
    }


def booth(healthy):
    fast = "" if healthy else "   ip igmp forcedfastleave 1"
    active = "192.0.2.2" if healthy else "None"
    return {
        "show system": "System Name : BOOTH\nModel : Aruba 2930F\nSoftware revision : WC.16.10.0012",
        "show interfaces brief": "\n".join(f"{port} 1000T | No Yes Up 1000FDx 1000FDx" for port in ("1", "2")),
        "show mac-address": "MAC Address  Located on Port",
        "show running-config": f"""qos type-of-service diff-services
vlan 20
   name "Audio"
   tagged 1
   untagged 2
   ip igmp
{fast}
   exit
vlan 30
   name "Clock"
   tagged 1
   ip igmp
   exit""",
        "show ip igmp": f"""VLAN ID : 20
Querier Address : 192.0.2.1
Ports with multicast routers: 1
Active Group Addresses Type Expires Ports Reports Queries
239.69.1.1 Filter 0h 4m 3s 2 2 0
VLAN ID : 30
Querier Address : {active}""",
        "show ip igmp config": "20 Audio Yes No 2 125\n30 Clock Yes No 2 125",
        "show qos type-of-service": """Type of Service : Differentiated Services
Codepoint DSCP Policy | Priority
100010                | 5
101110                | 6
111000                | 7""",
        "show qos queue-config": "Queue Priority Memory %\n1 1-2 20\n2 0,3 20\n3 4-5 25\n4 6-7 35",
        "show bandwidth output": "Port Q1 Q2 Q3 Q4\n1 15 25 35 strict",
        "show lldp info remote-device": (
            "LocalPort | ChassisId                 PortId    PortDescr SysName\n"
            "1         | 00 11 22 33 44 55         Gi1/0/3   Gi1/0/3   STAGE"
        ),
    }


class Replay:
    base_prompt = "CORE"

    def __init__(self, responses):
        self.responses = responses
        self.commands = []

    def send_command(self, command, **kwargs):
        self.commands.append(command)
        answer = self.responses[command]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def send_command_timing(self, command, **kwargs):
        return self.send_command(command) + "\nCORE#"

    @staticmethod
    def strip_prompt(text):
        return text.removesuffix("\nCORE#")

    def disconnect(self):
        pass


def sample(healthy=False, replies=None, selected=None):
    replies = replies or {STAGE: stage(healthy), CORE: core(healthy), BOOTH: booth(healthy)}
    space = Workspace()
    for host, vendor in VENDORS.items():
        space.add(host, vendor)
    rows = {s.row_id for s in space.switches if selected is None or s.host in selected}
    jobs = space.start(selected=rows, av_vlans=("20", "30"), expect_querier=("20", "30"))

    def open_replay(target, device_type):
        return Replay(replies[target.host])

    *_, outcomes = run_poll(jobs, Event(), 1, open_replay, lambda *_: None, lambda _: None)
    space.finish(outcomes)
    return space.poll


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--healthy", action="store_true")
    args = parser.parse_args()
    poll = sample(args.healthy)
    if poll.unpolled:
        raise RuntimeError(f"Incomplete replay: {poll.unpolled}")
    stem = args.directory / ("AV-healthy" if args.healthy else "AV-example")
    print(export(poll, stem.with_suffix(".xlsx")))
    print(save_poll(poll, stem.with_suffix(".json")))
    for finding in analyse(poll).findings:
        print(" | ".join(finding.values))


if __name__ == "__main__":
    main()
