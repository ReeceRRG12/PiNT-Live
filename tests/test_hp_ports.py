import unittest

from pint_live.av.models import Evidence
from pint_live.models import ParsedSwitchData
from pint_live.parsers import hp_aruba


class HPPortsTests(unittest.TestCase):
    def test_hp_entry_type(self):
        data = ParsedSwitchData("lab")
        hp_aruba._parse_mac_table("020000-00000a 1 42", data)
        self.assertEqual(data.mac_table[0].entry_type, "")

    def test_hp_unnamed_peer(self):
        data = ParsedSwitchData("lab")
        from pint_live.av import hp_aruba as hp
        text = ("LocalPort | ChassisId       PortId              PortDescr SysName\n"
                "7         | 020000-000001   02 00 00 00 00 02")
        ev = Evidence()
        hp._lldp(data, text, {"7": "7"}, ev)
        peer, = data.neighbors
        self.assertEqual((peer.local_port, peer.remote_port, peer.device_id), ("7", "02 00 00 00 00 02", ""))
        self.assertTrue(ev.gaps)

    def test_hp_lldp_names(self):
        data = ParsedSwitchData("lab")
        from pint_live.av import hp_aruba as hp
        text = ("LocalPort | ChassisId       PortId              PortDescr SysName\n"
                "7         | 020000-000001   1                   1         Studio West")
        hp._lldp(data, text, {"7": "7"}, Evidence())
        self.assertEqual(data.neighbors[0].device_id, "Studio West")
