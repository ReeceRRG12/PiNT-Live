import unittest


class DataChecks(unittest.TestCase):
    def test_cut_configuration_cannot_erase_operational_members(self):
        from scripts.av_example import CORE, sample, core
        replies = core(True)
        replies["show lag"] = '=== LAG "STAGE" ID 6 (dynamic deployed) ===\nPorts: 1/1/20 1/1/21\nLag Interface: lg6'
        replies["show running-config"] = "Current configuration\nlag STAGE dynamic id 6\n ports ethe 1/1/20"
        data = sample(replies={CORE: replies}, selected=[CORE]).switches[0]
        self.assertEqual(data.lags[0].members, ["1/1/20", "1/1/21"])
