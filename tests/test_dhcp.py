import csv
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from openpyxl import Workbook

from pint_live.arp import ArpEntry, ArpTable, load_arp_xlsx
from pint_live.dhcp import DhcpLoadError, load_dhcp_file, load_dhcp_many


class DhcpImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def text_file(self, name, rows, *, delimiter=",", encoding="utf-8", preamble=""):
        content = io.StringIO(newline="")
        content.write(preamble)
        writer = csv.writer(content, delimiter=delimiter)
        writer.writerows(rows)
        path = self.root / name
        path.write_text(content.getvalue(), encoding=encoding)
        return path

    def test_powershell_export_with_bom_preamble_and_ethernet_client_id(self):
        path = self.text_file("leases.csv", [
            ["IPAddress", "ClientId", "HostName", "AddressState"],
            ["192.0.2.1", "01-AA-BB-CC-DD-EE-FF", "Lobby, AP", "Active"],
        ], encoding="utf-8-sig", preamble="#TYPE Microsoft.Management.Infrastructure.CimInstance\r\n")
        table = load_dhcp_file(path)
        self.assertEqual(table.file_count, 1)
        entry = table.lookup("aabb.ccdd.eeff")
        self.assertEqual((entry.ip, entry.hostname, entry.ip_assignment),
                         ("192.0.2.1", "Lobby, AP", "DHCP lease"))

    def test_mmc_unicode_text_reservations_and_protocol_type(self):
        path = self.text_file("leases.txt", [
            ["Client IP Address", "Name", "Lease Expiration", "Type", "Unique ID", "Description"],
            ["192.0.2.1", "Lobby-AP", "Reservation (active)", "DHCP", "AA-BB-CC-DD-EE-01", ""],
            ["192.0.2.2", "Stage-AP", "Reservation (inactive)", "DHCP", "AA-BB-CC-DD-EE-02", ""],
            ["192.0.2.3", "Laptop", "25/10/2026 12:00:00", "DHCP", "AA-BB-CC-DD-EE-03", ""],
        ], delimiter="\t", encoding="utf-16")
        table = load_dhcp_file(path)
        self.assertEqual(table.resolve_assignments([f"aabbccddee{i:02}" for i in range(1, 4)]),
                         ["DHCP reserved", "DHCP reserved", "DHCP lease"])

    def test_ansi_tab_text_and_semicolon_csv_are_supported(self):
        for name, delimiter, encoding in (("leases.txt", "\t", "cp1252"),
                                          ("leases.csv", ";", "utf-8"),
                                          ("leases.tsv", "\t", "utf-8")):
            with self.subTest(name=name):
                path = self.text_file(name, [["IP Address", "MAC Address", "Name"],
                                             ["192.0.2.1", "AA:BB:CC:DD:EE:FF", "Café"]],
                                      delimiter=delimiter, encoding=encoding)
                self.assertEqual(load_dhcp_file(path).entries[0].hostname, "Café")

    def test_active_and_inactive_reservations_survive_inactive_lease_filter(self):
        states = ["Active", "Expired", "Declined", "Inactive", "Free", "Released",
                  "Disabled", "ActiveReservation", "InactiveReservation", "Offered"]
        path = self.text_file("states.csv", [
            ["IPAddress", "ClientId", "AddressState"],
            *[[f"192.0.2.{i}", f"aabbccddee{i:02}", state] for i, state in enumerate(states, 1)],
        ])
        table = load_dhcp_file(path)
        self.assertEqual([entry.ip for entry in table.entries],
                         ["192.0.2.1", "192.0.2.8", "192.0.2.9"])
        self.assertEqual([entry.ip_assignment for entry in table.entries],
                         ["DHCP lease", "DHCP reserved", "DHCP reserved"])

    def test_selected_reservation_export_kind_classifies_untyped_rows(self):
        path = self.text_file("reservations.csv", [
            ["IPAddress", "ClientId", "Name", "Type"],
            ["192.0.2.1", "AA-BB-CC-DD-EE-FF", "printer", "Both"],
        ])
        self.assertEqual(load_dhcp_file(path, default_assignment="DHCP reserved").entries[0].ip_assignment,
                         "DHCP reserved")
        self.assertEqual(load_dhcp_file(path).entries[0].ip_assignment, "DHCP lease")

    def test_active_state_does_not_override_selected_reservation_kind(self):
        path = self.text_file("reservations.csv", [
            ["IPAddress", "ClientId", "State"],
            ["192.0.2.1", "AA-BB-CC-DD-EE-FF", "Active"],
        ])
        self.assertEqual(load_dhcp_file(path, default_assignment="DHCP reserved").entries[0].ip_assignment,
                         "DHCP reserved")

    def test_explicit_assignment_types_and_unfamiliar_values(self):
        values = ["Static", "DHCP lease", "DHCP reserved", "Mystery", ""]
        path = self.text_file("assignments.csv", [
            ["IP", "MAC", "IP assignment"],
            *[[f"192.0.2.{i}", f"aabbccddee{i:02}", value] for i, value in enumerate(values, 1)],
        ])
        self.assertEqual([e.ip_assignment for e in load_dhcp_file(path).entries],
                         ["Static", "DHCP lease", "DHCP reserved", "Unknown", "DHCP lease"])

    def test_reserved_flag_and_state_are_combined_without_losing_reservations(self):
        path = self.text_file("flags.csv", [
            ["IP", "MAC", "Reserved", "State"],
            ["192.0.2.1", "aabbccddee01", "yes", "active"],
            ["192.0.2.2", "aabbccddee02", "true", "inactive"],
            ["192.0.2.3", "aabbccddee03", "false", "active"],
            ["192.0.2.4", "aabbccddee04", "maybe", "active"],
        ])
        self.assertEqual([e.ip_assignment for e in load_dhcp_file(path).entries],
                         ["DHCP reserved", "DHCP reserved", "DHCP lease", "Unknown"])

    def test_conflicting_or_ambiguous_evidence_stays_unknown(self):
        cases = [
            (["IP assignment", "Reserved"], ["Static", "true"]),
            (["Reserved", "State"], ["false", "ActiveReservation"]),
            (["Type", "State"], ["static", ""]),
            (["Type", "State"], ["mystery", ""]),
            (["Type", "State"], ["DHCP", "mystery"]),
        ]
        for headers, values in cases:
            with self.subTest(headers=headers, values=values):
                path = self.text_file("unknown.csv", [["IP", "MAC", *headers],
                                                       ["192.0.2.1", "aabbccddeeff", *values]])
                self.assertEqual(load_dhcp_file(path).entries[0].ip_assignment, "Unknown")

    def test_explicit_uncertainty_overrides_previous_evidence_and_can_be_resolved(self):
        for value, reserved in (("Static", "true"), ("Mystery", "")):
            with self.subTest(value=value):
                path = self.text_file("uncertain.csv", [["IP", "MAC", "IP assignment", "Reserved"],
                                                        ["192.0.2.1", "aabbccddeeff", value, reserved]])
                source = load_dhcp_file(path)
                table = ArpTable(entries=[ArpEntry("192.0.2.1", "aabbccddeeff", ip_assignment="DHCP lease")])
                table.extend(source)
                self.assertEqual(table.entries[0].ip_assignment, "Unknown")
                self.assertTrue(table.entries[0].assignment_uncertain)
                table.extend(ArpTable(entries=[ArpEntry("192.0.2.1", "aabbccddeeff")]))
                self.assertTrue(table.entries[0].assignment_uncertain)
                table.extend(ArpTable(entries=[ArpEntry("192.0.2.1", "aabbccddeeff", ip_assignment="DHCP reserved")]))
                self.assertEqual(table.entries[0].ip_assignment, "DHCP reserved")
                self.assertFalse(table.entries[0].assignment_uncertain)
                self.assertEqual(source.entries[0].ip_assignment, "Unknown")

    def test_reservation_default_does_not_contradict_explicit_lease_evidence(self):
        path = self.text_file("explicit.csv", [["IP", "MAC", "IP assignment", "Reserved"],
                                               ["192.0.2.1", "aabbccddeeff", "DHCP lease", "false"]])
        entry = load_dhcp_file(path, default_assignment="DHCP reserved").entries[0]
        self.assertEqual(entry.ip_assignment, "DHCP lease")
        self.assertFalse(entry.assignment_uncertain)

    def test_invalid_ip_duid_and_arbitrary_client_ids_do_not_create_mappings(self):
        path = self.text_file("invalid-rows.csv", [
            ["IP", "ClientId"],
            ["not-an-ip", "aabbccddeeff"],
            ["192.0.2.2", "00-01-00-01-29-51-56-4E-AA-BB-CC-DD-EE-FF"],
            ["192.0.2.3", "02-AA-BB-CC-DD-EE-FF"],
            ["192.0.2.4", "mac:aabbccddeeff"],
            ["192.0.2.5", "aabb.ccdd.eeff"],
        ])
        self.assertEqual([entry.ip for entry in load_dhcp_file(path).entries], ["192.0.2.5"])

    def test_arp_and_dhcp_read_past_an_incorrect_worksheet_dimension(self):
        path = self.root / "addresses.xlsx"
        book = Workbook()
        book.active.append(["IP", "MAC", "Hostname", "IP assignment"])
        book.active.append(["192.0.2.1", "001122334455"])
        book.active.append(["192.0.2.2", "001122334466", "printer", "DHCP reserved"])
        # Some exporters declare just A1, others truncate only the rows or columns.
        for dimension in ("A1", "A1:D2", "A1:B3"):
            with patch.object(book.active, "calculate_dimension", return_value=dimension):
                book.save(path)
            for load in (load_arp_xlsx, load_dhcp_file):
                with self.subTest(dimension=dimension, loader=load.__name__):
                    table = load(path)
                    self.assertEqual(len(table), 2)
                    self.assertEqual(table.lookup("001122334455").ip, "192.0.2.1")
                    last = table.lookup("001122334466")
                    self.assertEqual((last.ip, last.hostname, last.ip_assignment),
                                     ("192.0.2.2", "printer", "DHCP reserved"))
        book.close()

    def test_xlsx_reads_active_sheet_and_mixed_assignments(self):
        path = self.root / "dhcp.xlsx"
        wb = Workbook()
        wb.active.append(["This sheet is intentionally unrelated"])
        sheet = wb.create_sheet("Address list")
        sheet.append(["IP address", "Hardware address", "Hostname", "IP assignment type"])
        sheet.append(["192.0.2.1", "aa:bb:cc:dd:ee:ff", "printer", "Static"])
        wb.active = sheet
        wb.save(path)
        wb.close()
        entry = load_dhcp_file(path).entries[0]
        self.assertEqual((entry.hostname, entry.ip_assignment), ("printer", "Static"))

    def test_numeric_macs_are_restored_from_workbooks_but_not_guessed_from_text(self):
        rows = [["IP", "MAC"], ["192.0.2.1", 1122334455]]
        path = self.root / "dhcp.xlsx"
        wb = Workbook()
        for row in rows:
            wb.active.append(row)
        wb.save(path)
        wb.close()
        self.assertEqual(load_dhcp_file(path).lookup("001122334455").ip, "192.0.2.1")
        with self.assertRaisesRegex(DhcpLoadError, "No usable DHCP mappings"):
            load_dhcp_file(self.text_file("dhcp.csv", rows))

    def test_reservation_list_without_macs_explains_what_to_export(self):
        path = self.text_file("reservations.txt", [["Reservation"], ["[192.0.2.1] printer"]])
        with self.assertRaisesRegex(DhcpLoadError, "Address Leases > Export List, which includes reservations"):
            load_dhcp_file(path, default_assignment="DHCP reserved")

    def test_batch_reports_bad_files_and_keeps_successful_duplicate_merges(self):
        first = self.text_file("first.csv", [["IP", "MAC", "Name"],
                                              ["192.0.2.1", "aabbccddeeff", "printer"]])
        invalid = self.text_file("bad.txt", [["Wrong", "Headers"], ["a", "b"]])
        last = self.text_file("last.csv", [["IP", "MAC", "Reserved"],
                                            ["192.0.2.1", "aabbccddeeff", "true"]])
        table, errors = load_dhcp_many([first, invalid, last, first])
        self.assertEqual([(path, "MAC/ClientId" in error) for path, error in errors], [(invalid, True)])
        self.assertEqual((table.file_count, len(table)), (2, 1))
        self.assertEqual((table.entries[0].hostname, table.entries[0].ip_assignment),
                         ("printer", "DHCP reserved"))

    def test_native_binary_and_xml_exports_have_actionable_errors(self):
        for name, data in (("netsh.txt", b"DHCP\x00\x01database"),
                           ("dhcp.xml", b"<DHCPServer/>")):
            with self.subTest(name=name):
                path = self.root / name
                path.write_bytes(data)
                with self.assertRaisesRegex(DhcpLoadError, "Export List"):
                    load_dhcp_file(path)

    def test_empty_invalid_and_inactive_only_files_report_no_usable_mappings(self):
        for rows in ((["IP", "MAC"],),
                     (["IP", "MAC"], ["wrong", "aabbccddeeff"]),
                     (["IP", "MAC", "State"], ["192.0.2.1", "aabbccddeeff", "Expired"])):
            with self.subTest(rows=rows):
                path = self.text_file("empty.csv", rows)
                with self.assertRaisesRegex(DhcpLoadError, "No usable DHCP mappings"):
                    load_dhcp_file(path)

    def test_lazy_workbook_failure_closes_file_and_does_not_stop_batch(self):
        def broken_rows():
            yield ("IP", "MAC")
            raise ValueError("Broken worksheet row")

        bad = Mock()
        bad.active.iter_rows.return_value = broken_rows()
        good = Mock()
        good.active.iter_rows.return_value = iter([("IP", "MAC"), ("192.0.2.1", "aabbccddeeff")])
        with patch("pint_live.dhcp.load_workbook", side_effect=[bad, good]):
            table, errors = load_dhcp_many(["bad.xlsx", "good.xlsx"])
        self.assertEqual(len(table), 1)
        self.assertEqual(len(errors), 1)
        self.assertIn("Broken worksheet row", errors[0][1])
        bad.close.assert_called_once()
        good.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
