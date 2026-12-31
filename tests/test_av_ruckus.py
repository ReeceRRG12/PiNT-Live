"""Synthetic FastIron command replies. No connection to a switch."""

import unittest

from pint_live.av.ruckus import COMMANDS, parse
from pint_live.models import LagEntry, ParsedSwitchData


class FastIronAvTests(unittest.TestCase):
    def setUp(self):
        self.data = ParsedSwitchData("192.0.2.1", lags=[LagEntry("6", interface="lg6")])

    def test_local_querier_settings_and_router_ports_do_not_prove_an_election(self):
        config = """
ip multicast active
ip multicast query-interval 100
vlan 20 name AV by port
 multicast passive
 multicast querier-address 192.0.2.11
 multicast router-port ethernet 1/1/2 to 1/1/3 lag 6
 multicast fast-leave-v2
!
vlan 30 by port
 multicast disable-igmp-snoop
!
"""
        summary = """
Version=2, Intervals: Query=120, Group Age=250, Max Resp=10, Other Qr=245,
VL20: dft V2, vlan cfg passive, 1 grp, 0 (*G) cache, rtr ports,
    router ports: e1/1/3(211) 192.0.2.4, lg6(102) 192.0.2.5,
My Query address: 192.0.2.11 (configured)
VL30 no snoop: no global or local config
VL40: dft V2, glb cfg active, 0 grp, 0 (*G) cache, no rtr port,
My Query address: None
"""
        groups = """
VL20 : 1 groups, 2 group-ports
      group         p-port  ST   QR  life  mode   source
1     239.69.1.4    e1/1/2  no   no  260   EX     0
2     239.69.1.4    lg6     no   yes 120   EX     0
"""
        av = parse(self.data, config, {"show ip multicast": summary, "show ip multicast group": groups})
        self.assertFalse(av.gaps)
        default, vlan, off, other = (av.igmp[v] for v in ("*", "20", "30", "40"))
        self.assertEqual((default.querier, default.interval, default.observed_interval), ("Active", "100 s", "120 s"))
        self.assertEqual((vlan.snooping, vlan.observed, vlan.fast_leave), ("Enabled", "Enabled", "Enabled"))
        self.assertEqual((vlan.querier, vlan.active), ("Passive (192.0.2.11)", ""))
        self.assertEqual((vlan.routers, vlan.observed_routers), ("1/1/2, 1/1/3, lg6", "1/1/3, lg6"))
        self.assertEqual(vlan.groups, ["239.69.1.4 on 1/1/2", "239.69.1.4 on lg6"])
        self.assertEqual((off.snooping, off.observed), ("Disabled", "Disabled"))
        self.assertEqual((other.observed, other.observed_routers, other.active), ("Enabled", "None", ""))

    def test_explicit_remote_querier_and_partial_group_table(self):
        summary = """
VL20: dft V2, vlan cfg active, 1 grp, 0 (*G) cache, rtr ports,
    router ports: lg6(190) 192.0.2.10,
    My Query address: 192.0.2.11 (ve/loopback)
    lg6 has 0 grp, non-QR (QR=192.0.2.10, age=80, mrt=100), default V2 trunk
"""
        groups = """
VL20 : 1 groups, 2 group-ports
1     239.69.1.4    e1/1/2  no   no  260   EX     0
VL40 : 0 groups, 0 group-ports
"""
        av = parse(self.data, "", {"show ip multicast": summary, "show ip multicast group": groups})
        self.assertEqual(av.igmp["20"].active, "192.0.2.10")
        self.assertFalse(av.igmp["20"].querier)
        self.assertEqual(av.igmp["20"].groups, ["239.69.1.4 on 1/1/2"])
        self.assertEqual(av.igmp["40"].groups, ["None"])
        self.assertEqual(av.gaps, ["show ip multicast group incomplete or unrecognised"])

    def test_a_heading_can_end_with_tracking_enabled(self):
        table = """VL70 : 2 groups, 2 group-port, tracking_enabled
    group         p-port  ST   QR   life mode source
1   226.1.1.1     1/1/33  yes  yes  120  EX   0
2   224.1.1.2     1/1/35  yes  yes  120  EX   0"""
        for text in (table, table.replace(", tracking_enabled", "")):
            av = parse(self.data, "", {"show ip multicast": "VL70: dft V3, vlan cfg passive",
                                       "show ip multicast group": text})
            self.assertEqual(av.igmp["70"].groups, ["226.1.1.1 on 1/1/33", "224.1.1.2 on 1/1/35"])
            self.assertNotIn("show ip multicast group incomplete or unrecognised", av.gaps)

    def test_edge_only_fast_leave_cannot_be_assumed_on_uplinks(self):
        av = parse(self.data, "vlan 20 by port\n multicast fast-leave-v2 edge-ports\n!", {})
        self.assertEqual(av.igmp["20"].fast_leave, "Edge ports only")
        self.assertIn("Edge status unknown", av.gaps[0])

    def test_priority_classification_is_distinct_from_remarking(self):
        config = """
interface ethernet 1/1/2
 trust dscp
!
interface ethernet1/1/3
 no trust dscp
!
interface ethernet 1/1/4
 ip dscp-remark 24
!
interface lag 6
 ip dscp-remark 0
 trust dscp
!
interface ethernet 1/1/5
 ip access-group private-name in
 ip dscp-remark 0
!
interface ethernet 1/1/6
 port-name private-name
!
"""
        av = parse(self.data, config, {})
        self.assertEqual(av.qos["1/1/2"].handling, "preserve")
        self.assertEqual(av.qos["1/1/3"].handling, "unknown")
        self.assertEqual(av.qos["1/1/4"].handling, "unknown")
        self.assertEqual((av.qos["lg6"].handling, av.qos["lg6"].trust), ("reset", "DSCP"))
        self.assertIn("best effort", av.qos["lg6"].reason)
        self.assertEqual(av.qos["1/1/5"].handling, "unknown")
        self.assertIn("ACL", av.qos["1/1/5"].reason)
        self.assertFalse(av.qos["1/1/6"].handling)
        self.assertNotIn("private-name", str(av))

    def test_separate_configured_and_observed_mapping_and_scheduler(self):
        config = "qos-tos map dscp-priority 46 56 to 7\nqos mechanism strict\n"
        table = "DSCP-->Traffic-Class map: (DSCP = d1d2)\n" + "\n".join(
            f"{n//10} | " + " ".join(str(d//8) for d in range(n, min(n + 10, 64)))
            for n in range(0, 64, 10)
        ) + "\nTraffic-Class-->802.1p-Priority map\n0 | 7\n"
        profiles = """
bandwidth scheduling mechanism: mixed weighted priority with strict priority
Multicast Traffic
Profile qosp7+qosp6 : Priority7(Highest),6 Set as strict priority
Profile qosp5       : Priority5            bandwidth requested  30% calculated  30%
"""
        av = parse(self.data, config, {"show qos-tos": table, "show qos-profiles all": profiles})
        self.assertFalse(av.gaps)
        qos = av.qos["*"]
        self.assertEqual(qos.mapping, "DSCP 46 → TC7, 56 → TC7")
        self.assertIn("40-47 → TC5", qos.observed_mapping)
        self.assertIn("56-63 → TC7", qos.observed_mapping)
        self.assertEqual(qos.scheduling, "Strict priority")
        self.assertIn("Multicast Q7+Q6 strict", qos.observed_scheduling)
        self.assertIn("Multicast Q5 30%", qos.observed_scheduling)
        self.assertFalse(qos.observed_handling)

    def test_unknown_replies_and_partial_maps_are_not_health_evidence(self):
        outputs = dict.fromkeys(COMMANDS, "unknown format with confidential data")
        outputs["show qos-tos"] = "DSCP-Priority map: (dscp = d1d2)\n4 | 5 5 5 5 5 5"
        av = parse(self.data, "", outputs)
        self.assertEqual(len(av.gaps), len(COMMANDS))
        self.assertFalse(av.igmp or av.qos)
        self.assertNotIn("confidential", str(av))
