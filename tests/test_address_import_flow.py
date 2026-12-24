"""ARP and DHCP files: loading them, matching them to MACs, and exporting the result."""

import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

from pint_live.arp import ArpEntry, ArpTable
from pint_live.ui import app, dialogs
from pint_live.ui.results_page import COLUMNS
from tests.qt import WindowCase, parsed, rows, text_of, wait_until

PRINTER, LAPTOP = "0011.2233.4455", "0011.2233.4466"


class AddressImportFlowTests(WindowCase):
    def setUp(self):
        super().setUp()
        self.polled(parsed(macs=[(PRINTER, "1/1/1"), (LAPTOP, "1/1/1")]))
        self.table = self.window.results.table

    def headings(self):
        return [column.title for index, column in enumerate(COLUMNS) if not self.table.isColumnHidden(index)]

    def test_arp_and_windows_dhcp_files_merge_into_the_table_and_the_workbook(self):
        arp = self.folder / "arp.xlsx"
        workbook = Workbook()
        workbook.active.append(["IP", "MAC", "Hostname"])
        workbook.active.append(["192.0.2.20", "001122334455", "printer"])
        workbook.save(arp)
        workbook.close()
        leases = self.folder / "leases.txt"
        leases.write_text(
            "IP Address\tName\tLease Expiration\tType\tUnique ID\n"
            "192.0.2.20\t\tReservation (active)\tDHCP\t00-11-22-33-44-55\n"
            "192.0.2.21\tlaptop\t26/10/2026 12:00:00\tDHCP\t00-11-22-33-44-66\n",
            encoding="utf-16",
        )
        self.assertNotIn("IP address", self.headings())
        self.choose_file(arp)
        self.window._load_arp()
        self.choose_file(leases)
        self.window._load_dhcp("DHCP lease")
        self.assertIn("IP address", self.headings())
        self.assertEqual(self.window.results.addresses_button.accessibleName(), "2 addresses")
        port = self.table.groups[0].rows[0]
        self.assertEqual([port.device(mac.mac).ip_assignment for mac in port.macs], ["DHCP reserved", "DHCP lease"])
        self.assertIn("192.0.2.20 Reserved", rows(self.table)[1])

        output = self.folder / "results.xlsx"
        self.choose_file(output)
        self.window.export(False)
        wait_until(lambda: not self.window.exporting)
        workbook = load_workbook(output)
        self.addCleanup(workbook.close)
        sheet = workbook["SW-01"]
        headers = {cell.value: cell.column for cell in sheet[4]}
        for header, expected in {
            "IP address": "192.0.2.20, 192.0.2.21", "Hostname": "printer, laptop", "IP assignment": "DHCP reserved, DHCP lease",
        }.items():
            self.assertEqual(sheet.cell(5, headers[header]).value, expected)

    def test_cancelled_and_unusable_files_change_nothing(self):
        self.window.space.add_addresses(original := ArpTable(entries=[ArpEntry("192.0.2.20", PRINTER)]))
        self.choose_file(None)
        self.window._load_dhcp("DHCP lease")
        self.tell.assert_not_called()
        leases, arp = self.folder / "leases.txt", self.folder / "arp.xlsx"
        leases.write_text("nothing useful")
        workbook = Workbook()
        workbook.active.append(["IP", "MAC"])
        workbook.save(arp)
        workbook.close()
        self.choose_file(leases)
        self.window._load_dhcp("DHCP lease")
        self.assertTrue(self.tell.call_args.args[2].startswith("leases.txt\nCould not recognise"))
        self.choose_file(arp)
        self.window._load_arp()
        self.assertEqual(self.tell.call_args.args[1], "Nothing to load")
        self.assertIs(self.window.space.addresses, original)
        self.assertEqual(len(original), 1)

    def test_usable_files_are_kept_when_another_is_not(self):
        good = ArpTable(entries=[ArpEntry("192.0.2.20", PRINTER, ip_assignment="DHCP reserved")])
        self.choose_file("chosen.csv")
        with patch.object(app, "load_dhcp_many", return_value=(good, [(Path("bad.txt"), "Bad header")])) as load:
            self.window._load_dhcp("DHCP reserved")
        load.assert_called_once_with(["chosen.csv"], default_assignment="DHCP reserved")
        self.assertEqual(self.tell.call_args.args[2], "bad.txt\nBad header")
        self.assertIn("192.0.2.20 Reserved", rows(self.table)[1])

    def test_the_dialog_says_what_is_loaded_and_clears_it(self):
        files = []

        def load_dhcp(assignment):
            files.append(assignment)
            self.window.space.add_addresses(ArpTable(
                source_paths=[Path(f"{len(files)}.csv")], entries=[ArpEntry(f"192.0.2.{len(files)}", PRINTER)]))

        dialog = dialogs.AddressData(
            self.window, self.window.space, load_arp=None, load_dhcp=load_dhcp, clear=self.window._clear_addresses)
        load = next(button for button in dialog.findChildren(app.Button) if button.text() == "Load DHCP exports…")
        self.assertIn("No address files loaded", text_of(dialog))
        load.click()
        self.assertIn("1.csv, 1 address", text_of(dialog))
        dialog._kind._buttons["Reservations"].click()
        load.click()
        self.assertEqual(files, ["DHCP lease", "DHCP reserved"])
        dialog._clear.click()
        self.assertIsNone(self.window.space.addresses)
        self.assertIn("No address files loaded", text_of(dialog))
        self.assertNotIn("IP address", self.headings())


if __name__ == "__main__":
    unittest.main()
