"""Checking for updates and downloading one, as the Settings page shows it."""

import json
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from pint_live import update_settings
from pint_live.ui import app, settings_page
from pint_live.ui import update_controller as controller
from pint_live.updates import Cancelled, Release, UpdateError
from tests.qt import WindowCase, wait_until

RELEASE = Release("9.0.0", "**Notes**\n\n<b>raw</b> [safe](https://example.com) ![](https://example.com/x.png)",
                  "PiNT-Live-v9.0.0-Windows-x64.exe", 1000, None)


class UpdateFlowTests(WindowCase):
    def setUp(self):
        self.check = self.enterContext(patch.object(controller, "check_for_updates", return_value=None))
        self.download = self.enterContext(patch.object(controller, "download_update"))
        super().setUp()
        self.preferences = self.folder / "updates.json"
        self.page = self.window.settings

    def reopen(self):
        """Start the app again with the same preferences."""
        self._close(self.window)
        self.window = app.MainWindow()
        self.addCleanup(self._close, self.window)
        self.page = self.window.settings

    def settle(self):
        """Wait for the work in the background to report back."""
        wait_until(lambda: self.window.updates.state not in (controller.CHECKING, controller.DOWNLOADING, controller.CANCELLING))

    def offer(self):
        """Find an update, and choose the test's folder for it."""
        self.check.return_value = RELEASE
        self.page.check_button.click()
        self.settle()
        self.files.getExistingDirectory.return_value = str(self.folder)

    def test_checks_are_off_until_asked_for_and_only_the_choice_is_saved(self):
        self.check.assert_not_called()
        self.assertFalse(self.page.automatic.isChecked())
        self.assertFalse(self.preferences.exists())
        self.page.automatic.click()
        self.assertEqual(json.loads(self.preferences.read_text()), {"check_on_launch": True})
        self.reopen()
        self.settle()
        self.check.assert_called_once()
        self.assertTrue(self.page.automatic.isChecked())
        self.page.automatic.click()
        self.reopen()
        self.check.assert_called_once()

    def test_unknown_preferences_survive_and_damaged_ones_never_enable_checks(self):
        self.preferences.write_text('{"check_on_launch": "false", "other": 42}')
        self.reopen()
        self.check.assert_not_called()
        self.page.automatic.click()
        self.page.appearance._buttons["daylight"].click()
        self.assertEqual(json.loads(self.preferences.read_text()), {"check_on_launch": True, "other": 42, "appearance": "daylight"})
        self.page.appearance._buttons["midnight"].click()

        self.preferences.write_text("corrupt")
        self.reopen()
        self.check.assert_not_called()
        self.page.automatic.click()
        self.assertFalse(self.page.automatic.isChecked())
        self.assertIn("Could not save", self.page.status.text())
        self.assertEqual(self.preferences.read_text(), "corrupt")

    def test_a_failed_save_keeps_the_last_choice_and_leaves_no_file_behind(self):
        update_settings.save_automatic_checks(True)
        self.reopen()
        self.settle()
        with patch.object(Path, "replace", side_effect=PermissionError):
            self.page.automatic.click()
        self.assertTrue(self.page.automatic.isChecked())
        self.assertTrue(update_settings.automatic_checks())
        self.assertEqual(list(self.folder.iterdir()), [self.preferences])

    def test_only_a_check_that_was_asked_for_reports_a_failure(self):
        workers = []

        def offline():
            workers.append(threading.current_thread())
            raise OSError("private network details")

        self.check.side_effect = offline
        update_settings.save_automatic_checks(True)
        self.reopen()
        self.settle()
        self.assertIsNot(workers[0], threading.main_thread())
        self.assertIn("Stable releases", self.page.status.text())
        self.page.check_button.click()
        self.assertFalse(self.page.check_button.isEnabled())
        self.window.updates.check()         # a second one at the same time is ignored
        self.settle()
        self.assertEqual(len(workers), 2)
        self.assertIn("Check your connection", self.page.status.text())
        self.assertNotIn("private", self.page.status.text())

    def test_no_update_says_so(self):
        self.page.check_button.click()
        self.settle()
        self.assertEqual(self.page.status.text(), "PiNT Live is up to date.")
        self.assertFalse(self.page._release.isVisibleTo(self.page))
        self.assertTrue(self.window.update_button.isHidden())

    def test_an_update_is_offered_but_never_downloaded_unasked(self):
        update_settings.save_automatic_checks(True)
        self.check.return_value = RELEASE
        self.reopen()
        self.settle()
        self.assertEqual(self.window.update_button.text(), "Update to 9.0.0")
        self.window.update_button.click()
        self.assertIs(self.window._stack.currentWidget(), self.page)
        self.assertIn("PiNT-Live-v9.0.0-Windows-x64.exe", self.page.detail.text())
        self.download.assert_not_called()
        self.files.getExistingDirectory.return_value = ""       # the folder dialog was cancelled
        self.page.download_button.click()
        self.download.assert_not_called()

    def test_release_notes_fetch_nothing_and_open_only_web_links(self):
        self.offer()
        self.assertEqual(self.page.notes.toPlainText().split()[:3], ["Notes", "<b>raw</b>", "safe"])
        self.assertIsNone(self.page.notes.loadResource(0, app.QUrl("https://example.com/x.png")))
        with patch.object(settings_page, "open_link") as opened:
            for link in ("file:///etc/passwd", "javascript:alert(1)", "https://example.com"):
                self.page.notes.anchorClicked.emit(app.QUrl(link))
        opened.assert_called_once_with("https://example.com")

    def test_a_download_can_be_cancelled_or_ended_by_closing_the_app(self):
        def transfer(release, folder, stop, progress):
            progress(500)
            if stop.wait(5):
                raise Cancelled
            raise UpdateError("Nobody stopped it")

        self.download.side_effect = transfer
        self.offer()
        for finish in (self.page.cancel_button.click, self.window.updates.shutdown):
            self.page.download_button.click()
            wait_until(lambda: self.window.updates.received == 500)
            self.assertEqual((self.page.progress.value(), self.page.detail.text()), (50, "50%, 0.0 of 0.0 MB"))
            self.assertFalse(self.page.download_button.isVisibleTo(self.page))
            finish()
            self.settle()
            self.assertEqual(self.page.status.text(), "Download cancelled.")
            self.assertTrue(self.page.download_button.isVisibleTo(self.page))

    def test_a_failed_download_can_be_tried_again_and_a_finished_one_is_shown(self):
        saved = self.folder / RELEASE.filename
        self.offer()
        for problem, message in (
            (UpdateError("The file did not match its SHA-256"), "The file did not match its SHA-256"),
            (FileExistsError(), "A file with that name already exists"), (OSError("private path"), "Download failed"),
        ):
            self.download.side_effect = problem
            self.page.download_button.click()
            self.settle()
            self.assertIn(message, self.page.status.text())
            self.assertNotIn("private", self.page.status.text())
        self.download.side_effect = None
        self.download.return_value = saved
        self.page.download_button.click()
        self.settle()
        self.assertEqual(self.page.status.text(), "File size and SHA-256 verified.")
        self.assertIn(str(saved), self.page.saved.text())
        self.assertTrue(self.page.show_button.isVisibleTo(self.page))
        self.assertFalse(self.page.check_button.isEnabled(), "quit and open the new version")


if __name__ == "__main__":
    unittest.main()
