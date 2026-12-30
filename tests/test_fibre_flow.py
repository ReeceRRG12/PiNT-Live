"""Exercise the optical controls using the real Qt tables and synthetic evidence."""

import gc

from openpyxl import load_workbook
from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest

from pint_live.fibre import FibreData
from pint_live.models import UnpolledSwitch
from pint_live.parsers.fibre_cisco import COMMAND, MODEL_COMMAND
from pint_live.poe import PowerSample
from pint_live.saved_poll import load_poll, save_poll
from pint_live.ui import app, theme
from pint_live.ui.fibre import FibreHealth
from scripts.fibre_example import sample
from tests.qt import MadeUpSwitch, WindowCase, qt, text_of, wait_until
from tests.test_fibre_cisco import RX, TX


class FibreFlow(WindowCase):
    def setUp(self):
        if gc.isenabled():
            self.addCleanup(gc.enable)
        self.addCleanup(gc.unfreeze)
        super().setUp()
        app._tidy_memory(self.window)
        self.poll = sample()

    def open_sample(self):
        self.choose_file(save_poll(self.poll, self.folder / "example.json"))
        self.window.open_poll()
        qt.processEvents()

    def test_explicit_one_poll_toggle_uses_synthetic_switch_and_saves_no_inventory_text(self):
        host = "192.0.2.11"
        switch = MadeUpSwitch("Core")
        switch.replies[COMMAND] = TX + "Gi1/0/1 -2 2 1 -8 -10\n" + RX + "Gi1/0/1 -18 -- 2 1 -12 -14"
        switch.replies[MODEL_COMMAND] = 'NAME: "Gi1/0/1", DESCR: "Test"\nPID: SFP-LX, VID: V02, SN: PRIVATE'
        self.network[host] = switch
        toggle = self.window.switches.fibre
        self.assertFalse(toggle.isChecked())
        toggle.click()
        self.start_poll(host)
        self.assertFalse(toggle.isChecked())
        self.finish_poll()
        self.assertTrue(self.window.results.fibre_button.isVisible())
        path = self.folder / "saved.json"
        self.choose_file(path)
        self.window.save_poll()
        self.assertNotIn("PRIVATE", path.read_text())
        optic, = load_poll(path).switches[0].fibre.optics
        self.assertEqual(optic.model, "SFP-LX")
        self.assertEqual(optic.readings["rx"].assessment, "Alarm")
        self.assertEqual(len(self.logins), 1)

    def test_unscoped_alarm_filter_after_reopen(self):
        from pint_live.fibre import FibreSample
        from pint_live.parsers.fibre_hp import parse
        from tests.test_fibre_hp import CHANNELS

        switch = self.poll.switches[0]
        stamp = switch.polled_at.isoformat()
        reply = CHANNELS.partition("Current Alarms:")[0] + "Current Alarms:\n  Rx power low alarm"
        switch.fibre = FibreData(parse(COMMAND, reply, stamp), [FibreSample(COMMAND, stamp, "Read")])
        self.poll.switches = [switch]
        self.open_sample()
        form = FibreHealth(self.window, self.window.space.poll)
        form.show()
        qt.processEvents()
        self.addCleanup(form.close)
        form.filter._choose("Alarm")
        alarm, = form.table.items
        self.assertEqual((alarm.optic.port, alarm.optic.lane), ("F2", ""))
        self.assertIn("channel unspecified", " ".join(text_of(form.detail)))
        self.assertFalse(form.far.isEnabled())

    def test_both_themes_compact_layout_filters_and_evidence(self):
        self.open_sample()
        for mode in (theme.DAYLIGHT, theme.MIDNIGHT):
            theme.apply(mode)
            self.window.resize(1000, 560)
            form = FibreHealth(self.window, self.window.space.poll)
            form.show()
            qt.processEvents()
            self.assertLessEqual(form.panel.width(), self.window.width())
            self.assertLessEqual(form.panel.height(), self.window.height())
            form.filter._choose("Alarm")
            self.assertEqual(len(form.table.items), 1)
            self.assertTrue(form.locate.isEnabled() and form.far.isEnabled())
            details = " ".join(text_of(form.detail))
            for evidence in ("Tx -2.1 dBm", "Rx -19.25 dBm", "low alarm -16", "34.5 °C", "7.34 mA",
                             "3.28 V", COMMAND, "Core Te1/1/2", "cannot identify a damaged fibre"):
                self.assertIn(evidence, details)
            form.filter._choose("Access refused")
            self.assertFalse(form.locate.isEnabled() or form.far.isEnabled())
            form.filter._choose("Paired")
            self.assertEqual(len(form.table.items), 4)
            form.filter._choose("All readings")
            form.search.setText("QSFP")
            wait_until(lambda: len(form.table.items) == 4)
            self.assertEqual([i.optic.lane for i in form.table.items], ["1", "2", "3", "4"])
            self.assertFalse(form.far.isEnabled())
            form.search.setText("missing search")
            wait_until(lambda: not form.table.items)
            self.assertFalse(form.locate.isEnabled())
            form.close()
        self.assertFalse(self.logins)

    def test_sheet_keyboard_navigation_to_either_port(self):
        self.open_sample()
        results = self.window.results
        for control, device in (("locate", "Stage"), ("far", "Core")):
            def select_port():
                form = self.window.sheets[-1]
                form.filter._choose("Alarm")
                QTest.keyClick(getattr(form, control), Qt.Key_Space)
            QTimer.singleShot(0, select_port)
            results.fibre_button.click()
            port, = results.table.selection()
            self.assertEqual((port.switch.hostname, port.entry.port), (device, "Te1/1/2"))
            self.assertIn("Fibre health", text_of(results.details))
        self.assertFalse(self.logins)

    def test_map_links_and_narrow_results_actions_with_all_tools(self):
        device = self.poll.switches[0]
        device.power.samples.append(PowerSample("show power inline", device.polled_at.isoformat(), "Empty reply"))
        self.poll.av_vlans = ["20"]
        self.open_sample()
        self.window.resize(1000, 560)
        self.window.go(app.MAP)
        page = self.window.map_page
        page._pick(next(i for i in page._shown if getattr(i, "record", None) is self.window.space.results[0]))
        port = page.details.topLevelItem(0)
        self.assertIn("-2.1 dBm", port.child(0).text(0))
        page._activate(port.child(0))
        qt.processEvents()
        results = self.window.results
        self.assertTrue(results.details.isVisible())
        for button in (results.fibre_button, results.av_button, results.power_button, results.suspect_button):
            self.assertTrue(button.isVisible())
            self.assertGreaterEqual(button.width(), button.sizeHint().width(), button.text())
            self.assertTrue(results.rect().contains(button.mapTo(results, button.rect().topRight())))
        self.assertFalse(self.logins)

    def test_export_keeps_ambiguous_peers_unpaired(self):
        self.poll.unpolled.append(UnpolledSwitch("Stage", "Unreachable"))
        self.poll.switches[0].neighbors[0].management_ip = ""
        self.open_sample()
        path = self.folder / "report.xlsx"
        self.choose_file(path)
        self.window.export(False)
        wait_until(lambda: self.window.exporting is None)
        ws = load_workbook(path)["Fibre health"]
        self.assertIsNone(ws["S3"].value)
        self.assertIn("reciprocal", ws["Y3"].value)
        self.assertFalse(self.logins)

    def test_older_polls_have_no_optical_button(self):
        for device in self.poll.switches:
            device.fibre = FibreData()
        self.open_sample()
        self.assertFalse(self.window.results.fibre_button.isVisible())
