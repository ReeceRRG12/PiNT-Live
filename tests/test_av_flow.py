"""Exercise the actual selection, retry, reporting and export controls without a network."""

from unittest.mock import patch

from openpyxl import load_workbook
from PySide6.QtCore import QTimer

from pint_live.av.report import FAULT, UNKNOWN
from pint_live.saved_poll import save_poll
from pint_live.ui import app, theme
from pint_live.ui.av import AvFindings, AvScope
from scripts.av_example import BOOTH, CORE, STAGE, Replay, booth, sample, stage
from tests.qt import WindowCase, qt, rows, text_of, wait_until, while_open


class AvFlowTests(WindowCase):
    def test_invalid_scope_and_cancel(self):
        scope = AvScope(self.window, 1)
        scope.vlans.setText("0")
        scope.accept()
        self.assertIn("4094", scope.problem.text())
        scope.vlans.setText("20, 30")
        scope.expected.setText("40")
        scope.accept()
        self.assertIn("AV list", scope.problem.text())
        scope.expected.setText("none")
        self.assertEqual(while_open(scope, scope.accept), (("20", "30"), ()))

    def test_av_poll_only_connects_to_selected_rows_and_keeps_scope_on_retry(self):
        window = self.window
        page = window.switches
        window.space.add(STAGE, "Cisco IOS")
        window.space.add(CORE, "Ruckus")
        window.space.add(BOOTH, "HP/Aruba")
        for switch in window.space.switches[::2]:
            switch.username, switch.password = "test", "mock-login"
        page.refresh()
        self.assertEqual(page.av_button.text(), "AV poll 3 switches…")
        selection = page.table.selectionModel()
        for i in (0, 2):
            selection.select(page.table.model().index(i, 0), selection.SelectionFlag.Select | selection.SelectionFlag.Rows)
        self.assertEqual(page.av_button.text(), "AV poll 2 switches…")
        self.network = {STAGE: Replay(stage(True)), BOOTH: RuntimeError("mock-login")}
        with patch.object(AvScope, "run", return_value=None):
            page.av_button.click()
        self.assertFalse(self.logins)
        with patch.object(AvScope, "run", return_value=(("20", "30"), ("20",))):
            page.av_button.click()
        self.finish_poll()
        self.assertEqual([login[0] for login in self.logins], [STAGE, BOOTH])
        self.assertTrue(all(c.startswith("show ") for c in self.network[STAGE].commands))
        self.assertEqual(self.network[STAGE].commands.count("show privilege"), 1)
        self.assertEqual(self.network[STAGE].commands.count("show running-config"), 1)
        self.assertIn("show ip igmp snooping", self.network[STAGE].commands)
        self.assertNotIn("mock-login", repr(window.space.poll))
        self.assertFalse(window.results.raw_action.isEnabled())
        self.assertTrue(any(f.level == UNKNOWN and BOOTH in f.where for f in window.results.findings))
        self.network[BOOTH] = Replay(booth(True))
        page.table.clearSelection()
        window.retry()
        self.assertEqual(len(self.logins), 2)
        page.table.select(window.space.switches[2])
        window.retry()
        self.finish_poll()
        self.assertEqual([login[0] for login in self.logins], [STAGE, BOOTH, BOOTH])
        self.assertIn("show ip igmp", self.network[BOOTH].commands)
        self.assertEqual(window.space.poll.expect_querier, ["20"])
        self.assertFalse(window.space.unpolled)

    def test_open_filter_inspect_and_export_without_a_session(self):
        window = self.window
        self.choose_file(save_poll(sample(), self.folder / "demo.json"))
        window.open_poll()
        self.assertFalse(self.logins)
        self.assertIn("4 suspected faults", window.results.av_button.text())
        self.assertFalse(window.results.raw_action.isEnabled())
        self.addCleanup(theme.apply, theme.MIDNIGHT)
        window.resize(1000, 560)
        for appearance in (theme.DAYLIGHT, theme.MIDNIGHT):
            window._set_appearance(appearance)
            sheet = AvFindings(window, window.space.poll, window.results.findings)
            inspected = {}

            def inspect():
                try:
                    qt.processEvents()
                    inspected["fits"] = window.rect().contains(sheet.panel.geometry())
                    inspected["drawn"] = not window.grab().isNull()
                    sheet.level._buttons[FAULT].click()
                    inspected["faults"] = len(rows(sheet.table))
                    sheet.search.setText("AUDIO-IN")
                    sheet._fill()
                    inspected["matches"] = len(rows(sheet.table))
                    inspected["details"] = " ".join(text_of(sheet.detail))
                finally:
                    sheet.close_with()

            while_open(sheet, inspect)
            self.assertTrue(inspected["fits"] and inspected["drawn"])
            self.assertEqual((inspected["faults"], inspected["matches"]), (4, 1))
            self.assertIn("best effort", inspected["details"])
            self.assertIn("Next check", inspected["details"])

        QTimer.singleShot(0, lambda: window.sheets[-1].accept())
        window.results.av_button.click()
        path = self.folder / "report.xlsx"
        self.choose_file(path)
        window.export(False)
        wait_until(lambda: not window.exporting)
        book = load_workbook(path)
        self.addCleanup(book.close)
        self.assertEqual(book["QoS"]["E3"].value, window.results.findings[0].evidence)
        self.assertEqual(book["IGMP"]["B3"].value, "Fast leave on a shared port")
        self.assertFalse(self.logins)

    def test_normal_poll_reads_privilege_without_av_commands_or_sheets(self):
        self.network = {STAGE: Replay(stage(True))}
        self.start_poll(STAGE)
        self.finish_poll()
        self.assertEqual(self.network[STAGE].commands, [
            "show version", "show interfaces status", "show mac address-table", "show vlan brief",
            "show privilege", "show running-config",
        ])
        self.assertTrue(self.window.results.raw_action.isEnabled())
        self.assertFalse(self.window.results.av_button.isVisibleTo(self.window.results))
        self.assertEqual(self.window.space.av_vlans, [])
        self.window.go(app.RESULTS)
        path = self.folder / "ordinary.xlsx"
        self.choose_file(path)
        self.window.export(False)
        wait_until(lambda: not self.window.exporting)
        book = load_workbook(path)
        self.addCleanup(book.close)
        self.assertEqual(book.sheetnames, ["Summary", "STAGE"])
