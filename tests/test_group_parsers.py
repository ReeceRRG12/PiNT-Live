"""Synthetic replies from the existing AV reads. No switch sessions."""

import unittest

from pint_live.av import cisco_ios, hp_aruba, ruckus
from pint_live.models import ParsedSwitchData


def _parse(driver, text):
    command = {
        cisco_ios: "show ip igmp snooping groups",
        ruckus: "show ip multicast group",
        hp_aruba: "show ip igmp",
    }[driver]
    return driver.parse(ParsedSwitchData("192.0.2.1"), "", {command: text})


class GroupParserTests(unittest.TestCase):
    def test_cisco_wrapped_port_lists_keep_vlan_and_source(self):
        av = _parse(cisco_ios, """Vlan Group Type Version Port List
20 239.20.0.1 igmp v2 GigabitEthernet1/0/8,
                       Gi1/0/9, Gi1/0/8,
                       Port-channel7
30 (192.0.2.7, 239.20.0.1) igmp v3
                       Gi1/0/10
Vlan 40: 0 groups
50 (*, 239.20.0.1) igmp v3 Po5
""")
        self.assertFalse(av.gaps)
        self.assertEqual(av.igmp["20"].groups, ["239.20.0.1 (Gi1/0/8, Gi1/0/9, Po7)"])
        self.assertEqual(av.igmp["30"].groups, ["(192.0.2.7, 239.20.0.1) on Gi1/0/10"])
        self.assertEqual(av.igmp["40"].groups, ["None"])
        self.assertEqual(av.igmp["50"].groups, ["(*, 239.20.0.1) on Po5"])

    def test_cisco_incomplete_and_untrusted_fields_break_continuations(self):
        av = _parse(cisco_ios, """20 239.1.1.1 igmp v2 Po7,
Vlan unreadable
                       Gi1/0/9
30 239.1.1.1 igmp v2 private-token1
40 (192.0.2.4, 239.1.1.1) igmp v3
4095 239.1.1.1 igmp v2 Po2
50 (239.1.1.9, 239.1.1.1) igmp v3 Gi1/0/4
60 192.0.2.3 igmp v2 Gi1/0/2
70 (127.0.0.1, 239.1.1.1) igmp v3 Po1
80 (0.1.1.1, 239.1.1.1) igmp v3 Po3""")
        self.assertEqual(av.gaps, ["show ip igmp snooping groups incomplete or no recognised entries"])
        self.assertEqual(set(av.igmp), {"20", "30", "40"})
        self.assertEqual(av.igmp["20"].groups, ["239.1.1.1 (Po7)"])
        self.assertEqual(av.igmp["30"].groups, ["239.1.1.1 (ports unknown)"])
        self.assertEqual(av.igmp["40"].groups, ["(192.0.2.4, 239.1.1.1)"])
        self.assertNotIn("private-token", repr(av))

    def test_fastiron_continuations_and_distinct_group_counts(self):
        av = _parse(ruckus, """VL20 : 1 groups, 2 group-ports
  group p-port ST QR life mode source
1 239.20.0.1 e1/1/2 no no 120 IN 192.0.2.7
             lg6 no yes 120 EX 192.0.2.8
VL30 : 1 group
1 239.20.0.1
             e1/1/8 no no 120 EX 0
2            e1/1/9 no no 120 EX 0
""")
        self.assertFalse(av.gaps)
        self.assertEqual(av.igmp["20"].groups, [
            "(192.0.2.7, 239.20.0.1) on 1/1/2", "239.20.0.1 excluding 192.0.2.8 on lg6",
        ])
        self.assertEqual(av.igmp["30"].groups, ["239.20.0.1 on 1/1/8", "239.20.0.1 on 1/1/9"])
        self.assertNotIn("(192.0.2.8,", repr(av))

    def test_fastiron_missing_port_and_invalid_heading_do_not_create_members(self):
        av = _parse(ruckus, """VL20 : 1 groups, 1 group-port
1 239.20.0.1
VLunknown
     e1/1/1 no no 100 EX 0
VL30 : 1 group, 0 group-ports
VL40 : 0 groups, 0 group-ports
VL0 : 1 group
1 239.1.1.1 e1/1/1""")
        self.assertEqual(av.gaps, ["show ip multicast group incomplete or unrecognised"])
        self.assertEqual(set(av.igmp), {"20", "30", "40"})
        self.assertEqual(av.igmp["20"].groups, ["239.20.0.1"])
        self.assertEqual(av.igmp["30"].groups, [])
        self.assertEqual(av.igmp["40"].groups, ["None"])

    def test_hp_wrapped_ports_empty_table_and_tracking_only_status(self):
        av = _parse(hp_aruba, """VLAN ID : 20
Querier Address : 192.0.2.2
Ports with multicast routers: A4
Active Group Addresses Type Expires Ports Reports Queries
239.20.0.1 Filter 0h 1m 4s Trk1,
                           A2-A3, B1 4 1
VLAN ID : 30
Active Group Addresses Tracking Vers Mode Uptime Expires
239.20.0.1 Yes 3 EXC 0h 1m 9s 0h 2m 3s
VLAN ID : 40
Active Group Addresses : None
VLAN ID : 50
Active Group Addresses Type Expires Ports Reports Queries
""")
        self.assertFalse(av.gaps)
        self.assertEqual(av.igmp["20"].groups, ["239.20.0.1 on Trk1,A2-A3,B1"])
        self.assertEqual(av.igmp["20"].observed_routers, "A4")
        self.assertEqual(av.igmp["30"].groups, ["239.20.0.1"])
        self.assertEqual(av.igmp["40"].groups, ["None"])
        self.assertFalse(av.igmp["50"].groups)

    def test_hp_bad_header_ends_scope_and_incomplete_list_stays_unknown(self):
        av = _parse(hp_aruba, """VLAN ID : 20
Querier Address : None
Active Group Addresses Type Expires Ports Reports Queries
239.20.0.1 Filter 0h 1m 4s A1,
VLAN ID : unreadable
Active Group Addresses Type Expires Ports Reports Queries
239.20.0.2 Filter 0h 1m 4s Trk2 7 0
""")
        self.assertEqual(av.gaps, ["show ip igmp group table incomplete or unrecognised"])
        self.assertEqual(av.igmp["20"].groups, ["239.20.0.1"])
        self.assertNotIn("unreadable", repr(av))

    def test_unscoped_or_unrecognised_output_never_implies_empty_vlans(self):
        for driver in (cisco_ios, ruckus, hp_aruba):
            with self.subTest(driver=driver):
                av = _parse(driver, "0 groups\nprivate-token")
                self.assertFalse(av.igmp)
                self.assertTrue(av.gaps)
                self.assertNotIn("private-token", repr(av))
