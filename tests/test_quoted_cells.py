import tempfile
import unittest
from pathlib import Path


class DataChecks(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_quoted_and_shifted_names(self):
        from pint_live.dhcp import load_dhcp_file, DhcpLoadError
        f = self.folder / "names.csv"
        f.write_bytes(b'IP,MAC,Name\r\n192.0.2.1,001122334455,"Lobby, ""AP"""\r\n')
        self.assertEqual(load_dhcp_file(f).entries[0].hostname, 'Lobby, "AP"')
        f.write_bytes(b"IP;MAC;Name\r192.0.2.1;001122334455;Luz, A\r")
        self.assertEqual(load_dhcp_file(f).entries[0].hostname, "Luz, A")
        f.write_text('IP,MAC,Name,State\n192.0.2.1,001122334455,Lobby, AP,Expired\n')
        with self.assertRaises(DhcpLoadError):
            load_dhcp_file(f)

    def test_a_quoted_comma_cannot_move_expiry_into_an_optional_column(self):
        from pint_live.dhcp import load_dhcp_file

        path = self.folder / "leases.csv"
        for name in ("'Lobby, AP'", ' "Lobby, AP"'):
            with self.subTest(name=name):
                path.write_text("IP,MAC,Name,State,Reserved\n"
                                f"192.0.2.1,001122334455,{name},Expired\n"
                                "192.0.2.2,001122334456,OK,Active,No\n")
                self.assertEqual([entry.ip for entry in load_dhcp_file(path).entries], ["192.0.2.2"])
