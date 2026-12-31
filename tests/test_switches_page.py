"""The list of switches: adding, changing and removing them."""

import unittest

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from pint_live.core.workspace import Workspace
from pint_live.ui import app, dialogs
from tests.qt import WindowCase, qt, rows, while_open


class SwitchesPageTests(WindowCase):
    def setUp(self):
        super().setUp()
        self.page = self.window.switches
        self.space = self.window.space

    def add(self, text):
        self.page.entry.setText(text)
        self.page.add_button.click()

    def hosts(self):
        return [row[0] for row in rows(self.page.table)]

    def pick(self, *places):
        self.page.table.clearSelection()
        model = self.page.table.selectionModel()
        for place in places:
            model.select(self.page.table.model().index(place, 0), model.SelectionFlag.Select | model.SelectionFlag.Rows)

    def test_a_pasted_list_is_added_at_once(self):
        self.assertEqual(self.page._stack.currentIndex(), 1, "nothing listed yet")
        self.assertFalse(self.page.add_button.isEnabled())
        self.assertFalse(self.page.poll_button.isEnabled())
        qt.clipboard().setText("192.0.2.1\r\nCORE-01\nfd00::1\n\ncore-01, 192.0.2.2")
        self.page._set_vendor.set_value("Vendor")
        self.page.vendor._choose("HP/Aruba")
        self.page.entry.paste()
        QTest.keyClick(self.page.entry, Qt.Key_Return)
        self.assertEqual(self.hosts(), ["192.0.2.1", "CORE-01", "fd00::1", "192.0.2.2"])
        self.assertEqual({row[1] for row in rows(self.page.table)}, {"HP/Aruba"})
        self.assertEqual(self.page.entry.text(), "")
        self.assertEqual((self.window.toast._text.text(), self.window.toast._icon.name), ("Added 4 switches", "check"))
        self.assertEqual(self.page.poll_button.text(), "Poll 4 switches")
        self.assertEqual(self.window.nav["switches"].badge, "4")
        self.add("192.0.2.1 core-01")
        self.assertEqual((self.window.toast._text.text(), self.window.toast._icon.name), ("Already in the list", "info"))
        self.assertEqual(len(self.hosts()), 4)

    def test_a_very_long_list_is_not_cut_short(self):
        self.add(" ".join(f"switch-{number:04}.site.example.com" for number in range(2000)))
        self.assertEqual(len(self.space.switches), 2000)

    def test_removing_can_be_undone(self):
        self.add("a b c d")
        self.pick(1, 3)
        self.assertEqual(self.page._chosen.text(), "2 selected")
        for key in (Qt.Key_Delete, Qt.Key_Backspace):
            QTest.keyClick(self.page.table, key)
            self.assertEqual(self.hosts(), ["a", "c"], "and the second key has nothing left to remove")
        self.assertEqual(self.window.toast._text.text(), "Removed 2 switches")
        self.add("e")
        self.page.remove([self.space.switches[0]])
        self.window.toast._action.click()
        self.assertEqual(self.hosts(), ["a", "c", "e"])

        self.pick(0, 1, 2)
        QTest.keyClick(self.page.table, Qt.Key_Delete)
        self.assertEqual(self.page._stack.currentIndex(), 1)
        self.window.toast._action.click()
        self.assertEqual(self.hosts(), ["a", "c", "e"])

        self.page.remove([self.space.switches[0]])
        self.space.switches[0].host = "A"       # edited to the address that was removed
        self.window.toast._action.click()
        self.assertEqual(self.hosts(), ["A", "e"], "no address is listed twice")

    def test_several_switches_can_be_changed_together(self):
        self.add("a b c")
        self.assertFalse(self.page._bulk.isVisibleTo(self.page))
        self.pick(0, 2)
        self.page._set_vendor._choose("Cisco IOS")
        self.assertEqual([switch.vendor for switch in self.space.switches], ["Cisco IOS", "Ruckus", "Cisco IOS"])
        self.assertEqual(self.page._set_vendor.value, "Vendor", "ready for the next choice")
        self.assertEqual(len(self.page.table.selection()), 2)

    def test_shared_logins_reach_every_switch_without_its_own(self):
        self.add("a b")
        self.space.switches[0].username = "local"
        self.assertEqual(self.page.subtitle.text(), "2 switches, 2 without a login")
        self.page.password.setText(" secret ")
        self.assertEqual([row[2] for row in rows(self.page.table)], ["Own local", "Missing"])
        self.page.username.setText(" admin ")
        self.assertEqual((self.space.username, self.space.password), ("admin", " secret "), "only the name is trimmed")
        self.assertEqual([row[2:] for row in rows(self.page.table)], [["Own local", "Ready"], ["Shared", "Ready"]])
        self.assertEqual(self.page.subtitle.text(), "2 switches")

    def test_telnet_needs_agreement(self):
        self.ask.return_value = False
        self.page.protocol._buttons["Telnet"].click()
        self.assertIn("plain text", self.ask.call_args.args[2])
        self.assertEqual((self.space.protocol, self.page.protocol.value), ("SSH", "SSH"))
        self.ask.return_value = True
        self.page.protocol._buttons["Telnet"].click()
        self.assertEqual(self.space.protocol, "Telnet")
        self.ask.reset_mock()
        self.page.protocol._buttons["SSH"].click()
        self.assertEqual(self.space.protocol, "SSH")
        self.ask.assert_not_called()

    def test_switches_at_once_stays_between_1_and_20(self):
        stepper = self.page.at_once
        self.assertEqual((self.space.at_once, stepper._less.isEnabled()), (1, False))
        stepper._more.click()
        QTest.keyClick(stepper, Qt.Key_Up)
        self.assertEqual(self.space.at_once, 3)
        for _ in range(30):
            QTest.keyClick(stepper, Qt.Key_Plus)
        self.assertEqual((self.space.at_once, stepper._more.isEnabled()), (20, False))
        QTest.keyClick(stepper, Qt.Key_Minus)
        self.assertEqual((self.space.at_once, stepper._number.text()), (19, "19"))


