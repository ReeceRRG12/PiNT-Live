import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from openpyxl import Workbook

from pint_live.arp import ArpEntry, ArpLoadError, ArpTable, load_arp_xlsx, load_arp_xlsx_many


class ArpMergeTests(unittest.TestCase):
    def test_duplicate_macs_keep_latest_ip_and_last_nonblank_hostname(self):
        table = ArpTable(entries=[
            ArpEntry("192.0.2.1", "AA:BB:CC:DD:EE:FF", "printer"),
            ArpEntry("192.0.2.2", "aabb.ccdd.eeff"),
        ])
        self.assertEqual(len(table), 1)
        self.assertEqual(table.lookup("aa-bb-cc-dd-ee-ff").ip, "192.0.2.2")
        self.assertEqual(table.lookup("aabbccddeeff").hostname, "printer")

    def test_repeated_merges_deduplicate_entries_and_sources_without_mutation(self):
        source = ArpTable(
            source_paths=[Path("arp.xlsx")],
            entries=[ArpEntry("192.0.2.1", "aabbccddeeff", "printer")],
        )
        merged = ArpTable()
        merged.extend(source)
        merged.extend(source)
        merged.extend(ArpTable(entries=[ArpEntry("192.0.2.2", "aabbccddeeff")]))
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged.file_count, 1)
        self.assertEqual(merged.entries[0].ip, "192.0.2.2")
        self.assertEqual(merged.entries[0].hostname, "printer")
        self.assertEqual(source.entries[0].ip, "192.0.2.1")
        merged.extend(ArpTable(entries=[ArpEntry("192.0.2.3", "aabbccddeeff", "new")]))
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged.entries[0].hostname, "new")

    def test_resolution_preserves_unmatched_mac_positions(self):
        table = ArpTable(entries=[ArpEntry("192.0.2.1", "aabbccddeeff", "printer")])
        macs = ["001122334455", "aabb.ccdd.eeff"]
        self.assertEqual(table.resolve_ips(macs), ["", "192.0.2.1"])
        self.assertEqual(table.resolve_hostnames(macs), ["", "printer"])
        self.assertEqual(table.resolve_assignments(macs), ["Unknown", "Unknown"])

    def test_assignment_follows_ip_and_does_not_mutate_source(self):
        source = ArpTable(entries=[ArpEntry("192.0.2.1", "aabbccddeeff", "printer", "DHCP reserved")])
        merged = ArpTable()
        merged.extend(source)
        merged.extend(ArpTable(entries=[ArpEntry("192.0.2.1", "aabbccddeeff")]))
        self.assertEqual(merged.resolve_assignments(["aabbccddeeff"]), ["DHCP reserved"])
        merged.extend(ArpTable(entries=[ArpEntry("192.0.2.2", "aabbccddeeff")]))
        self.assertEqual(merged.resolve_assignments(["aabbccddeeff"]), ["Unknown"])
        self.assertEqual(source.entries[0].ip_assignment, "DHCP reserved")

    def test_reservation_survives_a_lease_for_the_same_binding_in_either_order(self):
        for assignments in (("DHCP reserved", "DHCP lease"), ("DHCP lease", "DHCP reserved")):
            with self.subTest(assignments=assignments):
                table = ArpTable(entries=[ArpEntry("192.0.2.1", "aabbccddeeff", ip_assignment=value)
                                          for value in assignments])
                self.assertEqual(table.entries[0].ip_assignment, "DHCP reserved")
        table.extend(ArpTable(entries=[ArpEntry("192.0.2.2", "aabbccddeeff", ip_assignment="DHCP lease")]))
        self.assertEqual(table.entries[0].ip_assignment, "DHCP lease")


