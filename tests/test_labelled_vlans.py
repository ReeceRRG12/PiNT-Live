import unittest


class DataChecks(unittest.TestCase):
    def test_unpaired_parentheses_in_names(self):
        from pint_live.models import ParsedSwitchData, InterfaceEntry, VlanEntry
        from pint_live.port_rows import PortRow
        for label in ("FOH (A", "FOH )A"):
            port = InterfaceEntry("1", "Up", "", "", "", "Yes", "", tagged_vlans=f"10 ({label}), 30 (Other)")
            data = ParsedSwitchData("a", vlans=[VlanEntry("10", label), VlanEntry("30", "Other")])
            self.assertTrue(PortRow(data, port).matches("vlan30"))

    def test_a_rename_is_not_a_vlan_removal(self):
        from datetime import datetime
        from pint_live.compare import compare_polls
        from pint_live.models import ParsedSwitchData, InterfaceEntry, VlanEntry, Poll
        from pint_live.port_rows import PortRow

        def example(name):
            port = InterfaceEntry("1", "Up", "", "", "", "Yes", "1", tagged_vlans=f"10 ({name}), 30 (Audio)")
            data = ParsedSwitchData("lab", interfaces=[port], polled_at=datetime.now(),
                                    vlans=[VlanEntry("10", name), VlanEntry("30", "Audio")])
            self.assertFalse(PortRow(data, port).matches("vlan20"))
            self.assertTrue(PortRow(data, port).carries("30"))
            return Poll([data])

        result = compare_polls(example("Old VLAN 20), 20 (Fake"), example("Stage"))
        self.assertEqual(result.switches[0].changed, [])

    def test_configured_fastiron_4095_is_searchable_but_never_implied_by_all(self):
        from pint_live.models import ParsedSwitchData, InterfaceEntry, VlanEntry
        from pint_live.port_rows import PortRow

        data = ParsedSwitchData("lab", vlans=[VlanEntry("4095", "Default")])
        explicit = InterfaceEntry("1", "Up", "", "", "", "Yes", "4095", untagged_vlan="4095 (Default)")
        self.assertTrue(PortRow(data, explicit).matches("vlan4095"))
        trunk = InterfaceEntry("Gi1", "Up", "", "", "", "Yes", "", tagged_vlans="All (1-4094)")
        self.assertFalse(PortRow(data, trunk).matches("vlan4095"))