class DialogTests(WindowCase):
    def setUp(self):
        super().setUp()
        self.space = self.window.space
        self.first, self.second = self.space.add("192.0.2.1 CORE-01")

    def edit(self, act):
        form = dialogs.EditSwitch(self.window, self.space, self.first)
        return while_open(form, lambda: act(form))

    def test_a_switch_is_changed_only_when_saved(self):
        def change(form):
            form.host.setText(" 192.0.2.7 ")
            form.vendor._choose("Cisco IOS")
            form.username.setText(" local ")
            form.password.setText(" secret ")

        self.assertIsNone(self.edit(lambda form: (change(form), QTest.keyClick(form.host, Qt.Key_Escape))))
        self.assertEqual((self.first.host, self.first.vendor, self.first.username), ("192.0.2.1", "Ruckus", ""))
        self.assertTrue(self.edit(lambda form: (change(form), QTest.keyClick(form.host, Qt.Key_Return))))
        self.assertEqual(
            (self.first.host, self.first.vendor, self.first.username, self.first.password),
            ("192.0.2.7", "Cisco IOS", "local", " secret "))

    def test_an_unusable_address_is_explained_and_the_form_stays_open(self):
        def try_each(form):
            for address, problem in (
                ("", "Enter one address"), ("a b", "Enter one address"), ("core-01", "already in the list"),
            ):
                form.host.setText(address)
                form.accept_button.click()
                self.assertIn(problem, form.problem.text())
                self.assertTrue(form.isVisible())
            form.host.setText("192.0.2.1")      # its own address is fine
            form.accept_button.click()

        self.assertTrue(self.edit(try_each))
        self.assertEqual(self.first.host, "192.0.2.1")

    def test_a_login_can_be_given_to_several_and_taken_back(self):
        for login in (("local", "secret"), ("", "")):
            form = dialogs.SetLogin(self.window, self.space.switches)
            while_open(form, lambda: (form.username.setText(login[0]), form.password.setText(login[1]), form.accept_button.click()))
            self.assertEqual({(switch.username, switch.password) for switch in self.space.switches}, {login})

    def test_the_keyboard_stays_inside_an_open_dialog(self):
        form = dialogs.EditSwitch(self.window, self.space, self.first)
        self.window.switches.entry.setFocus()

        def tab_round():
            seen = []
            for _ in range(20):
                seen.append(form.focusWidget())
                self.assertTrue(form.isAncestorOf(seen[-1]))
                QTest.keyClick(seen[-1], Qt.Key_Tab)
            self.assertIn(form.accept_button, seen)
            self.assertEqual(self.window.sheets, [form])
            self.window._poll_action.trigger()
            self.assertFalse(self.window.polling)
            self.window.go(app.SWITCHES)        # A retry with an approved SSH key starts by itself.
            self.assertTrue(form.isAncestorOf(self.window.focusWidget()))
            QTest.keyClick(form.accept_button, Qt.Key_Escape)

        while_open(form, tab_round)
        self.assertEqual(self.window.sheets, [])

    def test_return_presses_the_button_it_is_on(self):
        for button, expected in (("Cancel", False), ("Delete it", True)):
            form = dialogs.Form(self.window, "Sure?", action="Delete it")
            chosen = next(item for item in form.findChildren(app.Button) if item.text() == button)
            self.assertEqual(bool(while_open(form, lambda: (chosen.setFocus(), QTest.keyClick(chosen, Qt.Key_Return)))), expected)

    def test_return_on_a_choice_makes_it(self):
        form = dialogs.AddressData(self.window, self.space, load_arp=None, load_dhcp=None, clear=None)
        wanted = form._kind._buttons["Reservations"]
        result = while_open(form, lambda: (wanted.setFocus(), QTest.keyClick(wanted, Qt.Key_Return), form.close_with("still open")))
        self.assertEqual((form._kind.value, result), ("Reservations", "still open"))

    def test_closing_the_window_answers_every_open_dialog(self):
        form = dialogs.EditSwitch(self.window, self.space, self.first)
        self.assertIsNone(while_open(form, self.window.close))

    def test_passwords_are_hidden_until_asked_for(self):
        field = dialogs.EditSwitch(self.window, Workspace(), self.first).password
        self.assertEqual(field.echoMode(), field.EchoMode.Password)
        field._reveal.trigger()
        self.assertEqual((field.echoMode(), field._reveal.toolTip()), (field.EchoMode.Normal, "Hide password"))
        field._reveal.trigger()
        self.assertEqual(field.echoMode(), field.EchoMode.Password)


if __name__ == "__main__":
    unittest.main()
