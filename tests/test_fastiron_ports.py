import unittest

from pint_live.models import ParsedSwitchData
from pint_live.parsers import ruckus


class FastIronPortsTests(unittest.TestCase):
    def test_fastiron_age(self):
        data = ParsedSwitchData("lab")
        ruckus._parse_mac_table("MAC Address Port Age VLAN Type\n0200.0000.0042 1/2 0 42", data)
        self.assertEqual(data.mac_table[0].entry_type, "")

    def test_fastiron_ports(self):
        data = ParsedSwitchData("lab")
        ruckus._parse_interfaces("7 Up Forward Full 1G None Yes 42 0 0200.0000.0001 Studio", data)
        self.assertEqual([(p.port, p.link) for p in data.interfaces], [("7", "Up")])
        ruckus._parse_running_config("vlan 42 name Studio by port\n tagged ethe 7 to 8 lag 3", data)
        self.assertEqual(data.vlans[0].tagged_ports, ["7", "8"])
        self.assertEqual(data.vlans[0].tagged_lags, ["3"])

    def test_partial_port_tokens_are_not_ports(self):
        for text in ("ethe 7x", "ethe 7.3", "ethe 7 to 8x", "ethe 1/1/8.9", "lag 7"):
            with self.subTest(text=text):
                self.assertEqual(ruckus._parse_port_list(text), [])

    def test_ambiguous_ports(self):
        data = ParsedSwitchData("lab")
        line = "1/1/9 Up Forward Full 1G None Yes 42 0 0200.0000.0001"
        ruckus._parse_interfaces(line + "\n" + line.replace("Up", "ERR-DIS"), data)
        self.assertTrue(any(w.startswith("show interfaces brief") for w in data.warnings))
        self.assertFalse(data.interfaces)

    def test_shifted_fastiron(self):
        data = ParsedSwitchData("lab")
        ruckus._parse_interfaces("1/1/7 Up Forward Full 1G extra None Yes 42 0 0200.0000.0001", data)
        self.assertFalse(data.interfaces)
        self.assertTrue(data.warnings)

    def test_comma_separated_ethernet_members_keep_their_boundaries(self):
        listed = "ethe 1/1/1,1/1/2, ethe 1/1/4 to 1/1/5"
        self.assertEqual(ruckus._parse_port_list(listed), ["1/1/1", "1/1/2", "1/1/4", "1/1/5"])
        self.assertEqual(ruckus._parse_port_list("ethe 7, ethe 8x, lag 4"), ["7"])
        data = ParsedSwitchData("lab")
        ruckus._parse_lag_output('=== LAG "A" ID 6 (dynamic deployed) ===\nPorts: 1/1/1,\n   1/1/2,1/1/4', data)
        self.assertEqual(data.lags[0].members, ["1/1/1", "1/1/2", "1/1/4"])
