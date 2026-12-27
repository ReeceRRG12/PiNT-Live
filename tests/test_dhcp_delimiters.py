import tempfile
import unittest
from pathlib import Path


class DataChecks(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_optional_tail_and_classic_line_endings(self):
        from pint_live.dhcp import load_dhcp_file
        path = self.folder / "leases.csv"
        for ending, tail in (("\r", ";Last"), ("\n", "")):
            for delimiter in (";", ",", "\t"):
                with self.subTest(ending=ending, delimiter=delimiter):
                    rows = ["IP;MAC;Name", "192.0.2.1;001122334455;Café", "192.0.2.2;001122334456" + tail]
                    path.write_bytes(ending.join(rows).replace(";", delimiter).encode("cp1252"))
                    result = load_dhcp_file(path)
                    self.assertEqual(len(result), 2)
                    self.assertEqual(result.entries[0].hostname, "Café")
