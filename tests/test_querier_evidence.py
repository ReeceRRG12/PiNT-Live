import unittest


class DataChecks(unittest.TestCase):
    def test_querier_can_confirm_participation(self):
        from scripts.av_example import stage, sample, STAGE
        from pint_live.av.report import FAULT, analyse
        replies = stage(False)
        replies["show vlan brief"] = "% Authorization failed"
        poll = sample(replies={STAGE: replies}, selected=[STAGE])
        self.assertTrue(any(f.vlan == "30" and f.check == "No active querier seen" and f.level == FAULT
                            for f in analyse(poll).findings))
        replies["show privilege"] = "% Authorization failed"
        restricted = sample(replies={STAGE: replies}, selected=[STAGE])
        self.assertFalse(any(f.check == "No active querier seen" for f in analyse(restricted).findings))
