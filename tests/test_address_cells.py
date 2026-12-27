import tempfile
import unittest
from pathlib import Path


class DataChecks(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_bad_excel_cells_do_not_move_a_device(self):
        from openpyxl import Workbook
        from pint_live.arp import load_arp_xlsx
        from pint_live.dhcp import load_dhcp_file

        path = self.folder / "input.xlsx"
        book = Workbook()
        for row in (["IP","MAC"], ["192.0.2.1","aabbccddeeff"], ["#N/A","aabbccddeeff"],
                    ["192.0.2.4", -112233445566], ["192.0.2.5", 11223344556.5],
                    ["192.0.2.6", "-112233445566"], ["192.0.2.7", "11223344556.5"]):
            book.active.append(row)
        book.save(path)
        for load in (load_arp_xlsx, load_dhcp_file):
            with self.subTest(load=load):
                entries = load(path).entries
                self.assertEqual([e.ip for e in entries], ["192.0.2.1"])
