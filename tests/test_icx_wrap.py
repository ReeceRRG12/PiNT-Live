import unittest


class DataChecks(unittest.TestCase):
    def test_members_on_a_continuation(self):
        from scripts.av_example import sample, CORE, core
        replies = core(True)
        replies["show lag"] = ('=== LAG "A" ID 6 (dynamic deployed) ===\nPorts: 1/1/20\n       1/1/21\n'
                               'Lag Interface: lg6\nPort Link State\n1/1/20 Up Forward\n1/1/21 Up Forward')
        data = sample(replies={CORE: replies}, selected=[CORE]).switches[0]
        self.assertEqual(data.lags[0].members, ["1/1/20", "1/1/21"])

    def test_operational_continuation_without_a_member_table(self):
        from pint_live.models import ParsedSwitchData
        from pint_live.parsers.ruckus import _parse_lag_output

        data = ParsedSwitchData("lab")
        _parse_lag_output('=== LAG "A" ID 6 (dynamic deployed) ===\nPorts: 1/1/20\n     1/1/21\nLag Interface: lg6', data)
        self.assertEqual(data.lags[0].members, ["1/1/20", "1/1/21"])
