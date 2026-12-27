import unittest


class DataChecks(unittest.TestCase):
    def test_poll_records_offset_before_local_time_zone_changes(self):
        from scripts.av_example import sample
        for switch in sample().switches:
            self.assertIsNotNone(switch.polled_at.utcoffset())
