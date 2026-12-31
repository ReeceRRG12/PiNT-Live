"""All Cisco AV inputs are synthetic, including the commands that fail."""

import unittest

from pint_live.av.cisco_ios import COMMANDS, parse
from pint_live.collectors.cisco_ios import RawSwitchData
from pint_live.models import ParsedSwitchData
from pint_live.parsers.cisco_ios import parse as base_parse


def _evidence(config="", **outputs):
    return parse(ParsedSwitchData("192.0.2.14"), config, outputs)


def _link(policy, commands="service-policy input EDGE", **outputs):
    config = f"{policy}\n!\ninterface GigabitEthernet1/0/1\n {commands}\n!\nend"
    return _evidence(config, **outputs).qos["Gi1/0/1"]


class CiscoAVTests(unittest.TestCase):
    def test_a_device_without_a_name_does_not_spoil_the_neighbour_table(self):
        def read(name):
            data = ParsedSwitchData("192.0.2.14")
            gaps = parse(data, "", {"show lldp neighbors detail": f"""Local Intf: Gi1/0/7
Chassis id: 0200.0000.0701
Port id: 0200.0000.0701
Port Description - not advertised
{name}System Description - not advertised

Time remaining: 101 seconds

Total entries displayed: 1
"""}).gaps
            return data.neighbors, [gap for gap in gaps if gap.startswith("show lldp")]
        for name in ("System Name - not advertised\n", "System Name: not advertised\n", "System Name:\n"):
            with self.subTest(name=name):
                (entry,), gaps = read(name)
                self.assertEqual((entry.local_port, entry.issue, gaps), ("Gi1/0/7", "Incomplete neighbour report", []))
        for name in ("", "System Name: \x07?\n"):       # Cut or unreadable text.
            with self.subTest(name=name):
                self.assertTrue(read(name)[1])

    def test_igmp_configuration_is_separate_from_observed_state(self):
        config = """ip igmp snooping
no ip igmp snooping vlan 20
ip igmp snooping vlan 20 immediate-leave
ip igmp snooping vlan 20 mrouter interface GigabitEthernet1/0/2
ip igmp snooping querier
ip igmp snooping querier address 192.0.2.14
ip igmp snooping querier query-interval 90
end"""
        outputs = {
            "show ip igmp snooping": """Global IGMP Snooping configuration:
IGMP snooping : Enabled
Vlan 20:
IGMP snooping : Enabled
IGMPv2 immediate leave : Disabled
Last member query interval : 1000""",
            "show ip igmp snooping querier detail": """Vlan IP Address IGMP Version Port
20 192.0.2.1 v2 Gi1/0/1
Vlan 20:
IGMP switch querier status
 elected querier is 192.0.2.1 on port Gi1/0/1
 admin state : Enabled
 source IP address : 192.0.2.14
 query-interval (sec) : 60
 operational state : Non-Querier""",
            "show ip igmp snooping groups": "20 239.1.2.3 igmp v2 Gi1/0/1, Gi1/0/9",
            "show ip igmp snooping mrouter": "20 Gi1/0/1(dynamic), Po2(static)",
        }
        ev = _evidence(config, **outputs)
        self.assertFalse(ev.gaps)
        self.assertEqual(ev.igmp["*"].interval, "90 s")
        self.assertIn("192.0.2.14", ev.igmp["*"].querier)
        vlan = ev.igmp["20"]
        self.assertEqual((vlan.snooping, vlan.observed), ("Disabled", "Enabled"))
        self.assertEqual((vlan.fast_leave, vlan.observed_fast_leave), ("Enabled", "Disabled"))
        self.assertEqual((vlan.routers, vlan.observed_routers), ("Gi1/0/2", "Gi1/0/1, Po2"))
        self.assertEqual(vlan.active, "192.0.2.1")
        self.assertIn("192.0.2.14", vlan.querier)
        self.assertEqual((vlan.interval, vlan.observed_interval), ("60 s", ""))
        self.assertEqual(vlan.groups, ["239.1.2.3 (Gi1/0/1, Gi1/0/9)"])

    def test_querier_absence_needs_explicit_election_evidence(self):
        ev = _evidence(**{"show ip igmp snooping querier detail":
                         "Vlan 20:\noperational state : Non-Querier\nsource IP address : 0.0.0.0\n"
                         "Vlan 21:\nelected querier is none\nVlan 22:\nelected querier is 239.1.2.3"})
        self.assertEqual([ev.igmp[v].active for v in ("20", "21", "22")], ["", "None", ""])

    def test_policy_needs_an_attached_class_that_can_reach_priority_traffic(self):
        policy = """class-map match-any CLOCK
 match ip dscp cs7 ef
!
policy-map EDGE
 class CLOCK
  set dscp default"""
        for code in ("0", "default", "cs0"):
            qos = _link(policy.replace("default", code))
            self.assertEqual(qos.handling, "reset")
            self.assertIn("46/56", qos.reason)
            self.assertIn("DSCP 0", qos.policy)
        for match in ("match ip dscp cs1", "match access-group 1", "match cos 5",
                      "match dscp ef\n match access-group 5"):
            self.assertEqual(_link(policy.replace("match ip dscp cs7 ef", match)).handling, "unknown")
        self.assertEqual(_link(policy, "service-policy input NOT-EDGE").handling, "unknown")
        self.assertEqual(_link("no mls qos\n" + policy).handling, "unknown")
        multi = policy.replace("match ip dscp cs7 ef", "description Audio\n match dscp cs7\n match dscp ef")
        self.assertEqual(_link(multi).handling, "reset")
        self.assertEqual(_link(multi.replace("match-any", "match-all")).handling, "unknown")
        self.assertEqual(_link(policy, "mls qos trust dscp").handling, "preserve")

    def test_first_match_priority_classes_override_default(self):
        policy = """class-map match-any MEDIA
 match dscp ef cs7 af41
!
policy-map EDGE
 class MEDIA
  trust dscp
  priority level 1
 class class-default
  set ip dscp 0"""
        qos = _link(policy)
        self.assertEqual(qos.handling, "preserve")
        self.assertIn("priority level 1", qos.scheduling)
        self.assertEqual(_link("policy-map EDGE\n class class-default\n  set dscp 0").handling, "reset")
        self.assertEqual(_link(policy.replace("match dscp ef cs7 af41", "match access-group 1")).handling, "unknown")

    def test_template_platform_default_and_unknown_bindings(self):
        data = ParsedSwitchData("192.0.2.14", model="C9300-24T", firmware="17.12.3",
                                raw_outputs={"show privilege": "Current privilege level is 15"})
        config = """template BACKBONE
 auto qos trust dscp
!
interface Gi1/0/1
 source template BACKBONE
!
interface Gi1/0/2
 source template OTHER
!
interface Gi1/0/3
 switchport mode trunk
!
end"""
        qos = parse(data, config, {}).qos
        self.assertEqual(qos["*"].handling, "preserve")
        self.assertIn("default", qos["*"].trust)
        self.assertEqual(qos["Gi1/0/1"].handling, "preserve")
        self.assertIn("BACKBONE", qos["Gi1/0/1"].reason)
        self.assertEqual(qos["Gi1/0/2"].handling, "unknown")
        self.assertNotIn("Gi1/0/3", qos)
        self.assertNotIn("*", _evidence(config).qos)
        self.assertNotIn("*", parse(data, config.removesuffix("end"), {}).qos)

    def test_restricted_c9300_cannot_supply_default_trust_or_port_channel_vlans(self):
        config = "interface Port-channel2\n switchport mode trunk\n!\nend"
        for reply in ("Current privilege level is 15", "Current privilege level is 7", "% Invalid input", ""):
            with self.subTest(reply=reply):
                raw = RawSwitchData("192.0.2.14", interfaces_output="Gi1/0/1 connected trunk full 1000\n",
                                    version_output="Cisco IOS XE Software, Version 17.12.1\ncisco C9300-24T (X86)",
                                    privilege_output=reply, running_config_output=config)
                data = base_parse(raw)
                ev = parse(data, config, {"show etherchannel summary": "2 Po2(SU) LACP Gi1/0/1(P)"})
                bundle = data.lags[0]
                full = reply == "Current privilege level is 15"
                self.assertEqual((bundle.untagged_vlan, bundle.tagged_vlans),
                                 ("1", "All (1-4094)") if full else ("", ""))
                self.assertEqual("*" in ev.qos, full)

    def test_c9300_does_not_inherit_a_port_channel_only_reset(self):
        config = """policy-map AUDIO
 class class-default
  set dscp 0
!
interface Port-channel2
 service-policy input AUDIO
!
end"""
        data = ParsedSwitchData("192.0.2.14", model="C9300-24T", firmware="17.12.1")
        ev = parse(data, config, {})
        self.assertEqual(ev.qos["Po2"].handling, "unknown")
        self.assertIn("members", ev.gaps[0])
        data.firmware = "17.1.1"
        self.assertNotIn("*", parse(data, config, {}).qos)

    def test_trust_is_distinct_from_output_marking(self):
        qos = _link("policy-map EDGE\n class class-default\n  set dscp 0", "service-policy output EDGE", **{
            "show mls qos interface": "GigabitEthernet1/0/1\n trust state: trust dscp",
            "show policy-map interface": "GigabitEthernet1/0/1\n Service-policy output: EDGE",
        })
        self.assertEqual((qos.observed, qos.observed_policy), ("DSCP", "output EDGE"))
        self.assertEqual((qos.handling, qos.observed_handling), ("reset", ""))
        untrusted = _evidence(**{"show mls qos interface": "Gi1/0/1\n trust state: not trusted"})
        self.assertEqual(untrusted.qos["Gi1/0/1"].observed_handling, "unknown")

    def test_queue_map_and_scheduling(self):
        config = """mls qos srr-queue output dscp-map queue 2 threshold 3 46 56
interface GigabitEthernet1/0/1
 srr-queue bandwidth share 1 2 3 4
 priority-queue out
!
end"""
        table = "\n".join(f"{i} : " + " ".join(["02-03"] * (4 if i == 6 else 10)) for i in range(7))
        ev = _evidence(config, **{
            "show mls qos maps dscp-output-q": "Dscp-outputq-threshold map:\n" + table,
            "show mls qos interface queueing": "Gi1/0/1\n Egress Priority Queue :enabled\n"
                                               " Shared queue weights : 25 25 25 25",
        })
        self.assertFalse(ev.gaps)
        self.assertIn("46 56 → Q2 T3", ev.qos["*"].mapping)
        self.assertIn("0-63 → Q2 T3", ev.qos["*"].observed_mapping)
        self.assertIn("1 2 3 4", ev.qos["Gi1/0/1"].scheduling)
        self.assertIn("25 25 25 25", ev.qos["Gi1/0/1"].observed_scheduling)

    def test_logical_interface_keeps_vlans_and_every_member(self):
        config = """interface Port-channel5
 switchport mode trunk
 switchport trunk allowed vlan 20,40
 mls qos trust dscp
!
end"""
        for row in ("Po5 connected trunk full 2000\n", ""):
            raw = RawSwitchData("192.0.2.14", interfaces_output=row + "Gi1/0/1 connected trunk full 1000\n",
                                running_config_output=config)
            data = base_parse(raw)
            ev = parse(data, config, {
                "show etherchannel summary": "5 Po5(SU) LACP Gi1/0/1(P) Gi1/0/2(s)\n     Gi1/0/3(P)",
                "show lldp neighbors detail": """Local Intf: Gi1/0/1
Port id: 1/1/1
System Name: CORE
Enabled Capabilities: B, R
Management Addresses:
    IP: 192.0.2.1""",
                "show cdp neighbors detail": """Device ID: OTHER
Entry address(es):
  IP address: 192.0.2.2
Platform: cisco C9300, Capabilities: Switch
Interface: GigabitEthernet1/0/3, Port ID (outgoing port): GigabitEthernet1/0/4""",
            })
            self.assertFalse(ev.gaps)
            self.assertEqual([p.port for p in data.ports_and_lags], ["Gi1/0/1", "Po5"])
            self.assertEqual(data.lags[0].members, ["Gi1/0/1", "Gi1/0/2", "Gi1/0/3"])
            self.assertEqual(list(data.lags[0].member_states.values()), ["Up", "Suspended", "Up"])
            self.assertEqual(data.lags[0].tagged_vlans, "20, 40")
            self.assertEqual(ev.qos["Po5"].handling, "preserve")
            self.assertEqual({(n.local_port, n.remote_port, n.management_ip) for n in data.neighbors},
                             {("Gi1/0/1", "1/1/1", "192.0.2.1"), ("Gi1/0/3", "Gi1/0/4", "192.0.2.2")})

    def test_unknown_replies_and_unfinished_block_do_not_leak_data_or_trigger(self):
        config = """username example password test-secret
policy-map EDGE
 class class-default
  set dscp 0
!
interface Gi1/0/1
 description test-secret
 service-policy input EDGE"""
        ev = _evidence(config, **{command: "test-secret" for command in COMMANDS})
        self.assertNotIn("test-secret", repr(ev))
        self.assertEqual(len(ev.gaps), len(COMMANDS) + 1)
        self.assertNotIn("Gi1/0/1", ev.qos)
        self.assertTrue(all(c.startswith("show ") for c in COMMANDS))
