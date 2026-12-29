"""Exercise the PoE controls and routes with no real connections or preferences."""

from unittest.mock import Mock, patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from pint_live.saved_poll import save_poll
from pint_live.ui import app, theme
from pint_live.ui.power import PowerPlan
from scripts.map_example import sample as ordinary
from scripts.poe_example import sample
from tests.qt import MadeUpSwitch, WindowCase, qt, rows, text_of, while_open


class PowerFlowTests(WindowCase):
    def test_next_poll_only_and_optional_timeout_preserves_inventory(self):
        window = self.window
        device = MadeUpSwitch("Core")
        original = device.send_command

        def read(command, read_timeout):
            if command.startswith("show power"):
                raise TimeoutError("secret")
            return original(command, read_timeout)

        device.send_command = Mock(side_effect=read)
        self.network["192.0.2.1"] = device
        self.assertFalse(window.switches.power.isChecked())
        window.switches.power.click()
        self.start_poll("192.0.2.1")
        self.finish_poll()
        switch, = window.space.results
        self.assertEqual(len(switch.interfaces), 2)
        self.assertEqual(len(self.logins), 1)
        self.assertEqual(switch.power.samples[0].outcome, "Timed out")
        self.assertNotIn("secret", repr(switch.power))
        self.assertNotIn("show power inline", switch.raw_outputs)
        self.assertFalse(window.switches.power.isChecked())
        self.assertTrue(window.results.power_button.isVisible())
        self.assertEqual(window.results.stats["switches"].note.text(), "1 incomplete")
        window.poll()
        self.finish_poll()
        self.assertFalse(window.results.power_button.isVisible())
        self.assertEqual([c.args[0] for c in device.send_command.call_args_list
                          if c.args[0].startswith("show power")], ["show power inline"])

    def test_keyboard_planning_and_supply_loss_are_pool_specific(self):
        window = self.window
        self.polled(*sample().switches)
        for mode, size in [(theme.MIDNIGHT, (1000, 560)), (theme.DAYLIGHT, (1400, 900))]:
            theme.apply(mode)
            window.resize(*size)
            qt.processEvents()
            plan = PowerPlan(window, window.space.results)
            self.assertEqual(rows(plan.table)[0][2:], ["370 W", "210 W", "280 W", "90 W", "90 W"])
            self.assertIn("90 W unallocated", plan.basis.text())
            self.assertTrue(plan.loss.isHidden())
            plan.devices.set_value(6)
            self.assertEqual(plan.balance.text(), "0 W left")
            QTest.keyClick(plan.devices, Qt.Key_Right)
            self.assertEqual(plan.balance.text(), "15 W short")
            plan.watts.setText("15.25")
            self.assertEqual(plan.balance.text(), "16.75 W short")
            plan.watts.setText("-1")
            self.assertIn("positive", plan.balance.text())
            plan.watts.setText("15")
            plan.devices.set_value(1)
            plan.table.select(plan.table.items[1])
            self.assertEqual(plan.balance.text(), "7 W short")
            plan.table.select(plan.table.items[2])
            self.assertEqual(plan.balance.text(), "175 W left")
            plan.table.select(plan.table.items[3])
            self.assertFalse(plan.loss.isHidden())
            plan.loss.click()
            self.assertEqual(plan.balance.text(), "5 W short")
            plan.table.select(plan.table.items[4])
            self.assertFalse(plan.loss.isChecked())
            self.assertTrue(plan.loss.isHidden())
            self.assertEqual(plan.balance.text(), "Headroom unknown")
            self.assertIn("Refused", " ".join(text_of(plan.detail)))
            self.assertTrue(while_open(plan, plan.accept))

    def test_both_reports_fit_beside_the_port_panel(self):
        from scripts.av_example import sample as av_sample
        poll = av_sample()
        poll.switches[0].power = sample().switches[0].power
        self.choose_file(save_poll(poll, self.folder / "combined.json"))
        self.window.resize(1000, 560)
        self.window.open_poll()
        results = self.window.results
        switch = self.window.space.results[0]
        results.show_port(switch, switch.interfaces[0].port)
        qt.processEvents()
        self.assertEqual(results.av_button.text(), "AV findings")
        self.assertIn("suspected fault", results.av_button.accessibleName())
        for button in (results.av_button, results.power_button):
            self.assertTrue(button.isVisible())
            self.assertGreaterEqual(button.width(), button.sizeHint().width())
        self.window.resize(1400, 900)
        qt.processEvents()
        self.assertEqual(results.av_button.text(), results.av_button.accessibleName())

    def test_reopen_map_member_and_results_remain_offline(self):
        window = self.window
        with patch("socket.socket", side_effect=AssertionError("socket")) as sock, \
                patch("socket.getaddrinfo", side_effect=AssertionError("DNS")) as dns:
            self.choose_file(save_poll(sample(), self.folder / "new.json"))
            window.open_poll()
            self.assertTrue(window.results.power_button.isVisible())
            window.go(app.MAP)
            page = window.map_page
            page.search.setText("Core")
            QTest.keyClick(page.search, Qt.Key_Return)
            QTest.keyClick(page.main, Qt.Key_Down)
            QTest.keyClick(page.main, Qt.Key_Return)
            tree = page.details
            member = tree.topLevelItem(0).child(0)
            self.assertIn("12.25 W", member.child(0).text(0))
            tree.setCurrentItem(member.child(0))
            QTest.keyClick(tree, Qt.Key_Return)
            self.assertIn("12.25 W", text_of(window.results.details))
            window.results.show_port(window.space.results[0], "1/1/23")
            self.assertIn("Power denied", text_of(window.results.details))
            self.choose_file(save_poll(ordinary(), self.folder / "older.json"))
            window.open_poll()
            self.assertFalse(window.results.power_button.isVisible())
            self.assertFalse(sock.called or dns.called or self.logins)
