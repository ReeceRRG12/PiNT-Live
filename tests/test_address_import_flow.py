"""Exercise mixed address imports and exports without a desktop or switches."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from openpyxl import Workbook, load_workbook

from pint_live.arp import ArpEntry, ArpTable
from pint_live.models import InterfaceEntry, MacEntry, ParsedSwitchData
from pint_live.ui.app import PintLiveApp
from pint_live.ui.sidebar import Sidebar


def _app():
    app = object.__new__(PintLiveApp)
    app._arp_table = None
    app._poll_results = []
    app._polling = False
    app._sidebar = Mock(dhcp_default_assignment="DHCP lease", include_raw_outputs=False)
    app._results_table = Mock()
    app._refresh_results = Mock()
    return app


class AddressImportFlowTests(unittest.TestCase):
    def setUp(self):
        self.app = _app()
        self.dialogs = self.enterContext(patch("pint_live.ui.app.messagebox"))

    def test_windows_text_and_arp_merge_then_export_the_displayed_assignments(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            arp_path = root / "arp.xlsx"
            wb = Workbook()
            wb.active.append(["IP", "MAC", "Hostname"])
            wb.active.append(["192.0.2.20", "001122334455", "printer"])
            wb.save(arp_path)
            wb.close()
            dhcp_path = root / "leases.txt"
            dhcp_path.write_text(
                "IP Address\tName\tLease Expiration\tType\tUnique ID\n"
                "192.0.2.20\t\tReservation (active)\tDHCP\t00-11-22-33-44-55\n"
                "192.0.2.21\tlaptop\t26/10/2026 12:00:00\tDHCP\t00-11-22-33-44-66\n",
                encoding="utf-16",
            )
            with patch("pint_live.ui.app.filedialog.askopenfilenames", return_value=[str(arp_path)]):
                self.app._load_arp_file()
            with patch("pint_live.ui.app.filedialog.askopenfilenames", return_value=[str(dhcp_path)]):
                self.app._load_dhcp_file()
            table = self.app._arp_table
            self.assertEqual(table.file_count, 2)
            self.assertEqual(len(table), 2)
            self.assertEqual(table.lookup("001122334455").hostname, "printer")
            self.app._results_table.set_arp_table.assert_called_with(table)

            self.app._poll_results = [ParsedSwitchData(
                host="192.0.2.1", hostname="test-switch",
                interfaces=[InterfaceEntry("1/1/1", "Up", "Forward", "Full", "1G", "No", "1")],
                mac_table=[MacEntry(mac, "1/1/1", "1", "Dynamic")
                           for mac in ["001122334455", "001122334466"]],
            )]
            output = root / "results.xlsx"
            with patch("pint_live.ui.app.filedialog.asksaveasfilename", return_value=str(output)):
                self.app._export()
            workbook = load_workbook(output)
            try:
                sheet = workbook["test-switch"]
                headers = {cell.value: cell.column for cell in sheet[4]}
                self.assertEqual(sheet.cell(5, headers["IP address"]).value, "192.0.2.20, 192.0.2.21")
                self.assertEqual(sheet.cell(5, headers["Hostname"]).value, "printer, laptop")
                self.assertEqual(sheet.cell(5, headers["IP assignment"]).value, "DHCP reserved, DHCP lease")
            finally:
                workbook.close()
            self.dialogs.askyesno.assert_not_called()
            self.dialogs.askyesnocancel.assert_not_called()

    def test_cancel_and_failed_import_preserve_existing_data(self):
        original = ArpTable(entries=[ArpEntry("192.0.2.20", "001122334455")])
        self.app._arp_table = original
        with patch("pint_live.ui.app.filedialog.askopenfilenames", return_value=()):
            self.assertIsNone(self.app._load_dhcp_file())
        self.assertIs(self.app._arp_table, original)
        with (
            patch("pint_live.ui.app.filedialog.askopenfilenames", return_value=["bad.txt"]),
            patch("pint_live.ui.app.load_dhcp_many", return_value=(ArpTable(), [(Path("bad.txt"), "Bad header")])),
        ):
            self.assertIs(self.app._load_dhcp_file(), original)
        self.app._results_table.set_arp_table.assert_not_called()
        self.dialogs.showerror.assert_called_once()

    def test_partial_import_keeps_good_rows_and_reports_bad_file(self):
        new = ArpTable(source_paths=[Path("good.csv")], entries=[
            ArpEntry("192.0.2.20", "001122334455", ip_assignment="DHCP reserved"),
        ])
        self.app._sidebar.dhcp_default_assignment = "DHCP reserved"
        self.app._poll_results = [ParsedSwitchData(host="192.0.2.1")]
        with (
            patch("pint_live.ui.app.filedialog.askopenfilenames", return_value=["good.csv", "bad.txt"]),
            patch("pint_live.ui.app.load_dhcp_many", return_value=(new, [(Path("bad.txt"), "Bad header")])) as loader,
        ):
            self.assertIs(self.app._load_dhcp_file(), new)
        loader.assert_called_once_with(["good.csv", "bad.txt"], default_assignment="DHCP reserved")
        self.app._refresh_results.assert_called_once()
        self.dialogs.showerror.assert_called_once()
        self.assertIs(self.app._resolve_arp_for_export(), new)

    def test_clear_removes_both_sources_and_refreshes_existing_results(self):
        self.app._arp_table = ArpTable()
        self.app._poll_results = [ParsedSwitchData(host="192.0.2.1")]
        self.app._clear_arp_table()
        self.assertIsNone(self.app._resolve_arp_for_export())
        self.app._results_table.set_arp_table.assert_called_once_with(None)
        self.app._refresh_results.assert_called_once()
        self.app._sidebar.set_arp_status.assert_called_once_with("No address files loaded.", loaded=False)

    def test_sidebar_reservation_selection_controls_untyped_dhcp_imports(self):
        sidebar = object.__new__(Sidebar)
        sidebar._dhcp_kind = Mock()
        for label, expected in [("Leases", "DHCP lease"), ("Reservations", "DHCP reserved")]:
            sidebar._dhcp_kind.get.return_value = label
            self.assertEqual(sidebar.dhcp_default_assignment, expected)


if __name__ == "__main__":
    unittest.main()
