import tempfile
import unittest
from pathlib import Path


class DataChecks(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_non_version_values_are_not_current_polls(self):
        import json
        from scripts.av_example import sample
        from pint_live.saved_poll import save_poll, load_poll, SavedPollError
        path = save_poll(sample(), self.folder / "poll.json")
        doc = json.loads(path.read_text())
        for version in ("2", 0, True, -1, 1.5, None):
            with self.subTest(version=version), self.assertRaises(SavedPollError):
                path.write_text(json.dumps(dict(doc, format_version=version)))
                load_poll(path)
