import unittest


class DataChecks(unittest.TestCase):
    def test_cut_stack_module(self):
        from pint_live.parsers.hp_aruba import parse
        from pint_live.collectors.hp_aruba import RawSwitchData
        data = parse(RawSwitchData("lab", interfaces_output="1/A1 1000T | No Yes Up 1000FDx\n1/A2 1000T |"))
        self.assertTrue(any(w.startswith("show interfaces brief") for w in data.warnings))
