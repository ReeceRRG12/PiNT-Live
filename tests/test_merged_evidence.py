import unittest


class DataChecks(unittest.TestCase):
    def test_grouping_files_preserves_assignment_order(self):
        from pint_live.arp import ArpTable, ArpEntry
        for reason in ("Unknown", "Static"):
            rows = [ArpEntry("192.0.2.1", "001122334455", "", kind, kind == "Unknown")
                    for kind in ("DHCP reserved", reason, "DHCP lease")]
            result = ArpTable(entries=rows[:1])
            result.extend(ArpTable(entries=rows[1:]))
            self.assertEqual(result.entries, ArpTable(entries=rows).entries)
