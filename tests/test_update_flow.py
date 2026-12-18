"""Check launch preferences and the Tk hand-off without a display or network."""

import json
import tempfile
import threading
import unittest
from pathlib import Path
from queue import Queue
from unittest.mock import Mock, patch

from pint_live import update_settings
from pint_live.ui import update_controller as controller
from pint_live.updates import Cancelled, Release, UpdateError

RELEASE = Release("0.9.0", "Notes", "PiNT-Live-v0.9.0-Windows-x64.exe", 1000, None)


class UpdateFlowTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "PiNT Live" / "updates.json"
        self.enterContext(patch.object(update_settings, "_path", return_value=self.path))
        self.check = self.enterContext(patch.object(controller, "check_for_updates", return_value=None))
        self.dialog = self.enterContext(patch.object(controller, "UpdateDialog"))
        self.messages = Queue()
        self.root = Mock()
        self.about = Mock()

    def launch(self):
        self.ui = controller.UpdateController(self.root, self.about, self.messages)

    def receive(self):
        kind, *message = self.messages.get(timeout=3)
        self.assertEqual(kind, "update")
        self.ui.handle(*message)

    def test_off_by_default_and_persists_only_the_preference(self):
        self.launch()
        self.root.after_idle.assert_not_called()
        self.check.assert_not_called()
        self.about.set_automatic.assert_called_once_with(False)
        self.assertFalse(self.path.exists())
        self.about.on_auto_change(True)
        self.assertEqual(json.loads(self.path.read_text()), {"check_on_launch": True})
        self.launch()
        self.about.set_automatic.assert_called_with(True)
        self.root.after_idle.assert_called_once()
        self.about.on_auto_change(False)
        self.assertFalse(update_settings.automatic_checks())
        self.root.after_idle.call_args.args[0]()
        self.check.assert_not_called()

    def test_unknown_keys_survive_and_invalid_data_never_enables_checks(self):
        self.path.parent.mkdir()
        self.path.write_text('{"check_on_launch": "false", "other": 42}')
        self.assertFalse(update_settings.automatic_checks())
        update_settings.save_automatic_checks(True)
        self.assertEqual(json.loads(self.path.read_text())["other"], 42)
        self.path.write_text("corrupt")
        self.launch()
        self.root.after_idle.assert_not_called()
        self.about.on_auto_change(True)
        self.about.set_automatic.assert_called_with(False)
        self.assertIn("Could not save", self.about.set_check_status.call_args.args[0])
        self.assertEqual(self.path.read_text(), "corrupt")

    def test_failed_write_preserves_last_preference_and_cleans_up(self):
        update_settings.save_automatic_checks(True)
        self.launch()
        with patch.object(Path, "replace", side_effect=PermissionError):
            self.about.on_auto_change(False)
        self.about.set_automatic.assert_called_with(True)
        self.assertTrue(update_settings.automatic_checks())
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_launch_check_on_worker_is_silent_offline_and_manual_check_reports_failure(self):
        threads = []

        def offline():
            threads.append(threading.current_thread())
            raise OSError("private network details")

        update_settings.save_automatic_checks(True)
        self.check.side_effect = offline
        self.launch()
        self.check.assert_not_called()
        self.root.after_idle.call_args.args[0]()
        self.receive()
        self.assertIsNot(threads[0], threading.current_thread())
        self.dialog.assert_not_called()
        self.about.set_check_status.assert_called_with("", False)
        self.about.on_check()
        self.receive()
        message, busy = self.about.set_check_status.call_args.args
        self.assertFalse(busy)
        self.assertIn("connection", message)
        self.assertNotIn("private", message)

    def test_manual_current_and_duplicate_check(self):
        self.launch()
        self.about.on_check()
        self.about.on_check()
        self.receive()
        self.check.assert_called_once()
        self.dialog.assert_not_called()
        self.about.set_check_status.assert_called_with("PiNT Live is up to date.", False)

    def test_automatic_offer_never_starts_a_download_and_can_be_dismissed(self):
        update_settings.save_automatic_checks(True)
        self.check.return_value = RELEASE
        self.launch()
        with patch.object(controller, "download_update") as download:
            self.root.after_idle.call_args.args[0]()
            self.receive()
            self.about.on_check()
            self.dialog.return_value.lift.assert_called_once()
            self.dialog.call_args.args[4]()
            download.assert_not_called()
        self.assertIsNone(self.ui.dialog)

    @patch.object(controller.filedialog, "askdirectory")
    @patch.object(controller, "download_update")
    def test_download_cancel_and_shutdown_signal_worker(self, download, choose):
        def transfer(release, folder, stop, progress):
            progress(500)
            if stop.wait(3):
                raise Cancelled
            raise UpdateError("No stop signal")

        download.side_effect = transfer
        choose.return_value = str(self.path.parent)
        self.launch()
        self.check.return_value = RELEASE
        for shutdown in (False, True):
            self.about.on_check()
            self.receive()
            _, _, start, cancel, _ = self.dialog.call_args.args
            start()
            self.receive()
            self.ui.dialog.show_progress.assert_called_with(500)
            if shutdown:
                self.ui.shutdown()
            else:
                cancel()
                self.ui.dialog.show_cancelling.assert_called_once()
            self.receive()
            self.assertIsNone(self.ui.dialog)

    @patch.object(controller.filedialog, "askdirectory")
    @patch.object(controller, "download_update")
    def test_folder_dismissal_failure_retry_and_manual_completion(self, download, choose):
        self.launch()
        self.check.return_value = RELEASE
        self.about.on_check()
        self.receive()
        start = self.dialog.call_args.args[2]
        choose.return_value = ""
        start()
        download.assert_not_called()
        choose.return_value = str(self.path.parent)
        saved = self.path.parent / RELEASE.filename
        download.side_effect = [UpdateError("Bad file"), saved]
        start()
        self.receive()
        self.ui.dialog.show_error.assert_called_once_with("Bad file")
        start()
        self.receive()
        self.ui.dialog.show_complete.assert_called_once_with(saved)


if __name__ == "__main__":
    unittest.main()
