"""Synthetic ProVision and ArubaOS-Switch fixtures. No switch sessions."""

import unittest

from pint_live.av import hp_aruba
from pint_live.av.report import analyse, FAULT
from pint_live.collectors.hp_aruba import RawSwitchData
from pint_live.models import Poll
from pint_live.parsers.hp_aruba import parse

_CONFIG = """qos type-of-service diff-services
trunk A1-A2 trk1 lacp
vlan 110
   tagged Trk1
   ip igmp
   ip igmp fastleave Trk1
   no ip igmp querier
   ip igmp query interval 60
   exit
"""

_OUTPUTS = {
    "show ip igmp": """IGMP Service Protocol Info
Total VLANs with IGMP enabled : 1
VLAN ID : 110
IGMP version : 2
Querier Address : 192.0.2.1
Querier Port : Trk1
Querier Expiration Time : 0h 0m 42s
Ports with multicast routers: Trk1
Active Group Addresses Type Expires Ports Reports Queries
239.3.2.1 Filter 0h 1m 4s Trk1 2 0
""",
    "show ip igmp config": """VLAN ID VLAN Name IGMP Enabled Querier Allowed IGMP Version Querier Interval
110 Audio 1 Yes No 2 60
120 Reserved No Yes 2 125
""",
    "show qos type-of-service": """Type of Service : Differentiated Services
Codepoint DSCP Policy | Priority
100010                | 4
101110                | 6
111000                | 7
""",
    "show qos queue-config": """Queue Priority Memory %
1 1-2 20
2 0,3 20
3 4-5 25
4 6-7 35
""",
    "show bandwidth output": """Port Q1 Q2 Q3 Q4
Trk1 15 25 35 strict
A3 Disabled
""",
    "show lldp info remote-device": """LocalPort | ChassisId                 PortId PortDescr SysName
A1        | 02 ab 01 02 03 04         Gi1/1  AV Link   CORE
A2        | 02 ab 01 02 03 04         Gi1/2  AV Link   CORE
""",
}


def _switch(config=_CONFIG, outputs=None):
    switch = parse(RawSwitchData(
        host="192.0.2.2", system_output="System Name : EDGE",
        interfaces_output="".join(f"{port} 1000T | No Yes Up 1000FDx\n" for port in ("A1-Trk1", "A2-Trk1", "A3")),
        running_config_output=config,
    ))
    switch.av = hp_aruba.parse(switch, config, _OUTPUTS if outputs is None else outputs)
    return switch


