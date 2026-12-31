"""Synthetic encrypted sessions through the window, real worker, menus and keyboard."""

import gc
import json
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtCore import QPoint, QTimer, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from pint_live.arp import ArpEntry, ArpTable
from pint_live.core.workspace import Switch
from pint_live.models import Poll
from pint_live.saved_poll import load_poll, poll_document, save_poll
from pint_live.ui import app, dialogs, theme, workspace_dialogs as forms
from pint_live.ui.widgets import Label
from pint_live.workspace_codec import WorkspaceError
from pint_live.workspace_files import read_workspace, write_workspace
from tests.qt import WindowCase, parsed, qt, wait_until

PHRASE = "  Synthetic two sites 日本語  "
HOST = "desk.example.invalid"
TARGETS = [{"host": HOST, "vendor": vendor} for vendor in ("Ruckus", "Cisco IOS")]


def addresses():
    return ArpTable([Path("synthetic-import")], [ArpEntry("192.0.2.80", "000000000001", "synthetic-label")])


class WorkspaceWindow(WindowCase):
    def setUp(self):
        super().setUp()
        self.w = self.window
        self.ctrl = self.w.workspaces
        self.path = self.folder / "one.pintlive"
        self.addCleanup(theme.apply, theme.MIDNIGHT)
        if gc.isenabled():
            gc.disable()
            self.addCleanup(gc.enable)
        self.w.resize(1000, 560)
        self.w.activateWindow()
        qt.processEvents()

    def shortcut(self, key, shift=True):
        modifiers = Qt.ControlModifier
        if shift:
            modifiers |= Qt.ShiftModifier
        QTest.keyClick(self.w, key, modifiers)

    def drive(self, command, *steps):
        """Operate each interactive sheet once. Always give stalled sheets a way out."""
        remaining = list(steps)
        errors, seen = [], []
        timer, guard = QTimer(), QTimer(singleShot=True)

        def inspect():
            if not self.w.sheets:
                return
            form = self.w.sheets[-1]
            if isinstance(form, forms._Progress) or form in seen:
                return
            seen.append(form)
            try:
                remaining.pop(0)(form)
            except Exception as error:
                errors.append(error)
                form.close_with()

        def expired():
            errors.append(AssertionError("Workspace action timed out"))
            if self.w.sheets:
                self.w.sheets[-1].close_with()

        timer.timeout.connect(inspect)
        guard.timeout.connect(expired)
        timer.start(10)
        guard.start(6000)
        try:
            command()
        finally:
            timer.stop()
            guard.stop()
        if errors:
            raise errors[0]
        self.assertFalse(remaining)
        self.assertFalse(self.w.sheets)
        self.assertFalse(self.ctrl.busy)

    def save_both(self, form):
        self.assertIsInstance(form, forms._Save)
        self.assertTrue(form.poll.isChecked())
        self.assertFalse(form.targets.isChecked())
        form.targets.setChecked(True)
        form.reviewed.setChecked(True)
        form.passphrase.setText(PHRASE)
        form.confirmation.setText(PHRASE)
        form.accept_button.click()

    def unlock(self, form):
        self.assertIsInstance(form, forms._Unlock)
        form.passphrase.setText(PHRASE)
        form.accept_button.click()

    def review(self, form):
        self.assertIsInstance(form, forms._Review)
        form.reviewed.setChecked(True)
        form.accept_button.click()

    def test_save_lock_unlock_between_sites_by_menu_and_keyboard(self):
        w = self.w
        self.polled(parsed(hostname="studio-A", raw_outputs={"show": "synthetic raw"}))
        old = w.space
        old.addresses = addresses()
        old.port_baseline = Poll([parsed(hostname="baseline-A")])
        old.switches = [Switch(**row) for row in TARGETS]
        old.switches[0].username = "per-row"
        old.switches[0].password = "row-credential"
        w.switches.username.setText("synthetic-user")
        w.switches.password.setText("synthetic-password")
        w.switches.enable_password.setText("synthetic-enable")
        w.switches.refresh()
        old.protocol = "Telnet"
        self.choose_file(self.path)
        self.assertIn(self.ctrl.save_action, self.ctrl.menu.actions())
        self.drive(lambda: self.shortcut(Qt.Key_S), self.save_both)
        self.assertTrue(self.ctrl.protected, self.tell.call_args)
        self.assertFalse(self.ctrl.pending())
        record = read_workspace(self.path, PHRASE)
        self.assertEqual(record["targets"], TARGETS)
        for marker in ("synthetic raw", "row-credential", "synthetic-user", "synthetic-enable",
                       "synthetic-label", "synthetic-import", "baseline-A", "Telnet"):
            self.assertNotIn(marker, json.dumps(record))
        first = old.switches[0]
        old_ids = [item.row_id for item in old.switches]
        undo = Mock()
        w.toast.say("Site A", "Undo", undo)
        self.shortcut(Qt.Key_L)
        self.assertFalse(self.ctrl.protected)
        self.assertFalse(w.space.results or w.space.switches or w._file or w.toast._run)
        self.assertFalse(old.password or first.password)
        self.assertFalse(old.switches or old.results or old.addresses or old.port_baseline)
        w.toast._act()
        undo.assert_not_called()
        w._set_appearance(theme.DAYLIGHT)
        w.switches.password.setText("second-site")
        w.space.add("second.example.invalid")
        w.space.addresses = addresses()
        w.switches.refresh()
        self.drive(lambda: self.shortcut(Qt.Key_O), self.unlock, self.review)
        self.assertTrue(self.ctrl.protected, self.tell.call_args)
        self.assertIs(w._stack.currentWidget(), w.results)
        self.assertEqual(w.space.results[0].hostname, "studio-A")
        self.assertFalse(w.results.raw_action.isEnabled())
        self.assertEqual(self.ctrl.targets(), TARGETS)
        self.assertTrue(all(item.row_id not in old_ids for item in w.space.switches))
        self.assertEqual(w.space.protocol, "SSH")
        self.assertFalse(w.space.failed or w.space.port_baseline or w.space.addresses or w.space.username)
        self.assertFalse(w.switches.password.text() or w.switches.password.isUndoAvailable())
        self.assertFalse(any(w.space.has_login(item) for item in w.space.switches))
        self.assertEqual(self.logins, [])
        self.assertFalse(w.grab().isNull())
        self.assertFalse(self.tell.called)

    def test_failed_unlock_cancel_or_failed_view_keeps_the_session(self):
        write_workspace(self.path, PHRASE, PHRASE, targets=TARGETS)
        self.choose_file(self.path)
        self.w.space.add("old.example.invalid")
        self.w.switches.password.setText("original")
        old = self.w.space
        with patch.object(forms, "ask_unlock", return_value="wrong password"):
            self.ctrl.open_action.trigger()
        self.assertIn("Cannot unlock", self.tell.call_args.args[2])
        self.drive(self.ctrl.open, self.unlock, lambda form: form.cancel_button.click())
        with patch.object(self.w, "_data_pages", side_effect=ValueError("private detail")):
            self.drive(self.ctrl.open, self.unlock, self.review)
        self.assertIs(old, self.w.space)
        self.assertEqual(old.password, "original")
        self.assertFalse(self.ctrl.protected)
        self.assertNotIn("private detail", str(self.tell.call_args))
        self.assertEqual(self.logins, [])

    def test_targets_only_edit_duplicate_then_save_shortcut_and_cancel_lock(self):
        write_workspace(self.path, PHRASE, PHRASE, targets=TARGETS)
        self.choose_file(self.path)
        self.drive(self.ctrl.open_action.trigger, self.unlock, self.review)
        self.assertFalse(self.w.space.results)
        self.assertIs(self.w._stack.currentWidget(), self.w.switches)
        first, other = self.w.space.switches
        form = dialogs.EditSwitch(self.w, self.w.space, first)
        form.username.setText("updated")
        form.accept()
        self.assertEqual(first.username, "updated")
        self.assertFalse(other.username)
        form.deleteLater()
        self.w.space.add("new.example.invalid")
        self.w.switches.refresh()
        self.drive(lambda: self.shortcut(Qt.Key_L), lambda sheet: sheet.cancel_button.click())
        self.assertTrue(self.w.switches.isVisible())
        self.assertTrue(self.ctrl.pending())
        second = self.folder / "second.pintlive"
        self.choose_file(second)
        with patch.object(forms, "ask_save", return_value=(False, True, PHRASE, PHRASE)):
            self.shortcut(Qt.Key_S, shift=False)
        self.assertEqual(len(read_workspace(second, PHRASE)["targets"]), 3)
        self.assertFalse(self.ctrl.pending())
        self.ctrl.lock_action.trigger()
        self.assertFalse(self.w.space.switches)

    def test_legacy_migration_preserves_source_and_offset_ignores_live_list(self):
        src = self.folder / "plain.json"
        doc = poll_document(Poll([parsed()], app_version="1.6.0"))
        stamp = "2026-12-30T10:09:11+05:30"
        doc["switches"][0]["polled_at"] = stamp
        src.write_text(json.dumps(doc))
        initial = src.read_bytes()
        self.w.space.add("different-site.example.invalid")
        self.choose_file(src)
        self.w.open_poll()
        self.choose_file(self.path)
        with patch.object(forms, "ask_save", return_value=(True, False, PHRASE, PHRASE)):
            self.ctrl.save()
        record = read_workspace(self.path, PHRASE)
        self.assertEqual(record["poll"]["app_version"], "1.6.0")
        self.assertEqual(record["poll"]["switches"][0]["polled_at"], stamp)
        self.assertEqual(record["targets"], [])
        self.assertTrue(self.ctrl.pending())
        self.assertEqual(src.read_bytes(), initial)
        self.drive(self.ctrl.lock, lambda form: form.accept_button.click())
        self.drive(self.ctrl.open, self.unlock)
        self.assertFalse(self.w.space.switches)
        self.assertEqual(self.w.space.poll.taken_at, load_poll(src).taken_at)
        self.assertEqual(self.logins, [])

    def test_conversion_rejects_hidden_unknown_raw_or_duplicate_original_fields(self):
        path = self.folder / "legacy.json"
        doc = json.dumps(poll_document(Poll([parsed()])))
        with patch.object(forms, "ask_save", return_value=(True, False, PHRASE, PHRASE)), \
                patch.object(forms, "run_job") as worker:
            for prefix in ('"extra":1,', '"format_version":1,', '"raw_outputs":{"one":"two"},'):
                path.write_text(doc.replace('"hostname":', prefix + '"hostname":', 1)
                                if "format_version" not in prefix else "{" + prefix + doc[1:])
                self.choose_file(path)
                self.w.open_poll()
                self.assertTrue(self.w.space.opened)
                self.assertFalse(self.w.space.workspace_eligible)
                self.ctrl.save()
                self.assertIn("Cannot convert", self.tell.call_args.args[1])
            worker.assert_not_called()
        self.polled(parsed())
        self.assertTrue(self.w.space.workspace_eligible)

    def test_partial_save_exports_and_declined_disclosures_keep_changes(self):
        self.polled(parsed(raw_outputs={"show": "RAW"}))
        self.choose_file(self.path)
        with patch.object(forms, "ask_save", return_value=(False, True, PHRASE, PHRASE)):
            self.ctrl.save()
        self.assertTrue(self.ctrl.protected)
        self.assertTrue(self.w.space.at_risk)
        self.w.space.add_addresses(addresses())
        self.ask.return_value = False
        plain, book = self.folder / "export.json", self.folder / "export.xlsx"
        self.choose_file(plain)
        self.ctrl.plain_action.trigger()
        self.assertFalse(plain.exists())
        self.choose_file(book)
        self.w.export(False)
        self.assertIn("ARP/DHCP", self.ask.call_args.args[2])
        self.assertFalse(book.exists())
        self.ask.return_value = True
        self.w.export(False)
        wait_until(lambda: self.w.exporting is None)
        self.assertTrue(book.is_file())
        self.choose_file(plain)
        self.ctrl.plain_action.trigger()
        self.assertNotIn("RAW", plain.read_text())
        self.assertTrue(self.w.space.unsaved and self.w.space.at_risk)
        with patch.object(forms, "ask_save", return_value=None) as prompt:
            self.w.results.save_button.click()
            prompt.assert_called_once()
        self.assertTrue(self.ctrl.pending())

    def test_plain_open_requires_deliberate_exit_and_discards_imports_and_logins(self):
        self.polled(parsed())
        self.choose_file(self.path)
        self.drive(self.ctrl.save_action.trigger, self.save_both)
        self.w.switches.password.setText("site-A")
        self.w.space.addresses = addresses()
        other = save_poll(Poll([parsed(hostname="site-B")]), self.folder / "other.json")
        self.choose_file(other)
        self.ask.return_value = False
        self.w.open_poll()
        self.assertTrue(self.ctrl.protected)
        self.assertEqual(self.w.space.password, "site-A")
        self.ask.return_value = True
        self.w.open_poll()
        self.assertFalse(self.ctrl.protected)
        self.assertEqual(self.w.space.results[0].hostname, "site-B")
        self.assertFalse(self.w.space.addresses or self.w.space.switches or self.w.space.password)

    def test_block_plain_writes_to_a_renamed_workspace_and_protected_extension(self):
        write_workspace(self.path, PHRASE, PHRASE, targets=TARGETS)
        original = self.path.read_bytes()
        self.polled(parsed())
        renamed = self.folder / "copy.json"
        renamed.write_bytes(original)
        for target in (self.path, renamed):
            with self.assertRaises(WorkspaceError):
                save_poll(self.w.space.poll, target)
            with self.assertRaises(WorkspaceError):
                app.excel.export(self.w.space.results, target)
            self.assertEqual(target.read_bytes(), original)

    def test_copy_prompt_guards_table_field_label_and_context_menu(self):
        self.polled(parsed())
        self.ctrl.protected = True
        self.ask.return_value = False
        board = QApplication.clipboard()
        board.setText("safe")
        table = self.w.results.table
        table.select(table.groups[0].rows[0])
        table.copy()
        self.assertEqual(self.ask.call_count, 1)
        edit = dialogs.EditSwitch(self.w, self.w.space, self.w.space.switches[0])
        field = edit.host
        field.selectAll()
        for key in (Qt.Key_C, Qt.Key_X):
            QTest.keyClick(field, key, Qt.ControlModifier)
        self.assertEqual(field.text(), "192.0.2.1")
        pos = QPoint(5, 5)
        QApplication.sendEvent(field, QContextMenuEvent(QContextMenuEvent.Mouse, pos, field.mapToGlobal(pos)))
        popup = QApplication.activePopupWidget()
        next(item for item in popup.actions() if item.text() == "Copy").trigger()
        popup.close()
        label = Label("site", selectable=True)
        label.setParent(self.w)
        label.setSelection(0, 4)
        QTest.keyClick(label, Qt.Key_C, Qt.ControlModifier)
        self.assertEqual(self.ask.call_count, 5)
        self.assertEqual(board.text(), "safe")
        self.ask.return_value = True
        QTest.keyClick(field, Qt.Key_C, Qt.ControlModifier)
        self.assertEqual(board.text(), "192.0.2.1")
        board.clear()
        edit.deleteLater()

    def test_busy_poll_counter_and_export_block_transitions(self):
        self.polled(parsed())
        self.ctrl.protected = True
        before = self.w.space
        for owner, key, value in ((self.w, "polling", True), (self.w, "exporting", before.results),
                                   (before, "stop_counter_check", Mock()), (self.ctrl, "busy", True)):
            with patch.object(owner, key, value):
                self.w._show_state()
                for action in (self.ctrl.open_action, self.ctrl.save_action, self.ctrl.lock_action):
                    self.assertFalse(action.isEnabled())
                self.ctrl.open()
                self.ctrl.save()
                self.ctrl.lock()
                self.assertIs(self.w.space, before)
        self.files.getOpenFileName.assert_not_called()

    def test_failed_save_and_close_during_worker_retain_changes(self):
        self.polled(parsed())
        self.path.write_bytes(b"prior")
        self.choose_file(self.path)
        self.drive(self.ctrl.save_action.trigger, self.save_both)
        self.assertTrue(self.tell.called)
        self.assertFalse(self.ctrl.protected)
        self.assertTrue(self.w.space.at_risk)
        self.assertEqual(self.path.read_bytes(), b"prior")
        self.assertFalse(self.ctrl.busy)
        self.ctrl.protected = True
        self.drive(self.w._ask_to_close, lambda sheet: sheet.cancel_button.click())
        self.assertTrue(self.w.isVisible())
        with patch.object(self.ctrl, "busy", True):
            self.assertFalse(self.w.close())
        self.assertTrue(self.w.isVisible())

    def test_closing_during_authenticated_read_discards_the_result(self):
        import time

        self.choose_file(self.path)
        initial = self.w.space
        initial.add("left.example.invalid")
        cancelled_seen = []

        def paused_read(path, password, *, cancelled):
            until = time.monotonic() + 2
            while not cancelled() and time.monotonic() < until:
                time.sleep(0.005)
            cancelled_seen.append(cancelled())
            return {"poll": None, "targets": TARGETS}

        def request_close():
            if self.w.sheets and isinstance(self.w.sheets[-1], forms._Progress):
                timer.stop()
                self.w.close()

        timer = QTimer(interval=10)
        timer.timeout.connect(request_close)
        with patch.object(forms, "ask_unlock", return_value=PHRASE), \
                patch("pint_live.ui.workspaces.read_workspace", side_effect=paused_read), \
                patch.object(forms, "review_targets", return_value=True) as review:
            timer.start()
            try:
                self.ctrl.open()
            finally:
                timer.stop()
        self.assertEqual(cancelled_seen, [True])
        review.assert_not_called()
        self.assertTrue(self.w.isVisible())
        self.assertFalse(self.ctrl.busy)
        self.assertIs(self.w.space, initial)
        self.assertEqual(initial.switches[0].host, "left.example.invalid")

    def test_a_new_copy_keeps_the_open_list_and_says_when_it_is_left_out(self):
        self.polled(parsed())
        self.w.space.switches = [Switch(**row) for row in TARGETS]
        self.choose_file(self.path)
        with patch.object(forms, "ask_save", return_value=(True, True, PHRASE, PHRASE)) as prompt:
            self.ctrl.save()
            self.assertFalse(prompt.call_args.kwargs["include_targets"])
            first = self.files.return_value.selectFile.call_args.args[0]
            self.assertRegex(first, r"^pint_live_workspace_\d{8}_\d{6}\.pintlive$")
            self.assertNotIn("left out", self.w.toast._text.text())
            self.choose_file(self.folder / "two.pintlive")
            prompt.return_value = (True, False, PHRASE, PHRASE)
            self.ctrl.save()
            self.assertTrue(prompt.call_args.kwargs["include_targets"])
        self.assertIn("The switch list was left out.", self.w.toast._text.text())

    def test_save_before_lock_must_cover_all_pending_changes(self):
        self.polled(parsed())
        self.ctrl.protected = True
        self.choose_file(self.path)

        original_page = self.w._stack.currentWidget()

        def choose_save(sheet):
            self.assertFalse(self.w._stack.currentWidget().isVisible())
            sheet.buttons.itemAt(sheet.buttons.indexOf(sheet.accept_button) - 1).widget().click()

        with patch.object(forms, "ask_save", return_value=(True, False, PHRASE, PHRASE)):
            self.drive(self.ctrl.lock, choose_save)
        self.assertIs(self.w._stack.currentWidget(), original_page)
        self.assertTrue(original_page.isVisible())
        self.assertTrue(self.ctrl.protected)
        self.assertEqual(self.ctrl.pending(), "switch list changes")
        self.assertTrue(self.path.exists())
        self.choose_file(self.folder / "both.pintlive")
        self.drive(self.ctrl.lock, choose_save, self.save_both)
        self.assertFalse(self.ctrl.protected)
        self.assertFalse(self.w.space.switches or self.w.space.results)
        self.assertEqual(len(read_workspace(self.folder / "both.pintlive", PHRASE)["targets"]), 1)

    def test_workspace_menu_fits_the_compact_window(self):
        with patch.object(self.ctrl.menu, "popup") as popup:
            self.ctrl.button.click()
            origin = self.w.mapFromGlobal(popup.call_args.args[0])
            size = self.ctrl.menu.sizeHint()
            self.assertGreaterEqual(origin.y(), 0)
            self.assertLessEqual(origin.y() + size.height(), self.w.height())
            self.assertLessEqual(origin.x() + size.width(), self.w.width())
