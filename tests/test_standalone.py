import unittest


class DataChecks(unittest.TestCase):
    def test_standalone_all_trunk_keeps_dscp_finding(self):
        from scripts.av_example import stage, sample, STAGE
        from pint_live.av.report import FAULT, analyse
        replies = stage(False)
        replies["show running-config"] = replies["show running-config"].replace("channel-group 2 mode active", "switchport trunk allowed vlan all")
        replies["show etherchannel summary"] = "% Authorization failed"
        poll = sample(replies={STAGE: replies}, selected=[STAGE])
        self.assertTrue(any(f.vlan == "30" and f.sheet == "QoS" and f.level == FAULT for f in analyse(poll).findings))
