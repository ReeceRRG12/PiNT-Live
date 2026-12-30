"""Exporting from the window without holding it up, and always to a complete workbook."""

import threading
import unittest
from unittest.mock import patch

from openpyxl import load_workbook

from pint_live.arp import ArpEntry, ArpTable
from pint_live.models import Poll
from pint_live.saved_poll import load_poll, save_poll
from pint_live.ui import app
from tests.qt import MadeUpSwitch, WindowCase, parsed, wait_until

MAC = "0011.2233.4455"


class ExportFlowTests(WindowCase):
    def setUp(self):
        super().setUp()
        self.path = self.folder / "site.xlsx"
        self.choose_file(self.path)
        self.polled(parsed(macs=[(MAC, "1/1/1")], raw_outputs={"show version": "ICX7150"}))

    def test_reopening_a_blank_link_keeps_it_out_of_down_in_results_and_excel(self):
        path = self.folder / "legacy.json"
        save_poll(Poll([parsed(link="")], app_version="1.8.0"), path)
        self.choose_file(path)
        self.window.open_poll()
        results = self.window.results
        self.assertEqual(results.filter._buttons["down"].text(), "Down  0")
        self.assertEqual(results.filter._buttons["unknown"].text(), "Unknown  1")
        results.filter._buttons["down"].click()
        self.assertFalse(results.table.groups)
        self.choose_file(self.path)
        self.window.export(False)
        self.finish_export()
        workbook = load_workbook(self.path)
        self.addCleanup(workbook.close)
        self.assertEqual([c.value for c in workbook["Summary"][2][4:8]], [1, 0, 0, 0])
        self.assertIn("Unknown link state on 1 port", workbook["Summary"]["L2"].value)
        self.assertEqual(workbook["SW-01"]["B5"].value, "Unknown")
        self.assertEqual(load_poll(path).switches[0].interfaces[0].link, "")

    def finish_export(self):
        wait_until(lambda: not self.window.exporting)

    def slow_export(self):
        """Hold each export until the event this returns is set. It then fails if ``self.fails``."""
        carry_on, self.fails = threading.Event(), False

        def slowly(*args, **options):
            carry_on.wait(5)
            if self.fails:
                raise PermissionError("The workbook is open in Excel")
            return self.path

        self.enterContext(patch.object(app.excel, "export", side_effect=slowly))
        return carry_on

    def prepare_to_poll(self):
        """Give the switches on the list a login, and the make that MadeUpSwitch answers as."""
        self.window.switches.username.setText("admin")
        self.window.switches.password.setText("secret")
        for switch in self.window.space.switches:
            switch.vendor = "Cisco IOS"

    def test_changes_made_during_an_export_do_not_reach_the_workbook(self):
        window = self.window
        window.space.add_addresses(ArpTable(entries=[ArpEntry("192.0.2.20", MAC)]))
        writing, carry_on, export = threading.Event(), threading.Event(), app.excel.export

        def slowly(*args, **options):
            writing.set()
            carry_on.wait(5)
            return export(*args, **options)

        with patch.object(app.excel, "export", side_effect=slowly) as exporter:
            window.export(False)
            self.assertTrue(writing.wait(5))
            self.assertEqual(window.results.export_button.text(), "Exporting…")
            self.assertFalse(window.results.export_button.isEnabled())
            window.export(False)        # as from the shortcut
            window.space.add_addresses(ArpTable(entries=[ArpEntry("192.0.2.99", MAC)]))
            self.polled(parsed(hostname="SW-02"))
            carry_on.set()
            self.finish_export()
        exporter.assert_called_once()
        self.assertTrue(window.space.at_risk, "SW-02 has not been exported")
        self.assertEqual(window.results.export_button.text(), "Export")
        self.assertTrue(window.results.export_button.isEnabled())
        self.assertEqual(window.toast._text.text(), "Saved site.xlsx")
        workbook = load_workbook(self.path)
        self.addCleanup(workbook.close)
        self.assertIn("SW-01", workbook.sheetnames)
        self.assertNotIn("SW-02", workbook.sheetnames)
        cells = [cell.value for row in workbook["SW-01"] for cell in row]
        self.assertIn("192.0.2.20", cells)
        self.assertNotIn("192.0.2.99", cells)

    def test_closing_during_an_export_waits_for_it_in_case_it_fails(self):
        window, carry_on = self.window, self.slow_export()
        for saved, self.fails in ((False, True), (True, True), (False, False)):
            with self.subTest(saved_as_a_poll=saved, fails=self.fails):
                window.space.unsaved = window.space.at_risk = not saved
                carry_on.clear()
                window.showMinimized()
                window.export(False)
                self.assertFalse(window._export_thread.daemon, "quitting must not cut it short either")
                self.assertFalse(window.close())
                self.assertEqual(window.toast._text.text(), "Closing once the export has finished")
                carry_on.set()
                self.finish_export()
                self.ask.assert_not_called()
                self.assertEqual(window.isVisible(), self.fails)
                self.assertNotEqual(window.isMinimized(), self.fails, "the reason has to be seen")
        self.assertEqual(self.tell.call_count, 2)

    def test_carrying_on_after_closing_during_an_export_keeps_the_window_open(self):
        window, files, carry_on = self.window, self.files, self.slow_export()
        self.prepare_to_poll()
        other = save_poll(Poll([parsed("192.0.2.9", "SW-09")]), self.folder / "other.json")
        for go_on, waits, answer in (       # what is on screen when the export ends, and what is then chosen
            (window.poll, self.ask, False), (window.open_poll, self.ask, False),
            (window.open_poll, files.getOpenFileName, ("", "")), (window.compare, files.getOpenFileName, ("", "")),
            (window._load_arp, files.getOpenFileNames, ([], "")), (window._download_update, files.getExistingDirectory, ""),
            (window.save_poll, files.return_value.exec, True),
        ):
            with self.subTest(go_on.__name__, waits=waits):
                window.space.at_risk = True
                self.choose_file(self.path)
                carry_on.clear()
                window.export(False)
                self.assertFalse(window.close())
                self.choose_file(other)
                waits.reset_mock()
                waits.side_effect = lambda *_, **__: (carry_on.set(), self.finish_export(), answer)[-1]
                go_on()
                waits.assert_called_once()
                waits.side_effect = None
                self.assertTrue(window.isVisible())
                self.assertEqual(window.toast._text.text(), "Saved other.json" if go_on == window.save_poll else "Saved site.xlsx")
        self.assertEqual([switch.hostname for switch in load_poll(other).switches], ["SW-01"], "it was saved all the same")

    def test_polling_again_during_an_export_leaves_both_to_finish(self):
        window, carry_on, hold = self.window, self.slow_export(), threading.Event()
        self.addCleanup(hold.set)
        self.prepare_to_poll()
        self.network = {"192.0.2.1": MadeUpSwitch("SW-02", hold)}
        window.export(False)
        self.assertFalse(window.close())
        window.poll()
        self.assertIn("are still being exported", self.ask.call_args.args[2])
        self.assertFalse(window.toast.isVisible(), "it said that the window would close")
        carry_on.set()
        self.finish_export()
        self.assertTrue(window.isVisible() and window.polling)
        hold.set()
        wait_until(lambda: not window.polling)
        self.assertEqual([switch.hostname for switch in window.space.results], ["SW-02"])

    def test_an_export_that_ends_during_a_retry_does_not_close_over_it(self):
        window, carry_on, hold = self.window, self.slow_export(), threading.Event()
        self.addCleanup(hold.set)
        self.polled(parsed(), "Timed out", "Timed out")
        self.prepare_to_poll()
        self.network = {"192.0.2.2": MadeUpSwitch("SW-02"), "192.0.2.3": MadeUpSwitch("SW-03", hold)}
        window.space.at_once = 2
        window.export(False)
        window.retry()
        wait_until(lambda: window._read)
        self.assertFalse(window.close())
        self.ask.return_value = False
        carry_on.set()
        wait_until(lambda: self.ask.called and not window._asking)
        self.assertEqual(self.ask.call_args.args[2], "The poll is still running. Closing loses what it has read.")
        self.assertTrue(window.isVisible() and window.polling)
        self.assertFalse(window._stop.is_set())

    def test_an_export_is_enough_before_polling_again_but_not_before_opening(self):
        window = self.window
        window.export(False)
        self.finish_export()
        self.assertIn("Not saved", window.results.subtitle.text())
        self.choose_file(save_poll(Poll([parsed("192.0.2.9", "SW-09")]), self.folder / "other.json"))
        self.ask.return_value = False
        window.open_poll()
        self.assertIn("have been exported, but not saved as a poll", self.ask.call_args.args[2])
        self.assertEqual([switch.hostname for switch in window.space.results], ["SW-01"])
        self.ask.reset_mock()
        self.prepare_to_poll()
        self.network = {"192.0.2.1": MadeUpSwitch("SW-01")}
        window.poll()
        wait_until(lambda: not window.polling)
        self.assertEqual(len(self.logins), 1)
        self.ask.assert_not_called()

    def test_a_failure_is_explained_and_can_be_tried_again(self):
        with patch.object(app.excel, "export", side_effect=PermissionError("The workbook is open in Excel")):
            self.window.export(False)
            self.finish_export()
        self.tell.assert_called_once_with(self.window, "The workbook was not saved", "The workbook is open in Excel")
        self.assertTrue(self.window.space.at_risk)
        self.window.export(False)
        self.finish_export()
        self.assertTrue(self.path.is_file())
        self.assertEqual((self.window.space.at_risk, self.window.space.unsaved), (False, True), "kept, but not as a poll")

    def test_cancelling_the_save_dialog_starts_nothing(self):
        self.choose_file(None)
        self.window.export(False)
        self.assertFalse(self.window.exporting)
        self.assertIsNone(self.window._export_thread)

    def test_raw_output_is_only_included_after_a_warning(self):
        self.ask.return_value = False
        self.window.export(True)
        self.assertFalse(self.window.exporting)
        self.assertIn("password hashes", self.ask.call_args.args[2])
        self.assertNotIn("complete running configuration", self.ask.call_args.args[2])
        self.ask.return_value = True
        self.window.export(True)
        self.finish_export()
        workbook = load_workbook(self.path)
        self.addCleanup(workbook.close)
        self.assertIn("ICX7150", [cell.value for sheet in workbook for row in sheet for cell in row])

    def test_a_saved_poll_has_no_raw_output_to_offer(self):
        self.assertTrue(self.window.results.raw_action.isEnabled())
        self.window.space.open(Poll([parsed()]))
        self.window._show_state()
        self.assertFalse(self.window.results.raw_action.isEnabled())


if __name__ == "__main__":
    unittest.main()
