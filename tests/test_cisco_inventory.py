import unittest

from pint_live.models import ParsedSwitchData
from pint_live.parsers import cisco_ios


class CiscoInventoryTests(unittest.TestCase):
    def test_port_status(self):
        data = ParsedSwitchData("lab")
        cisco_ios._parse_interfaces("Gi9 Studio connected: TDR 42 full 1000\nGi10 notconnect: 42 auto auto", data)
        self.assertEqual([(p.port, p.link, p.pvid) for p in data.interfaces], [("Gi9", "Up", "42"), ("Gi10", "Down", "42")])

    def test_private_vlan(self):
        data = ParsedSwitchData("lab")
        cisco_ios._parse_interfaces("Gi9 Studio connected pvlan prom full 1000", data)
        p, = data.interfaces
        self.assertEqual((p.pvid, p.duplex, p.speed), ("pvlan prom", "Full", "1000"))

    def test_version_time(self):
        data = ParsedSwitchData("lab")
        cisco_ios._parse_version("Cisco IOS Software, Experimental Version 17.3.20260912:123456", data)
        self.assertEqual(data.firmware, "17.3.20260912:123456")

    def test_model_number(self):
        data = ParsedSwitchData("lab")
        cisco_ios._parse_version("Cisco IOS XE Software, Version 17.3\nModel Number : LAB-12", data)
        self.assertEqual(data.model, "LAB-12")

    def test_wrapped_macs(self):
        data = ParsedSwitchData("lab")
        text = (" 42 0200.0000.0042 static Yes - Gi1/1,Gi1/2\n"
                "                               Gi1/3,Gi1/4\n"
                " 42 0100.0000.0042 static Yes - Gi1/5\n"
                "                               Gi1/6")
        cisco_ios._parse_mac_table(text, data)
        self.assertEqual([m.port for m in data.mac_table], ["Gi1/1", "Gi1/2", "Gi1/3", "Gi1/4"])

    def test_fc_state(self):
        data = ParsedSwitchData("lab")
        cisco_ios._parse_interfaces("fc1/1 is up    Port mode is NP\nfc1/2 is down (SFP not present)", data)
        self.assertEqual([(p.port,p.link,p.pvid) for p in data.interfaces], [("fc1/1","Up",""), ("fc1/2","Down","")])
