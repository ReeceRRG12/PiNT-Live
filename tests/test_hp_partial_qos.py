import unittest


class DataChecks(unittest.TestCase):
    def test_partial_dscp_table_is_not_preservation(self):
        from scripts.av_example import BOOTH, booth, sample
        replies = booth(True)
        replies["show running-config"] = "% Authorization failed"
        for extra, expected in (("", "unknown"), ("\n101110 000000 | 0", "reset")):
            replies["show qos type-of-service"] = "Type of Service : Differentiated Services\n100010 | 4" + extra
            data = sample(replies={BOOTH: replies}, selected=[BOOTH]).switches[0]
            self.assertEqual(data.av.qos["*"].handling, expected)