class ArpImportTests(unittest.TestCase):
    def test_only_explicit_ip_assignment_column_can_establish_static_ip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "arp.xlsx"
            for header, expected in (("Type", "Unknown"), ("IP assignment", "Static"),
                                     ("IP assignment type", "Static")):
                with self.subTest(header=header):
                    wb = Workbook()
                    wb.active.append(["IP", "MAC", header])
                    wb.active.append(["192.0.2.1", "aabbccddeeff", "Static"])
                    wb.save(path)
                    wb.close()
                    self.assertEqual(load_arp_xlsx(path).entries[0].ip_assignment, expected)

    def test_unrecognised_explicit_assignment_overrides_existing_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "arp.xlsx"
            wb = Workbook()
            wb.active.append(["IP", "MAC", "IP assignment"])
            wb.active.append(["192.0.2.1", "aabbccddeeff", "Uncertain"])
            wb.save(path)
            wb.close()
            table = ArpTable(entries=[ArpEntry("192.0.2.1", "aabbccddeeff", ip_assignment="Static")])
            table.extend(load_arp_xlsx(path))
        self.assertEqual(table.entries[0].ip_assignment, "Unknown")
        self.assertTrue(table.entries[0].assignment_uncertain)

    def test_real_workbooks_merge_while_invalid_file_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = [Path(tmp) / name for name in ("first.xlsx", "bad.xlsx", "last.xlsx")]
            rows = [
                [["IP Address", "MAC Address", "Hostname"], ["192.0.2.1", "AA:BB:CC:DD:EE:FF", "printer"]],
                [["Wrong header"], ["bad"]],
                [["IP", "MAC"], ["192.0.2.2", "aabb.ccdd.eeff"]],
            ]
            for path, workbook_rows in zip(paths, rows):
                wb = Workbook()
                for row in workbook_rows:
                    wb.active.append(row)
                wb.save(path)
                wb.close()
            table, errors = load_arp_xlsx_many(paths)
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0][0], paths[1])
        self.assertEqual(len(table), 1)
        self.assertEqual(table.file_count, 2)
        self.assertEqual(table.entries[0].ip, "192.0.2.2")
        self.assertEqual(table.entries[0].hostname, "printer")

    def test_headings_from_common_arp_tables_are_recognised(self):
        for ip, mac in [
            ("Address", "Hardware Addr"), ("Internet Address", "Physical Address"),
            ("Address", "HWaddress"), ("IP-Address", "MAC_Address"), (" ip address ", "Mac Address:"),
        ]:
            wb = Mock()
            wb.active.iter_rows.return_value = iter([("Type", mac, ip), ("ARPA", "aabb.ccdd.eeff", "192.0.2.1")])
            with self.subTest(ip=ip, mac=mac), patch("pint_live.arp.load_workbook", return_value=wb):
                self.assertEqual(load_arp_xlsx(Path("arp.xlsx")).lookup("aabbccddeeff").ip, "192.0.2.1")

    def test_mac_that_excel_stored_as_a_number_keeps_its_leading_zeros(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "arp.xlsx"
            wb = Workbook()
            for row in (["IP", "MAC"], ["192.0.2.1", 1122334455], ["192.0.2.2", 180000000012.0],
                        ["192.0.2.3", 42], ["192.0.2.4", 1122334455.5], ["192.0.2.5", None]):
                wb.active.append(row)
            wb.save(path)
            wb.close()
            table = load_arp_xlsx(path)
        self.assertEqual([(entry.ip, entry.mac) for entry in table.entries], [
            ("192.0.2.1", "001122334455"), ("192.0.2.2", "180000000012"),
        ])

    def test_validation_failures_always_close_workbook(self):
        for rows in ([], [("Wrong header",)]):
            with self.subTest(rows=rows):
                wb = Mock()
                wb.active.iter_rows.return_value = iter(rows)
                with patch("pint_live.arp.load_workbook", return_value=wb):
                    with self.assertRaises(ArpLoadError):
                        load_arp_xlsx(Path("invalid.xlsx"))
                wb.close.assert_called_once()

    def test_lazy_read_failure_is_reported_and_next_file_still_loads(self):
        def broken_rows():
            yield ("IP", "MAC")
            raise ValueError("Malformed worksheet row")

        bad = Mock()
        bad.active.iter_rows.return_value = broken_rows()
        good = Mock()
        good.active.iter_rows.return_value = iter([
            ("IP", "MAC"), ("192.0.2.1", "aabbccddeeff"),
        ])
        with patch("pint_live.arp.load_workbook", side_effect=[bad, good]):
            table, errors = load_arp_xlsx_many(["bad.xlsx", "good.xlsx"])
        self.assertEqual(len(table), 1)
        self.assertEqual(len(errors), 1)
        self.assertIn("Malformed worksheet row", errors[0][1])
        bad.close.assert_called_once()
        good.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
