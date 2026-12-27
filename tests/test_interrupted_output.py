"""Regression checks for interrupted output files."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook

from pint_live.exporters.excel import export
from pint_live.saved_poll import save_poll
from scripts.av_example import sample


class SaveTests(unittest.TestCase):
    def test_baseline_does_not_take_over_an_unrelated_part_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "poll.json"
            other = path.with_name("poll.json.part")
            other.write_bytes(b"unrelated")
            save_poll(sample(), path)
            self.assertEqual(other.read_bytes(), b"unrelated")

    def test_interrupted_excel_write_preserves_previous_workbook(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.xlsx"
            path.write_bytes(b"original")

            def interrupted(_book, file):
                file.write(b"incomplete") if hasattr(file, "write") else Path(file).write_bytes(b"incomplete")
                raise OSError("Disk full")

            with patch.object(Workbook, "save", interrupted), self.assertRaises(OSError):
                export(sample(), path)
            self.assertEqual(path.read_bytes(), b"original")
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_failed_replace_leaves_both_previous_files_intact(self):
        with tempfile.TemporaryDirectory() as directory:
            for write, name in ((save_poll, "poll.json"), (export, "report.xlsx")):
                with self.subTest(name=name):
                    path = Path(directory) / name
                    path.write_bytes(b"original")
                    with patch.object(Path, "replace", side_effect=PermissionError), self.assertRaises(PermissionError):
                        write(sample(), path)
                    self.assertEqual(path.read_bytes(), b"original")
                    self.assertEqual(set(Path(directory).iterdir()), {path})
                    path.unlink()
