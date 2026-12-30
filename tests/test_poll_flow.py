"""Polling from the window: what each switch is asked, and what happens to the answers."""

import threading
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from pint_live.ui import app
from tests.qt import MadeUpSwitch, WindowCase, parsed, qt, rows, wait_until

REFUSED = "Authentication failed"


class PollTests(WindowCase):
    def statuses(self):
        return [status for *_, status in rows(self.window.switches.table)]

    def test_results_are_shown_and_missing_switches_are_named(self):
        self.network = {
            "192.0.2.1": MadeUpSwitch("SW-01"), "192.0.2.2": ConnectionError(REFUSED),
            "192.0.2.3": MadeUpSwitch("SW-03", refuse="show mac address-table"),
        }
        self.start_poll("192.0.2.1", "192.0.2.2", "192.0.2.3")
        self.finish_poll()
        window = self.window
        self.assertEqual([switch.hostname for switch in window.space.results], ["SW-01", "SW-03"])
        self.assertIs(window._stack.currentWidget(), window.results)
        self.assertEqual([group.title for group in window.results.table.groups], ["SW-01", "SW-03"])
        self.assertEqual([group.warning for group in window.results.table.groups], ["", "show mac address-table was refused"])
        self.assertEqual(window.results.banner.text.text(), f"1 switch not read: 192.0.2.2 ({REFUSED})")
        self.assertEqual(window.results.retry_button.text(), "Retry 1")
        self.assertEqual(self.statuses(), [
            "SW-01 · 1 of 2 ports up", REFUSED, "SW-03 · 1 of 2 ports up · show mac address-table was refused",
        ])
        self.assertIn("Not saved", window.results.subtitle.text())
        self.assertEqual(self.logins[0], ("192.0.2.1", "admin", "secret", "cisco_ios"))

    def test_a_retry_uses_corrected_settings_and_keeps_everything_else(self):
        self.network = {"192.0.2.1": MadeUpSwitch("SW-01"), "192.0.2.2": ConnectionError(REFUSED), "192.0.2.9": MadeUpSwitch("SW-09")}
        self.start_poll("192.0.2.1", "192.0.2.2")
        self.finish_poll()
        window = self.window
        first, = window.space.results
        window.results.search.setText("uplink")
        wait_until(lambda: window.results._query == "uplink")

        failed = window.space.switches[1]
        failed.host, failed.username, failed.password = "192.0.2.9", "other", "right"
        window.space.protocol = "Telnet"
        window.results.retry_button.click()
        self.assertEqual(self.statuses(), ["SW-01 · 1 of 2 ports up", "Waiting"])
        self.finish_poll()
        self.assertEqual(self.logins[2:], [("192.0.2.9", "other", "right", "cisco_ios_telnet")])
        self.assertIs(window.space.results[0], first)
        self.assertEqual([switch.hostname for switch in window.space.results], ["SW-01", "SW-09"])
        self.assertEqual(window.results.search.text(), "uplink")
        self.assertEqual(len(rows(window.results.table)), 4)        # two headings, and a port each
        self.assertTrue(window.results.banner.isHidden())
        self.assertTrue(window.switches.retry_button.isHidden())

    def test_a_new_poll_clears_the_last_one_and_its_filters(self):
        self.network = {"192.0.2.1": MadeUpSwitch("SW-01"), "192.0.2.2": ConnectionError(REFUSED)}
        self.start_poll("192.0.2.1", "192.0.2.2")
        self.finish_poll()
        page = self.window.results
        page.search.setText("nothing like this")
        page.filter._buttons["down"].click()
        self.network = {"192.0.2.1": (hold := MadeUpSwitch("SW-01", threading.Event()))}
        self.window.space.remove(self.window.space.switches[1:])
        self.window.poll()
        self.assertEqual((page.search.text(), page._query, page.filter.value), ("", "", "all"))
        self.assertEqual((self.window.space.results, self.window.space.failed), ([], set()))
        self.assertTrue(page._waiting.isVisibleTo(page) and page.banner.isHidden())
        hold.hold.set()
        self.finish_poll()
        self.assertEqual(len(rows(page.table)), 3)

    def test_stopping_keeps_finished_switches_and_does_not_call_the_rest_failures(self):
        hold = threading.Event()
        self.network = {"192.0.2.1": MadeUpSwitch("SW-01"), "192.0.2.2": MadeUpSwitch("SW-02", hold)}
        self.start_poll("192.0.2.1", "192.0.2.2", "192.0.2.3")
        window = self.window
        wait_until(lambda: window._done == 1 and self.statuses()[1] == "Reading…")
        self.assertEqual(window._poll_count.text(), "1 of 3")
        window.switches.stop_button.click()
        self.assertEqual(window._poll_label.text(), "Stopping…")
        self.assertFalse(window.switches.stop_button.isEnabled())
        hold.set()
        self.finish_poll()
        self.assertEqual([switch.hostname for switch in window.space.results], ["SW-01"])
        self.assertEqual(self.statuses()[1:], ["Stopped before it was read"] * 2)
        self.assertEqual(window.space.failed, set())
        self.assertIn("The poll was stopped first", window.results.banner.text.text())
        self.assertFalse(window.results.retry_button.isVisibleTo(window))
        self.assertTrue(window.switches.stop_button.isEnabled(), "ready for the next poll")

    def test_switches_without_a_login_are_pointed_out_instead_of_polled(self):
        window = self.window
        window.space.add("192.0.2.1 192.0.2.2")
        window.space.switches[0].username, window.space.switches[0].password = "local", "secret"
        window.switches.refresh()
        window.poll()
        self.assertFalse(window.polling)
        self.assertEqual(window.toast._text.text(), "1 switch needs a username and password")
        self.assertEqual([row[2:] for row in rows(window.switches.table)], [["Own local", "Ready"], ["Missing", "Needs a login"]])
        window.switches.username.setText("admin")
        window.switches.password.setText("secret")
        self.assertEqual(rows(window.switches.table)[1][2:], ["Shared", "Ready"])

    def test_nothing_read_stays_on_the_list_where_the_reasons_are(self):
        self.network = {"192.0.2.1": ConnectionError(REFUSED)}
        self.start_poll("192.0.2.1")
        self.finish_poll()
        self.assertIs(self.window._stack.currentWidget(), self.window.switches)
        self.assertIn("No switch could be read", self.window.toast._text.text())
        self.assertEqual(self.window.toast._icon.name, "warning", "a tick would say it went well")
        self.assertEqual(self.window.switches.retry_button.text(), "Retry 1 failed")

    def test_results_kept_nowhere_else_are_not_cleared_without_asking(self):
        self.network = {"192.0.2.1": MadeUpSwitch("SW-01")}
        self.start_poll("192.0.2.1")
        self.finish_poll()
        window = self.window
        self.ask.assert_not_called()
        self.ask.return_value = False
        window._poll_action.trigger()
        self.assertIn("not been saved or exported", self.ask.call_args.args[2])
        self.assertFalse(window.polling)
        self.assertEqual([switch.hostname for switch in window.space.results], ["SW-01"])
        self.assertIs(window._stack.currentWidget(), window.results, "nothing has moved")

        self.ask.reset_mock()
        self.assertFalse(window.close())
        self.assertFalse(window.close(), "pressed again")
        wait_until(lambda: self.ask.called and not window._asking)
        self.ask.assert_called_once()
        self.assertEqual(self.ask.call_args.args[1], "Close PiNT Live?")
        self.assertTrue(window.isVisible())
        self.ask.reset_mock()
        self.choose_file(self.folder / "poll.json")
        window.save_poll()
        window.poll()
        self.finish_poll()
        self.assertEqual(len(self.logins), 2)
        self.ask.assert_not_called()

        self.ask.return_value = True
        window.close()
        wait_until(lambda: not window.isVisible())
        self.assertTrue(window._stop.is_set())

    def test_closing_during_a_poll_asks_once_something_has_been_read(self):
        window, hold = self.window, threading.Event()
        self.addCleanup(hold.set)
        self.network = {"192.0.2.1": MadeUpSwitch("SW-01"), "192.0.2.2": MadeUpSwitch("SW-02", hold)}
        window.space.at_once = 2
        self.start_poll("192.0.2.1", "192.0.2.2")
        wait_until(lambda: window._read)
        self.ask.return_value = False
        self.assertFalse(window.close())
        wait_until(lambda: self.ask.called and not window._asking)
        self.assertEqual(self.ask.call_args.args[2], "The poll is still running. Closing loses what it has read.")
        self.assertTrue(window.isVisible() and window.polling)
        self.assertFalse(window._stop.is_set())
        self.ask.return_value = True
        window.close()
        wait_until(lambda: not window.isVisible())
        self.assertTrue(window._stop.is_set())

    def test_closing_a_poll_that_has_read_nothing_does_not_ask(self):
        window, hold = self.window, threading.Event()
        self.addCleanup(hold.set)
        self.network = {"192.0.2.1": ConnectionError(REFUSED), "192.0.2.2": MadeUpSwitch("SW-02", hold)}
        window.space.at_once = 2
        self.start_poll("192.0.2.1", "192.0.2.2")
        wait_until(lambda: window._done)
        self.assertTrue(window.close())
        self.ask.assert_not_called()

    def test_a_question_about_closing_brings_a_minimised_window_back(self):
        self.polled(parsed())
        window, seen = self.window, []
        self.ask.side_effect = lambda *_, **__: seen.append((window.isMinimized(), window.isMaximized()))
        for large in (False, True):
            self.ask.reset_mock()
            window.setWindowState(Qt.WindowMinimized | (Qt.WindowMaximized if large else Qt.WindowNoState))
            window.close()
            wait_until(lambda: self.ask.called and not window._asking)
        self.assertEqual(seen, [(False, False), (False, True)])

        def minimise_and_close(*_, **__):
            window.showMinimized()
            window.close()
            seen.append(window.isMinimized())

        self.ask.side_effect = minimise_and_close
        window.close()
        wait_until(lambda: len(seen) == 3 and not window._asking)
        self.assertFalse(seen[-1], "closing again shows the question that is waiting")

    def test_closing_again_during_the_question_leaves_it_open(self):
        self.polled(parsed())
        self.ask.side_effect = lambda *_, **__: self.window.close()     # which is turned down
        self.window.close()
        wait_until(lambda: self.ask.called and not self.window._asking)
        qt.processEvents()
        self.ask.assert_called_once()
        self.assertTrue(self.window.isVisible())

    def test_a_poll_that_cannot_start_does_not_ask_to_clear_anything(self):
        self.polled(parsed())
        self.window.poll()          # no login has been given
        self.ask.assert_not_called()
        self.assertIn("username and password", self.window.toast._text.text())
        self.assertEqual(len(self.window.space.results), 1)

    def test_a_finished_poll_does_not_move_someone_who_is_typing(self):
        window = self.window
        window.activateWindow()
        window.switches.entry.setFocus()
        wait_until(lambda: app.QApplication.focusWidget() is window.switches.entry)
        QTest.keyClicks(window.switches.entry, "192.0")
        self.polled(parsed(), "Timed out", parsed("192.0.2.3", "SW-03"))
        QTest.keyClicks(app.QApplication.focusWidget(), ".2.77")
        self.assertEqual(window.switches.entry.text(), "192.0.2.77")
        self.assertIs(window._stack.currentWidget(), window.switches)
        self.assertEqual((window.toast._text.text(), window.toast._icon.name), ("2 switches read, 1 not read", "warning"))
        window.toast._action.click()
        self.assertIs(window._stack.currentWidget(), window.results)

        window.go(app.SWITCHES)
        self.polled(parsed())
        self.assertIs(window._stack.currentWidget(), window.results)

    def test_a_field_left_behind_does_not_count_as_typing(self):
        window, page = self.window, self.window.switches
        self.network = {"192.0.2.1": MadeUpSwitch("SW-01"), "192.0.2.2": ConnectionError(REFUSED)}
        window.space.add("192.0.2.1 192.0.2.2", "Cisco IOS")
        page.refresh()
        window.activateWindow()
        for entry, text in ((page.username, "admin"), (page.password, "secret")):
            entry.setFocus()
            wait_until(lambda: app.QApplication.focusWidget() is entry)
            QTest.keyClicks(entry, text)
        QTest.mouseClick(page.poll_button, Qt.LeftButton)
        self.finish_poll()
        self.assertIs(window._stack.currentWidget(), window.results)

        window.results.search.setFocus()
        wait_until(lambda: app.QApplication.focusWidget() is window.results.search)
        self.network["192.0.2.2"] = MadeUpSwitch("SW-02")
        QTest.mouseClick(window.results.retry_button, Qt.LeftButton)
        self.assertIs(window._stack.currentWidget(), page)
        self.finish_poll()
        self.assertIs(window._stack.currentWidget(), window.results)

    def test_an_outcome_belongs_to_the_address_it_was_polled_at(self):
        self.network = {"192.0.2.1": MadeUpSwitch("SW-01"), "192.0.2.2": ConnectionError(REFUSED)}
        self.start_poll("192.0.2.1", "192.0.2.2")
        self.finish_poll()
        read, failed = self.window.space.switches
        before = self.statuses()
        read.host, failed.vendor = "198.51.100.77", "Ruckus"
        self.window.switches.refresh()
        self.assertEqual(self.statuses(), ["Ready", "Ready"])
        self.assertTrue(self.window.switches.retry_button.isVisibleTo(self.window.switches), "with its new settings")
        read.host, failed.vendor = "192.0.2.1", "Cisco IOS"
        self.window.switches.refresh()
        self.assertEqual(self.statuses(), before)

    def test_retry_follows_the_list_of_switches(self):
        window = self.window
        self.polled(parsed(), "Timed out", "Timed out")
        button = window.results.retry_button
        offered = lambda: button.text() if button.isVisibleTo(window.results) else None
        self.assertEqual(offered(), "Retry 2")
        window.switches.remove([window.space.switches[1]])
        self.assertEqual(offered(), "Retry 1")
        window.toast._action.click()
        self.assertEqual((offered(), window.switches.retry_button.text()), ("Retry 2", "Retry 2 failed"))
        self.assertEqual(len(window.space.to_poll(retry=True)), 2)
        window.switches.remove(window.space.switches[1:])
        self.assertIsNone(offered())

    def test_a_retry_that_fails_again_stays_with_the_reason(self):
        self.network = {"192.0.2.1": MadeUpSwitch("SW-01"), "192.0.2.2": ConnectionError(REFUSED)}
        self.start_poll("192.0.2.1", "192.0.2.2")
        self.finish_poll()
        window = self.window
        self.assertIs(window._stack.currentWidget(), window.results)
        window.results.retry_button.click()
        self.finish_poll()
        self.assertIs(window._stack.currentWidget(), window.switches)
        self.assertEqual(self.statuses(), ["SW-01 · 1 of 2 ports up", REFUSED])
        self.assertIn("No switch could be read", window.toast._text.text())
        self.assertEqual(len(window.space.results), 1)

    def test_closing_mid_retry_protects_a_changed_failure_before_the_last_reply(self):
        window, hold = self.window, threading.Event()
        self.addCleanup(hold.set)
        self.network = {"192.0.2.1": MadeUpSwitch("SW-01"), "192.0.2.2": ConnectionError(REFUSED),
                        "192.0.2.3": ConnectionError(REFUSED)}
        self.start_poll(*self.network)
        self.finish_poll()
        self.choose_file(self.folder / "poll.json")
        window.save_poll()
        self.ask.return_value = False
        self.network["192.0.2.3"] = MadeUpSwitch("SW-03", hold)
        for changed in (False, True):
            if changed:
                self.network["192.0.2.2"] = ConnectionError("Connection refused")
            hold.clear()
            window.retry()
            try:
                wait_until(lambda: window._done == 1 and self.statuses()[2] == "Reading…")
                self.assertEqual(bool(window._losing()[0]), changed)
                if changed:
                    self.assertFalse(window.close())
                    wait_until(lambda: self.ask.called and not window._asking)
                    self.assertTrue(window.isVisible())
            finally:
                window.stop()
                hold.set()
                self.finish_poll()
            self.assertEqual(window.space.unsaved, changed)

    def test_an_earlier_export_cannot_clear_a_changed_retry_failure(self):
        window, hold = self.window, threading.Event()
        self.addCleanup(hold.set)
        self.network = {"192.0.2.1": MadeUpSwitch("SW-01"), "192.0.2.2": ConnectionError(REFUSED)}
        self.start_poll("192.0.2.1", "192.0.2.2")
        self.finish_poll()
        self.choose_file(self.folder / "poll.json")
        window.save_poll()
        self.assertFalse(window.space.unsaved)

        def delayed_export(results, path, **options):
            hold.wait(5)
            return path

        self.choose_file(self.folder / "site.xlsx")
        with patch.object(app.excel, "export", side_effect=delayed_export):
            window.export(False)
            self.network["192.0.2.2"] = ConnectionError("Connection refused")
            window.retry()
            self.finish_poll()
            self.assertTrue(window.exporting)
            hold.set()
            wait_until(lambda: not window.exporting)

        self.assertIn("Not saved", window.results.subtitle.text())
        self.ask.return_value = False
        self.assertFalse(window.close())
        wait_until(lambda: self.ask.called and not window._asking)
        self.assertTrue(window.isVisible())

    def test_an_unexpected_error_is_reported_against_every_switch(self):
        with patch.object(app, "run_poll", side_effect=RuntimeError("can't start new thread")):
            self.start_poll("192.0.2.1", "192.0.2.2")
            self.finish_poll()
        reasons = {item.reason for item in self.window.space.unpolled}
        self.assertEqual(reasons, {"Poll failed. Check connectivity, login and read permissions."})
        self.assertEqual(len(self.window.space.failed), 2)

    def test_a_poll_that_finishes_behind_a_dialog_leaves_the_page_alone(self):
        self.window.sheets.append(sheet := Mock())
        self.polled(parsed())
        self.window.sheets.remove(sheet)
        self.assertIs(self.window._stack.currentWidget(), self.window.switches)
        self.assertEqual(self.window.nav["results"].badge, "1")
        toast = self.window.toast
        self.assertEqual((toast.isVisible(), toast._text.text()), (True, "1 switch read"))
        self.assertFalse(toast._action.isVisible(), "it would change the page behind the dialog")

    def test_closing_the_window_stops_the_poll_without_a_crash(self):
        hold, problems = threading.Event(), []
        self.enterContext(patch.object(threading, "excepthook", problems.append))
        self.network = {"192.0.2.1": MadeUpSwitch("SW-01", hold)}
        before = set(threading.enumerate())
        self.start_poll("192.0.2.1")
        wait_until(lambda: self.statuses() == ["Reading…"])
        workers = set(threading.enumerate()) - before
        self._close(self.window)
        hold.set()
        for worker in workers:
            worker.join(5)
            self.assertFalse(worker.is_alive())
        self.assertEqual(problems, [])

    def test_buttons_offer_only_what_can_be_done(self):
        window = self.window
        page = window.results
        openers = [page.open_button, window.switches.open_button, window.comparison.open_button, window._open_action]
        controls = openers + [
            page.save_button, page.compare_button, page.export_button, window.comparison.choose_button,
            window.comparison.empty_button, window._save_action, window._export_action, window._stop_action]
        states = lambda: [control.isEnabled() for control in controls]
        self.assertEqual(states(), [True] * 4 + [False] * 8)
        hold = threading.Event()
        self.network = {"192.0.2.1": MadeUpSwitch("SW-01", hold)}
        self.start_poll("192.0.2.1")
        self.assertEqual(states(), [False] * 11 + [True])
        for action in (window.open_poll, window.save_poll, window.compare, lambda: window.export(False), window.poll):
            action()        # as from a shortcut
        self.files.assert_not_called()
        self.files.getOpenFileName.assert_not_called()
        hold.set()
        self.finish_poll()
        self.assertEqual(states(), [True] * 11 + [False])
        self.assertEqual(len(self.logins), 1)


if __name__ == "__main__":
    unittest.main()
