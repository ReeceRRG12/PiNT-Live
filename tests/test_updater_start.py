import tempfile
import unittest
from pathlib import Path


class DataChecks(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_failed_start_leaves_the_controls_available(self):
        from unittest.mock import patch
        from pint_live.ui.update_controller import UpdateController, AVAILABLE, IDLE
        checker = UpdateController(allow_launch_check=False)
        with patch("pint_live.ui.update_controller.Thread.start", side_effect=RuntimeError):
            checker.check()
            self.assertEqual((checker.state, checker.problem), (IDLE, True))
            checker.state = AVAILABLE
            checker.download(self.folder)
            self.assertEqual((checker.state, checker.problem), (AVAILABLE, True))
