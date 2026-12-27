import unittest


class DataChecks(unittest.TestCase):
    def test_all_trunk_members_count(self):
        from pint_live.parsers.hp_aruba import parse
        from pint_live.collectors.hp_aruba import RawSwitchData
        data = parse(RawSwitchData("lab", interfaces_output="1-Trk1 SFP+SR | No Yes Up 1000FDx\n2 SFP+SR | No Yes Down .",
                                   running_config_output="trunk 1-2 trk1 lacp"))
        self.assertEqual(data.lags[0].member_states, {"1": "Up", "2": "Down"})
