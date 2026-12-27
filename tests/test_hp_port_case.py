import unittest


class DataChecks(unittest.TestCase):
    def test_hp_joins_mixed_case_port_names(self):
        from pint_live.parsers.hp_aruba import parse
        from pint_live.collectors.hp_aruba import RawSwitchData
        data = parse(RawSwitchData(
            "lab", interfaces_output="A1 1000T | No Yes Up 1000FDx\nA2 1000T | No Yes Up 1000FDx",
            mac_table_output="00aabb-001122 trk1 10",
            running_config_output="trunk a1-a2 trk1 lacp\nvlan 10\n   tagged Trk1\n   exit",
        ))
        self.assertEqual(data.mac_table[0].port, data.lags[0].interface)
        self.assertEqual([p.tagged_vlans for p in data.interfaces], ["10", "10"])

    def test_conflicting_case_variants_do_not_pick_the_last_trunk(self):
        from pint_live.parsers.hp_aruba import parse
        from pint_live.collectors.hp_aruba import RawSwitchData

        data = parse(RawSwitchData(
            "lab", interfaces_output="A1-Trk1 1000T | No Yes Up 1000FDx",
            running_config_output="trunk A1 trk1 lacp\ntrunk a1 trk2 lacp\nvlan 20\n   tagged Trk2\n   exit",
        ))
        self.assertTrue(data.warnings)
        self.assertFalse(any(lag.members or lag.member_states for lag in data.lags))
        self.assertEqual(data.interfaces[0].tagged_vlans, "")
