"""Drive the real Qt poll and approval sheets with synthetic SSH identities."""

import threading
from unittest.mock import patch
from zipfile import ZipFile

import paramiko
from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QScrollArea

from pint_live import update_settings
from pint_live.core.host_keys import HostKeyError, HostKeyPolicy, save_approved
from pint_live.core.session import SessionError, SwitchTarget
from pint_live.exporters.excel import export
from pint_live.poll_errors import LOGIN_REFUSED
from pint_live.saved_poll import save_poll
from pint_live.ui import app, dialogs, theme
from pint_live.ui.av import AvScope
from scripts.av_example import STAGE, Replay, stage
from tests.qt import MadeUpSwitch, WindowCase, rows, text_of, while_open


class HostKeyFlowTests(WindowCase):
    def setUp(self):
        super().setUp()
        self.key = paramiko.ECDSAKey.generate()
        self.contacts = []
        self.file = self.folder / "known_hosts"
        self.enterContext(patch.object(app, "open_session", self._handshake))

    def _handshake(self, target, device_type):
        self.contacts.append(target.host)
        HostKeyPolicy(target.host, 22).missing_host_key(None, target.host, self.key)
        return self._connect(target, device_type)

    def _review(self, host, key=None):
        with self.assertRaises(HostKeyError) as caught:
            HostKeyPolicy(host, 22).missing_host_key(None, host, key or self.key)
        return caught.exception.review

    def test_twenty_first_connections_one_sheet_retry_only_approved(self):
        hosts = [f"192.0.2.{i}" for i in range(1, 21)]
        self.window.space.at_once = 20
        self.network = {host: MadeUpSwitch(f"SW-{i}") for i, host in enumerate(hosts)}
        self.window.resize(1000, 560)
        seen = []
        run = dialogs.NewHostKeys.run

        def inspect(sheet, focus):
            def choose():
                try:
                    seen.append((len(self.contacts), len(self.logins), sheet.accept_button.isEnabled(),
                                 [c.isChecked() for c in sheet.checks.values()], text_of(sheet),
                                 self.window.rect().contains(sheet.panel.geometry())))
                    for i in (1, 19):
                        list(sheet.checks.values())[i].click()
                    sheet.accept_button.click()
                finally:
                    if sheet._result is None:
                        sheet.close_with()
            QTimer.singleShot(0, choose)
            return run(sheet, focus)

        with patch.object(dialogs.NewHostKeys, "run", inspect):
            self.start_poll(*hosts)
            self.finish_poll()
        self.assertEqual(len(seen), 1)
        count, logins, enabled, checked, labels, fits = seen[0]
        self.assertEqual((count, logins, enabled, checked, fits), (20, 0, False, [False] * 20, True))
        self.assertEqual(labels.count(self.key.fingerprint), 20)
        self.assertEqual(labels.count(self.key.get_name()), 20)
        self.assertTrue(set(hosts).issubset(labels))
        approved = [hosts[1], hosts[19]]
        self.assertCountEqual(self.contacts, hosts + approved)
        self.assertCountEqual([login[0] for login in self.logins], approved)
        self.assertEqual([switch.host for switch in self.window.space.results], approved)
        self.assertEqual(len(self.window.space.failed), 18)
        self.assertEqual(set(paramiko.HostKeys(str(self.file)).keys()), set(approved))

    def test_an_approved_retry_that_fails_does_not_hide_what_was_read(self):
        hosts = ["192.0.2.1", "192.0.2.2", "192.0.2.3"]
        save_approved([self._review(host) for host in hosts[:2]])
        self.network = {host: MadeUpSwitch(host) for host in hosts[:2]}
        self.network[hosts[2]] = SessionError(LOGIN_REFUSED)
        with patch.object(dialogs, "review_host_keys", side_effect=lambda _, pending: set(pending)), \
                patch.object(self.window.toast, "say") as say:
            self.start_poll(*hosts)
            self.finish_poll()
            say.assert_not_called()
            self.assertIs(self.window._stack.currentWidget(), self.window.results)
            self.assertEqual((len(self.window.space.results), len(self.window.space.failed)), (2, 1))
            self.window.retry()         # This one is a poll of its own.
            self.finish_poll()
            self.assertIn("No switch could be read", say.call_args.args[0])

    def test_changed_keys_are_separate_and_return_cancels_by_default(self):
        first = paramiko.ECDSAKey.generate()
        save_approved([self._review(host, first) for host in ("one", "two")])
        self.network = {host: MadeUpSwitch(host) for host in ("one", "two", "three")}
        seen = []
        run = dialogs.ChangedHostKey.run

        def inspect(sheet, focus):
            def decide():
                seen.append((focus.text(), text_of(sheet)))
                if len(seen) == 1:
                    QTest.keyClick(sheet, Qt.Key_Return)
                else:
                    sheet.accept_button.click()
            QTimer.singleShot(0, decide)
            return run(sheet, focus)

        with patch.object(dialogs.NewHostKeys, "run", return_value=None) as new, \
                patch.object(dialogs.ChangedHostKey, "run", inspect):
            self.start_poll("one", "two", "three")
            self.finish_poll()
        new.assert_called_once()
        self.assertEqual(len(seen), 2)
        for focus, labels in seen:
            self.assertEqual(focus, "Cancel")
            self.assertIn(first.fingerprint, labels)
            self.assertIn(self.key.fingerprint, labels)
        self.assertEqual([item[0] for item in self.logins], ["two"])
        self.assertEqual(HostKeyPolicy("one", 22).previous, first)
        self.assertEqual(HostKeyPolicy("two", 22).previous, self.key)
        self.assertIsNone(HostKeyPolicy("three", 22).previous)

    def test_retry_after_cancelling_and_failed_save_never_sends_password(self):
        self.network = {"core": MadeUpSwitch("CORE")}
        with patch.object(dialogs.NewHostKeys, "run", return_value=None):
            self.start_poll("core")
            self.finish_poll()
        self.assertFalse(self.file.exists())
        with patch.object(dialogs, "review_host_keys", side_effect=lambda _, pending: set(pending)):
            with patch("pathlib.Path.replace", side_effect=PermissionError):
                self.window.retry()
                self.finish_poll()
            self.tell.assert_called_once()
            self.assertFalse(self.file.exists())
            self.assertEqual(self.logins, [])
            self.window.retry()
            self.finish_poll()
        self.assertEqual(len(self.contacts), 4)
        self.assertEqual(len(self.logins), 1)

    def test_av_approval_retains_scope_and_does_not_pick_up_other_rows(self):
        self.network = {STAGE: Replay(stage(True))}
        page = self.window.switches
        page.username.setText("operator")
        page.password.setText("login-only")
        switch, _ = self.window.space.add(f"{STAGE} extra", "Cisco IOS")
        page.refresh()
        page.table.select(switch)

        def choose(_, pending):
            page.table.clearSelection()
            return set(pending)

        with patch.object(AvScope, "run", return_value=(("20", "30"), ("20",))), \
                patch.object(dialogs, "review_host_keys", side_effect=choose):
            page.av_button.click()
            self.finish_poll()
        self.assertEqual(self.contacts, [STAGE, STAGE])
        self.assertEqual(self.window.space.av_vlans, ["20", "30"])
        self.assertEqual(self.window.space.expect_querier, ["20"])
        self.assertIn("show ip igmp snooping", self.network[STAGE].commands)
        self.assertFalse(self.window.space.results[0].raw_outputs)

    def test_stopped_poll_or_edited_destination_cannot_trigger_an_automatic_login(self):
        with patch.object(dialogs, "review_host_keys") as review:
            for change in ("stop", "edit", "telnet"):
                self.contacts.clear()
                started, block = threading.Event(), threading.Event()
                self.addCleanup(block.set)

                def wait(target, device_type):
                    started.set()
                    block.wait(5)
                    return self._handshake(target, device_type)
                with patch.object(app, "open_session", wait):
                    self.start_poll("core")
                    self.assertTrue(started.wait(5))
                    if change == "stop":
                        self.window.stop()
                    elif change == "edit":
                        self.window.space.switches[0].host = "different"
                    else:
                        self.window.space.protocol = "Telnet"
                    block.set()
                    self.finish_poll()
                    self.window.space.remove(self.window.space.switches)
                self.assertEqual(self.contacts, ["core"])
            review.assert_not_called()
        self.assertFalse(self.logins)

    def test_long_dns_name_and_key_type_fit_at_minimum_width(self):
        host = ".".join(["m" * 59] * 4 + ["test"])
        self.window.resize(1000, 560)
        key = self._review(host)
        save_approved([key])
        for sheet in (dialogs.NewHostKeys(self.window, {"one": key}),
                      dialogs.ChangedHostKey(self.window, self._review(host, paramiko.ECDSAKey.generate()))):
            sizes = []

            def inspect():
                scroll = sheet.findChild(QScrollArea)
                sizes.append((self.window.rect().contains(sheet.panel.geometry()),
                              scroll.horizontalScrollBar().maximum() if scroll else 0,
                              host in "".join(text_of(sheet)).replace("\n", "")))
                sheet.close_with()

            while_open(sheet, inspect)
            self.assertEqual(sizes, [(True, 0, True)])

    def test_row_edited_during_approval_cannot_redirect_the_retry(self):
        save_approved([self._review("edge")])
        before = self.file.read_bytes()

        def edit_while_open(window, pending):
            window.space.switches[0].host = "edge"
            return set(pending)

        with patch.object(dialogs, "review_host_keys", side_effect=edit_while_open):
            self.start_poll("core")
            self.finish_poll()
        self.assertEqual(self.contacts, ["core"])
        self.assertEqual(self.logins, [])
        self.assertEqual(self.file.read_bytes(), before)

    def test_enable_password_in_all_forms_and_no_secrets_in_files_or_repr(self):
        page = self.window.switches
        space = self.window.space
        username, password, enable = "operator", "login-only-9d8e", "enable-only-792b "
        page.username.setText(username)
        page.password.setText(password)
        page.enable_password.setText(enable)
        first, second, _ = space.add("one two three", "Cisco IOS")
        page.refresh()
        self.assertEqual(space.login(first).enable_password, enable)
        single = dialogs.EditSwitch(self.window, space, first)
        bulk = dialogs.SetLogin(self.window, [first, second])
        for field in (page.enable_password, single.enable_password, bulk.enable_password):
            self.assertEqual(field.echoMode(), field.EchoMode.Password)
        single.enable_password.setText(" own ")
        while_open(single, single.accept)
        self.assertEqual(space.login(first).enable_password, " own ")
        page.refresh()
        self.assertEqual(rows(page.table)[0][2], "Own")
        bulk.enable_password.setText(enable)
        while_open(bulk, bulk.accept)
        self.assertEqual([s.enable_password for s in (first, second)], [enable, enable])
        self.network = {"one": MadeUpSwitch("SW-01"), "two": RuntimeError(f"error {password}"),
                        "three": RuntimeError(f"error {enable}")}
        with patch.object(dialogs, "review_host_keys", side_effect=lambda _, pending: set(pending)):
            self.window.poll()
            self.finish_poll()
        self.assertEqual(len(space.results), 1)
        self.assertEqual(len(space.unpolled), 2)
        update_settings.save_appearance(theme.DAYLIGHT)
        saved = save_poll(space.poll, self.folder / "data.json")
        workbook = export(space.results, self.folder / "data.xlsx", include_raw_outputs=True)
        target = SwitchTarget(first.host, space.login(first))
        inspected = [repr((target, space.switches, space.poll)).encode(), saved.read_bytes(),
                     update_settings._path().read_bytes(), self.file.read_bytes()]
        with ZipFile(workbook) as archive:
            inspected.extend(archive.read(name) for name in archive.namelist())
        for item in inspected:
            for secret in (password, enable):
                self.assertNotIn(secret.strip().encode(), item)
