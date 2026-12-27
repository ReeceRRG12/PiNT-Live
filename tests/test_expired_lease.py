import tempfile
import unittest
from pathlib import Path


class DataChecks(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_reservations_default_cannot_resurrect_a_non_reservation(self):
        from pint_live.dhcp import load_dhcp_file
        path = self.folder / "leases.csv"
        path.write_text("IP,MAC,State,Reserved\n192.0.2.1,001122334455,Expired,No\n"
                        "192.0.2.2,001122334456,Inactive,Yes\n")
        table = load_dhcp_file(path, default_assignment="DHCP reserved")
        self.assertEqual([e.ip for e in table.entries], ["192.0.2.2"])
