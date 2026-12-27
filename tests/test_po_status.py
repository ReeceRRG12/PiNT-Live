import unittest


class DataChecks(unittest.TestCase):
    def test_summary_refusal_does_not_hide_visible_vlans(self):
        from scripts.av_example import stage, sample, STAGE
        from pint_live.compare import compare_polls
        data = stage(True)
        first = sample(replies={STAGE: data}, selected=[STAGE])
        data["show etherchannel summary"] = "% Authorization failed"
        data["show running-config"] = data["show running-config"].replace("allowed vlan 20\n", "allowed vlan 30\n")
        last = sample(replies={STAGE: data}, selected=[STAGE])
        changes = compare_polls(first, last).switches[0].changed
        self.assertEqual([(c.port, c.is_lag) for c in changes], [("Po2", True)])