class ProCurveTests(unittest.TestCase):
    def test_high_priority_column_is_not_read_as_igmp_enabled(self):
        # The layout in HP's 2510G and ArubaOS-Switch guides, on one line and wrapped.
        headings = ("  VLAN ID    VLAN NAME    IGMP Enabled Forward with High Priority Querier\n",
                    "                          IGMP     Forward with   Querier\n"
                    "  VLAN ID    VLAN NAME    Enabled  High Priority  Allowed\n")
        for heading in headings:
            with self.subTest(heading=heading):
                evidence = hp_aruba.Evidence()
                hp_aruba._igmp_config(" IGMP Service\n\n" + heading + """  ---------- ------------ ------------ ----------- -------
  1          DEFAULT_VLAN Yes          No          No
  22         VLAN-2       Yes          Yes         Yes
  33         VLAN-3       No           No          No
""", evidence)
                self.assertEqual({vid: (i.snooping, i.querier) for vid, i in evidence.igmp.items()}, {
                    "1": ("Enabled", "Disabled"), "22": ("Enabled", "Enabled"), "33": ("Disabled", "Disabled")})
                self.assertEqual(evidence.gaps, [])

    def test_config_and_election_are_separate(self):
        self.assertEqual(set(_OUTPUTS), set(hp_aruba.COMMANDS))
        switch = _switch()
        self.assertFalse(switch.av.gaps)
        audio = switch.av.igmp["110"]
        self.assertEqual((audio.snooping, audio.observed), ("Enabled", "Enabled"))
        self.assertEqual((audio.querier, audio.active), ("Disabled", "192.0.2.1"))
        self.assertEqual((audio.interval, audio.observed_interval), ("60 s", ""))
        self.assertEqual(audio.observed_routers, "Trk1")
        self.assertEqual(audio.groups, ["239.3.2.1 on Trk1"])
        other = switch.av.igmp["120"]
        self.assertEqual((other.snooping, other.querier, other.observed, other.active), ("Disabled", "Enabled", "", ""))
        self.assertEqual([(n.local_port, n.remote_port, n.device_id) for n in switch.neighbors],
                         [("A1", "Gi1/1", "CORE"), ("A2", "Gi1/2", "CORE")])

    def test_forced_leave_is_not_the_automatic_single_client_optimisation(self):
        for command, expected in [("fastleave", []), ("forcedfastleave", ["Fast leave on a shared port"])]:
            switch = _switch(_CONFIG.replace("fastleave", command))
            report = analyse(Poll([switch], av_vlans=["110"]))
            self.assertEqual([f.check for f in report.findings if f.level == FAULT], expected)

    def test_older_config_table_and_v3_group_without_ports(self):
        switch = _switch("", {
            "show ip igmp config": "110 Audio Yes Yes 125",
            "show ip igmp": """VLAN ID : 110
Querier Address [this switch] : 192.0.2.2
Active Group Addresses Tracking Vers Mode Uptime Expires
239.2.1.1 Yes 3 EXC 0h 1m 9s 0h 2m 3s
VLAN ID : 120
Querier Address : None
""",
        })
        audio = switch.av.igmp["110"]
        self.assertEqual((audio.interval, audio.active, audio.groups), ("125 s", "192.0.2.2", ["239.2.1.1"]))
        self.assertEqual(switch.av.igmp["120"].active, "None")

    def test_a_switch_that_names_itself_as_the_querier_or_finds_none(self):
        """ProCurve uses these words where later versions show an address or None."""
        for config, words, active in (
            ("vlan 110\n   ip address 192.0.2.20 255.255.255.0\n   exit\n", "This switch is Querier", "192.0.2.20"),
            ("vlan 110\n   ip address dhcp-bootp\n   exit\n", "This switch is Querier", "This switch"),
            ("vlan 120\n   ip address 192.0.2.20/24\n   exit\n", "This switch is Querier", "This switch"),
            ("", "No Querier detected yet", "None"),
            ("", "Something else", ""),
        ):
            with self.subTest(words=words, config=config):
                switch = _switch(config, {"show ip igmp": f"VLAN ID : 110\nQuerier Address : {words}"})
                self.assertEqual(switch.av.igmp["110"].active, active)
                self.assertEqual(bool(switch.av.gaps), not active)
        poll = Poll([_switch(outputs={**_OUTPUTS, "show ip igmp": "VLAN ID : 110\nQuerier Address : No Querier detected yet"})],
                    av_vlans=["110"], expect_querier=["110"])
        self.assertIn((FAULT, "No active querier seen"), [(f.level, f.check) for f in analyse(poll).findings])

    def test_queue_and_bandwidth_tables_are_settings_not_observed_traffic(self):
        qos = _switch().av.qos
        self.assertEqual(qos["*"].handling, "preserve")
        self.assertEqual(qos["*"].observed_handling, "")
        self.assertIn("DSCP 46 to 802.1p 6 to Q4", qos["*"].mapping)
        self.assertIn("Q4 strict", qos["Trk1"].scheduling)
        self.assertIn("disabled", qos["A3"].scheduling)
        qos = _switch(outputs={**_OUTPUTS, "show qos queue-config": "Queue Priority\n1 0-3\n2 4-7"}).av.qos
        self.assertIn("DSCP 56 to 802.1p 7 to Q2", qos["*"].mapping)

    def test_active_diff_services_remark_and_dormant_policy(self):
        policy = "qos type-of-service diff-services ef dscp cs0\n"
        config = "qos type-of-service diff-services\n" + policy
        self.assertEqual(_switch(config, {}).av.qos["*"].handling, "reset")
        self.assertEqual(_switch("no qos type-of-service\n" + policy, {}).av.qos["*"].handling, "unknown")
        self.assertEqual(_switch("qos dscp-map ef priority 7\n", {}).av.qos["*"].handling, "")
        active = _OUTPUTS["show qos type-of-service"].replace("101110                | 6", "101110 000000 | 0")
        switch = _switch(outputs={**_OUTPUTS, "show qos type-of-service": active})
        report = analyse(Poll([switch], av_vlans=["110"]))
        faults = [f for f in report.findings if f.level == FAULT]
        self.assertEqual(len(faults), 1)
        self.assertIn("DSCP 46 to 0", faults[0].evidence)

    def test_competing_classifier_blocks_inheritance_without_disclosing_config(self):
        config = _CONFIG + """interface trk1
   qos dscp 0
   exit
interface A3
   service-policy hidden-name in
   exit
snmp-server community "secret-name"
"""
        switch = _switch(config)
        self.assertEqual(switch.av.qos["Trk1"].handling, "unknown")
        self.assertEqual(switch.av.qos["A3"].handling, "unknown")
        self.assertNotIn("hidden-name", repr(switch.av))
        self.assertNotIn("secret-name", repr(switch.av))

    def test_policy_conflicts_are_not_promoted_to_resets(self):
        config = _CONFIG + "qos type-of-service diff-services ef dscp cs0\n"
        switch = _switch(config)
        self.assertEqual(switch.av.qos["*"].handling, "unknown")
        self.assertTrue(switch.av.gaps)
        switch = _switch(_CONFIG.replace("   tagged Trk1", "   tagged Trk1\n   qos dscp 0"))
        self.assertEqual(switch.av.qos["Trk1"].handling, "unknown")
        self.assertIn("VLAN 110", switch.av.qos["Trk1"].policy)

    def test_incomplete_information_cannot_prove_disabled_or_absent(self):
        outputs = {cmd: "other layout" for cmd in hp_aruba.COMMANDS}
        outputs["show ip igmp"] = "VLAN ID : 110\nQuerier Address : 0.0.0.0"
        outputs["show lldp info remote-device"] = _OUTPUTS["show lldp info remote-device"].replace("CORE", "CO...")
        switch = _switch("", outputs)
        for command in outputs:
            self.assertTrue(any(gap.startswith(command + " ") for gap in switch.av.gaps), command)
        self.assertEqual(switch.av.igmp["110"].active, "")
        self.assertEqual(switch.av.igmp["110"].snooping, "")
        self.assertEqual([n.local_port for n in switch.neighbors], ["A1", "A2"])
        self.assertTrue(all(n.issue and not n.device_id for n in switch.neighbors))
