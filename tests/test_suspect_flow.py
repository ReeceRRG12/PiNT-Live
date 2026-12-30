"""Exercise the real Qt controls against synthetic polls and a stoppable fake SSH reader."""

import gc
from threading import Event, enumerate as threads
from unittest.mock import patch

from openpyxl import load_workbook
from PySide6.QtCore import QItemSelectionModel, Qt, QTimer
from PySide6.QtTest import QTest

from pint_live.counters import CounterSample
from pint_live.models import PortExpectation
from pint_live.port_history import MAX_RUNS
from pint_live.saved_poll import load_poll, save_poll
from pint_live.ui import app, theme
from pint_live.ui.suspect_ports import SuspectPorts
from scripts.suspect_example import sample
from tests.qt import WindowCase, qt, rows, text_of, wait_until


class FakeWatch:
    def __init__(self, target, driver, ports, once):
        self.selected = ports
        self.once = once
        self.done = Event()

    def cancel(self):
        self.done.set()

    def run(self, emit):
        for port in self.selected:
            emit(CounterSample(port, "2026-12-29T15:00:00+00:00", f"show interfaces {port}", crc=14))
        if self.once:
            return "Counter read complete."
        self.done.wait(3)
        return "Counter check stopped."


class SuspectFlow(WindowCase):
    def setUp(self):
        # WindowCase builds MainWindow directly. Match app.start() while an
        # export or counter thread runs, so only Qt's thread collects widgets.
        if gc.isenabled():
            self.addCleanup(gc.enable)
        self.addCleanup(gc.unfreeze)
        super().setUp()
        app._tidy_memory(self.window)
        self.current, self.baseline = sample()
        self.good_path = save_poll(self.baseline, self.folder / "known-good.json")
        self.watch = self.enterContext(patch("pint_live.ui.suspect_ports.CounterWatch", side_effect=FakeWatch))

    def open_sample(self):
        self.choose_file(save_poll(self.current, self.folder / "current.json"))
        self.window.open_poll()

    def live_form(self):
        space = self.window.space
        device = self.current.switches[0]
        device.counter_runs.clear()
        row, = space.add(device.host, "Cisco IOS")
        space.username, space.password = "synthetic", "private"
        space.start()
        self.window._on_polled({row.row_id: (device, None)}, False)
        self.window.go(app.RESULTS)
        form = SuspectPorts(self.window)
        self.addCleanup(form.stop_watch)
        return form

    def test_button_opens_sheet_and_escape_exits(self):
        self.open_sample()
        seen = []

        def inspect():
            sheet = self.window.sheets[-1]
            seen.append(type(sheet))
            QTest.keyClick(sheet, Qt.Key_Escape)

        QTimer.singleShot(0, inspect)
        self.window.results.suspect_button.click()
        self.assertEqual(seen, [SuspectPorts])
        self.assertFalse(self.window.sheets)

    def test_both_themes_open_filter_and_export_with_no_connection(self):
        self.open_sample()
        for mode in (theme.DAYLIGHT, theme.MIDNIGHT):
            theme.apply(mode)
            self.window.resize(1000, 560)
            form = SuspectPorts(self.window)
            form.show()
            self.choose_file(self.good_path)
            form.baseline.click()
            qt.processEvents()
            self.assertFalse(form.read.isEnabled() or form.start.isEnabled())
            self.assertEqual(form.table.items[0].state, "Regression")
            self.assertIn("Known-good poll", " ".join(text_of(form.detail)))
            self.assertIn("0.4/s", " ".join(text_of(form.detail)))
            self.assertLessEqual(form.panel.width(), self.window.width())
            self.assertLessEqual(form.panel.height(), self.window.height())
            for mode_name, expected in [("Review", 4), ("Increasing", 1), ("Reset or wrap", 1),
                                        ("Half duplex", 1), ("Refused", 1), ("Unmeasured", 1)]:
                form.filter._choose(mode_name)
                self.assertEqual(len(form.table.items), expected, mode_name)
            form.filter._choose("All ports")
            form.search.setText("ticket printer")
            wait_until(lambda: len(form.table.items) == 1)
            self.assertEqual(form.table.items[0].state, "Expected")
            form._start(True)
            self.watch.assert_not_called()
            form.close()
        path = self.folder / "export.xlsx"
        self.choose_file(path)
        self.window.export(False)
        wait_until(lambda: self.window.exporting is None)
        self.assertEqual(load_workbook(path)["Suspect ports"]["E3"].value, "Regression")
        self.assertFalse(self.logins)

    def test_set_override_save_reopen_and_remove(self):
        self.open_sample()
        form = SuspectPorts(self.window)
        self.choose_file(self.good_path)
        form.baseline.click()

        def edit():
            editor = self.window.sheets[-1]
            editor.speed.setText("100")
            editor.duplex._choose("Full")
            editor.accept_button.click()

        QTimer.singleShot(0, edit)
        form.expect.click()
        self.assertTrue(self.window.space.at_risk)
        self.assertEqual(form.table.items[0].source, "Port expectation")
        self.assertEqual(form.table.items[0].state, "Expected")
        saved = self.folder / "saved.json"
        self.choose_file(saved)
        self.window.save_poll()
        self.assertFalse(self.window.space.unsaved)
        self.assertIn(PortExpectation("Gi1/0/1", 100, "Full"), load_poll(saved).switches[0].expectations)
        QTimer.singleShot(0, lambda: self.window.sheets[-1].close_with([]))
        form.expect.click()
        self.assertEqual(form.table.items[0].state, "Regression")
        form.clear.click()
        self.assertEqual(form.table.items[0].state, "No baseline")

    def test_select_multiple_snapshot_and_bounded_history(self):
        form = self.live_form()
        table = form.table
        table.selectionModel().select(table.model().index(1, 0),
                                      QItemSelectionModel.Select | QItemSelectionModel.Rows)
        for _ in range(MAX_RUNS + 1):
            form.read.click()
            wait_until(lambda: not form.watch)
        self.assertEqual(set(self.watch.call_args.args[2]), {"Gi1/0/1", "Gi1/0/2"})
        runs = self.window.space.results[0].counter_runs
        self.assertEqual(len(runs), MAX_RUNS)
        self.assertTrue(all(len(run.samples) == 2 for run in runs))
        self.assertEqual(rows(table)[0][3], "Totals only")
        self.assertIn("complete", form.status.text())
        self.assertTrue(self.window.space.unsaved)
        self.assertIsNone(self.window.space.stop_counter_check)
        self.assert_no_watch(form)

    def assert_no_watch(self, form):
        self.assertFalse(form.timer.isActive())
        self.assertIsNone(form.worker)
        self.assertIsNone(form.watch)
        self.assertFalse(any(t.name == "PiNT counter check" for t in threads()))

    def test_stop_then_close_during_a_fresh_watch(self):
        form = self.live_form()
        for stop in (form.stop.click, form.close_with):
            form.start.click()
            self.assertTrue(form.stop.isEnabled())
            wait_until(lambda: bool(form.run_data.samples))
            self.assertIn("s left", form.status.text())
            self.assertFalse(form.start.isEnabled())
            stop()
            self.assert_no_watch(form)
        self.assertEqual(self.watch.call_count, 2)
        self.assertIn("stopped", form.status.text())

    def test_change_of_site_and_login_stop_work_and_never_attach_to_replacement(self):
        form = self.live_form()
        form.start.click()
        self.window.space.username = "different"
        wait_until(lambda: not form.watch)
        self.assert_no_watch(form)
        space = self.window.space
        space.username = "synthetic"
        form._start(False)
        self.assertEqual(self.watch.call_count, 1)
        job, = space.start()
        space.finish({job["row_id"]: (self.current.switches[0], None)})
        form = SuspectPorts(self.window)
        self.addCleanup(form.stop_watch)
        form.start.click()
        self.assertTrue(form.watch)
        space.open(self.baseline)
        self.assert_no_watch(form)
        self.assertEqual(self.window.space.results[0].counter_runs, [])
        self.assertFalse(self.window.space.unsaved)
        form._start(False)
        self.assertEqual(self.watch.call_count, 2)

    def test_window_close_joins_active_work_before_quitting(self):
        form = self.live_form()
        form.start.click()
        self.window._sure = True
        self.window.close()
        self.assert_no_watch(form)
        self.assertIsNone(self.window.space.stop_counter_check)
