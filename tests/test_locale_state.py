import tempfile
import unittest
from pathlib import Path


class DataChecks(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_unfamiliar_non_ascii_status_is_not_a_lease(self):
        from pint_live.dhcp import load_dhcp_file
        path = self.folder / "leases.csv"
        for field in ("State", "Type", "Reserved"):
            path.write_text(f"IP,MAC,{field}\n192.0.2.1,001122334455,已过期\n", encoding="utf-8")
            self.assertEqual(load_dhcp_file(path).entries[0].ip_assignment, "Unknown")
