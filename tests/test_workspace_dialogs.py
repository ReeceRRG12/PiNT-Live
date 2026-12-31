"""Exercise encrypted workspace sheets offscreen with synthetic decisions and in-memory job results."""

import gc
import threading
from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit

from pint_live.ui import theme, workspace_dialogs as forms
from pint_live.workspace_files import SaveUncertain, WorkspaceCancelled
from tests.qt import WindowCase, qt, text_of


TARGETS = [
    {"host": "east.example", "vendor": "Cisco IOS"},
    {"host": "192.0.2.8", "vendor": "HP/Aruba"},
    {"host": "east.example", "vendor": "Ruckus"},
]
PHRASE = "  Synthetic café  "


class WorkspaceDialogs(WindowCase):
    def setUp(self):
        super().setUp()
        self.window.resize(1000, 560)
        self.addCleanup(theme.apply, theme.MIDNIGHT)
        # Like app.start(), keep cyclic collection of Qt widgets out of worker threads.
        if gc.isenabled():
            gc.disable()
            self.addCleanup(gc.enable)

    def drive(self, action, prompt, *args, **kwargs):
        """Propagate assertions from Qt callbacks and bound each nested event loop."""
        seen, errors = [], []

        def interact():
            try:
                sheet = self.window.sheets[-1]
                seen.append(sheet)
                action(sheet)
            except Exception as exc:
                errors.append(exc)
                if self.window.sheets:
                    self.window.sheets[-1].close_with()

        def expired():
            errors.append(AssertionError("Workspace sheet did not close"))
            if self.window.sheets:
                self.window.sheets[-1]._loop.quit()

        click = QTimer(singleShot=True)
        guard = QTimer(singleShot=True)
        click.timeout.connect(interact)
        guard.timeout.connect(expired)
        click.start(0)
        guard.start(2000)
        try:
            result = prompt(self.window, *args, **kwargs)
        finally:
            click.stop()
            guard.stop()
        if errors:
            raise errors[0]
        self.assertFalse(self.window.sheets)
        sheet, = seen
        # Inspect before Qt processes deferred deletion. Sheet must never cache a secret.
        self.assertNotIsInstance(sheet._result, (str, tuple))
        for field in sheet.findChildren(QLineEdit):
            self.assertEqual(field.text(), "")
            self.assertFalse(field.isUndoAvailable())
        if hasattr(sheet, "entries"):
            self.assertEqual(sheet.entries.toPlainText(), "")
        return result

    def refused(self, sheet, reason):
        sheet.accept_button.click()
        self.assertIsNone(sheet._result)
        self.assertIn(reason, sheet.problem.text())

    def test_save_defaults_counts_empty_selection_and_exact_passphrase(self):
        limit = "é" * 512

        def save(sheet):
            self.assertTrue(sheet.poll.isChecked())
            self.assertFalse(sheet.targets.isChecked())
            self.assertFalse(sheet.entries.isVisible())
            labels = " ".join(text_of(sheet))
            for phrase in ("2 results", "3 targets", "no reset or recovery", "previous copies", "Excludes logins"):
                self.assertIn(phrase, labels)
            sheet.poll.click()
            self.refused(sheet, "Choose")
            sheet.poll.click()
            for field in (sheet.passphrase, sheet.confirmation):
                self.assertEqual(field.echoMode(), QLineEdit.Password)
            for invalid in ("x" * 15, " " * 16, limit + "x"):
                sheet.passphrase.setText(invalid)
                sheet.confirmation.setText(invalid)
                self.refused(sheet, "1,024")
            sheet.passphrase.setText(PHRASE)
            for different in (PHRASE.strip(), PHRASE.replace("é", "e\u0301")):
                sheet.confirmation.setText(different)
                self.refused(sheet, "differ")
            sheet.passphrase.setText(limit)
            sheet.confirmation.setText(limit)
            sheet.accept_button.click()

        result = self.drive(save, forms.ask_save, poll_count=2, targets=TARGETS)
        self.assertEqual(result, (True, False, limit, limit))

    def test_a_kept_list_starts_ticked_and_still_needs_a_review(self):
        def save(sheet):
            self.assertTrue(sheet.targets.isChecked())
            self.assertTrue(sheet.entries.isVisible())
            self.assertFalse(sheet.reviewed.isChecked())
            self.refused(sheet, "hosts and vendors")
            sheet.close_with()
        self.assertIsNone(self.drive(save, forms.ask_save, poll_count=2, targets=TARGETS, include_targets=True))

        def empty(sheet):
            self.assertFalse(sheet.targets.isChecked())
            sheet.close_with()
        self.drive(empty, forms.ask_save, poll_count=2, targets=[], include_targets=True)

    def test_a_host_the_list_cannot_hold_is_named_before_the_passphrase(self):
        def save(sheet):
            sheet.targets.click()
            self.refused(sheet, "core_sw1")
            sheet.targets.click()
            self.refused(sheet, "at least 16 characters")
            sheet.close_with()
        self.drive(save, forms.ask_save, poll_count=2, targets=[*TARGETS, {"host": "core_sw1", "vendor": "Ruckus"}])

    def test_targets_only_need_deliberate_review_in_both_themes(self):
        def save(sheet):
            self.assertFalse(sheet.poll.isEnabled())
            self.assertFalse(sheet.targets.isChecked())
            sheet.targets.click()
            self.refused(sheet, "hosts and vendors")
            sheet.reviewed.click()
            sheet.targets.click()
            sheet.targets.click()
            self.assertFalse(sheet.reviewed.isChecked())
            qt.processEvents()
            self.assertTrue(self.window.rect().contains(sheet.panel.geometry()))
            self.assertGreater(sheet.area.verticalScrollBar().maximum(), 0)
            self.assertTrue(sheet.entries.isVisible())
            sheet.reviewed.click()
            sheet.passphrase.setText(PHRASE)
            sheet.confirmation.setText(PHRASE)
            sheet.accept_button.click()

        for mode in (theme.DAYLIGHT, theme.MIDNIGHT):
            theme.apply(mode)
            result = self.drive(save, forms.ask_save, poll_count=0, targets=TARGETS)
            self.assertEqual(result, (False, True, PHRASE, PHRASE))

    def test_review_lists_all_pairs_in_order_and_requires_confirmation(self):
        def review(sheet):
            self.assertTrue(sheet.entries.isReadOnly())
            self.assertEqual(sheet.entries.textInteractionFlags(), Qt.NoTextInteraction)
            lines = sheet.entries.toPlainText().splitlines()
            self.assertEqual(len(lines), len(TARGETS))
            for number, (line, target) in enumerate(zip(lines, TARGETS), 1):
                self.assertTrue(line.startswith(f"{number}."))
                self.assertIn(target["host"], line)
                self.assertIn(target["vendor"], line)
                self.assertEqual("Repeated host" in line, number != 2)
            self.refused(sheet, "Confirm")
            self.assertFalse(sheet.reviewed.isChecked())
            sheet.reviewed.click()
            sheet.accept_button.click()

        self.assertTrue(self.drive(review, forms.review_targets, TARGETS))
        self.assertFalse(self.drive(lambda sheet: sheet.cancel_button.click(), forms.review_targets, TARGETS))
        self.assertFalse(self.logins)
        self.assertFalse(self.window.space.switches)

    def test_unlock_and_cancel_clear_fields(self):
        def unlock(sheet):
            self.assertEqual(sheet.passphrase.echoMode(), QLineEdit.Password)
            self.refused(sheet, "passphrase")
            sheet.passphrase.setText(PHRASE)
            QTest.keyClick(sheet, Qt.Key_Return)

        def cancel(sheet):
            for field in sheet.findChildren(QLineEdit):
                field.setText(PHRASE)
            QTest.keyClick(sheet, Qt.Key_Escape)

        self.assertEqual(self.drive(unlock, forms.ask_unlock), PHRASE)
        self.assertIsNone(self.drive(cancel, forms.ask_unlock))
        self.assertIsNone(self.drive(cancel, forms.ask_save, poll_count=1, targets=[]))

    def test_cancel_discards_open_but_honours_committed_or_uncertain_save(self):
        saved = Path("synthetic.pintlive")
        for outcome in ({"targets": TARGETS}, WorkspaceCancelled(), saved, SaveUncertain("Check the copy.")):
            release = threading.Event()
            observed = []

            def work(cancelled):
                if not release.wait(1):
                    raise AssertionError("Cancel did not reach the worker")
                observed.append((threading.current_thread(), cancelled()))
                if isinstance(outcome, Exception):
                    raise outcome
                return outcome

            def stop(sheet):
                try:
                    sheet.cancel_button.click()
                    self.assertTrue(sheet.isVisible())
                    self.assertTrue(sheet.job.is_alive())
                    self.assertFalse(sheet.cancel_button.isEnabled())
                finally:
                    release.set()

            result = self.drive(stop, forms.run_job, "Workspace", work)
            thread, cancelled = observed[0]
            self.assertIsNot(thread, threading.current_thread())
            self.assertFalse(thread.is_alive())
            self.assertIsNone(thread.work)
            self.assertIsNone(thread.result)
            self.assertTrue(cancelled)
            self.assertEqual(result, saved if outcome is saved else None)
            if isinstance(outcome, SaveUncertain):
                self.tell.assert_called_once_with(self.window, "Workspace", "Check the copy.")
            else:
                self.tell.assert_not_called()

    def test_unexpected_worker_errors_are_private(self):
        def fail(cancelled):
            raise OSError("synthetic secret")

        self.assertIsNone(self.drive(lambda sheet: None, forms.run_job, "Workspace", fail))
        self.tell.assert_called_once()
        self.assertNotIn("synthetic secret", self.tell.call_args.args[-1])
