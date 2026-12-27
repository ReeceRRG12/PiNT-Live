import unittest


class DataChecks(unittest.TestCase):
    def test_vlan_numbers_inside_labels_do_not_change_membership(self):
        from pint_live.port_rows import PortRow
        from pint_live.models import ParsedSwitchData, InterfaceEntry
        for tags, match in (("10 (FOH, 20, Lighting)", False), ("All except 10 (FOH, 20, Lighting)", True)):
            port = InterfaceEntry("Gi1", "Up", "", "", "", "Yes", "", tagged_vlans=tags)
            row = PortRow(ParsedSwitchData("lab"), port)
            self.assertEqual(row.matches("vlan20"), match)
            self.assertFalse(row.matches("vlan5000"))
