import unittest


class DataChecks(unittest.TestCase):
    def test_batch_merge_respects_an_intermediate_ip_change(self):
        from pint_live.arp import ArpTable, ArpEntry
        mac = "001122334455"
        first = ArpEntry("192.0.2.1", mac, "Süd", "Static")
        rest = [ArpEntry("192.0.2.2", mac), ArpEntry("192.0.2.1", mac)]
        combined = ArpTable(entries=[first])
        combined.extend(ArpTable(entries=rest))
        self.assertEqual(combined.entries, ArpTable(entries=[first, *rest]).entries)
