"""Saving, opening and comparing polls from the window."""

import unittest
from datetime import timedelta
from unittest.mock import patch

from pint_live.compare import COMPARED, UNKNOWN, compare_polls
from pint_live.models import InterfaceEntry, LagEntry, Poll, UnpolledSwitch
from pint_live.saved_poll import load_poll, save_poll
from pint_live.ui import app
from pint_live.ui.compare_page import MACS, PORTS, SWITCHES, comparison_warnings
from pint_live.ui.table import Group
from tests.qt import POLLED, WindowCase, parsed, right_click, rows, text_of

LATER = POLLED + timedelta(days=1)
MAC_1, MAC_2, MAC_3 = "0000.0000.0001", "0000.0000.0002", "0000.0000.0003"


def switch(number, *, mac=MAC_1, **changes):
    """SW-01 at 192.0.2.1 and so on, each with one described port."""
    result = parsed(f"192.0.2.{number}", f"SW-0{number}", macs=[(mac, "1/1/1")], **changes)
    result.interfaces[0].description = "Desk"
    return result


class SavedPollFlowTests(WindowCase):
    def setUp(self):
        super().setUp()
        self.path = self.folder / "poll.json"
        self.choose_file(self.path)

    def test_missing_switches_are_saved_then_compared_as_unknown(self):
        self.polled(switch(1), switch(2), switch(3))
        self.window.save_poll()
        self.assertEqual(self.window.toast._text.text(), "Saved poll.json")
        self.assertIn("Saved", self.window.results.subtitle.text())

        self.polled(switch(1, polled_at=LATER, link="Down"), "Authentication failed", None, stopped=True)
        self.window.compare()
        page = self.window.comparison
        self.assertIs(self.window._stack.currentWidget(), page)
        self.assertEqual([(item.name, item.status) for item in page.tables[SWITCHES].items], [
            ("SW-02", UNKNOWN), ("SW-03", UNKNOWN), ("SW-01", COMPARED),
        ])
        self.assertEqual(text_of(page.before)[1], "24 December 2026, 09:14")
        self.assertEqual(text_of(page.after)[1], "25 December 2026, 09:14")
        self.assertEqual([item.host for item in self.window.space.results], ["192.0.2.1"], "comparing changes no results")

    def test_opening_a_poll_asks_before_replacing_unsaved_results(self):
        save_poll(Poll([switch(9)], [UnpolledSwitch("192.0.2.8", "Timed out")], "0.0.1"), self.path)
        self.polled(switch(1), "Timed out")
        self.ask.return_value = False
        self.window.open_poll()
        self.assertEqual([item.hostname for item in self.window.space.results], ["SW-01"])
        self.assertEqual(len(self.window.space.failed), 1)

        self.ask.return_value = True
        self.window.results.search.setText("vlan 20")
        self.window.open_poll()
        page = self.window.results
        self.assertEqual([item.hostname for item in self.window.space.results], ["SW-09"])
        self.assertEqual(page.search.text(), "")
        self.assertEqual(page.subtitle.text(), "Saved poll from 24 December 2026, 09:14, read by PiNT Live 0.0.1  ·  poll.json")
        self.assertEqual(page.banner.text.text(), "1 switch not read: 192.0.2.8 (Timed out)")
        self.assertFalse(page.retry_button.isVisibleTo(page), "its switches are not the ones listed")
        self.assertEqual({row[-1] for row in rows(self.window.switches.table)}, {"Needs a login"}, "not how the last poll went")
        # Saving it again keeps who read it and what was missing.
        self.window.save_poll()
        again = load_poll(self.path)
        self.assertEqual((again.app_version, len(again.unpolled)), ("0.0.1", 1))
        self.choose_file(self.folder / "before.json")
        self.window.save_poll()
        self.assertTrue(page.subtitle.text().endswith("  ·  before.json"), page.subtitle.text())

        self.ask.reset_mock()
        self.window.open_poll()
        self.ask.assert_not_called()        # nothing to lose

    def test_a_cancelled_or_unreadable_file_changes_nothing(self):
        self.polled(switch(1))
        self.path.write_text("not a poll", encoding="utf-8")
        for number, action in enumerate((self.window.open_poll, self.window.compare), start=1):
            action()
            self.assertEqual(self.tell.call_count, number)
            self.assertTrue(self.tell.call_args.args[2].startswith("poll.json\n"))
        self.choose_file(None)
        for action in (self.window.open_poll, self.window.compare, self.window.save_poll):
            action()
        self.assertEqual(self.tell.call_count, 2)
        self.assertEqual([item.hostname for item in self.window.space.results], ["SW-01"])
        self.assertTrue(self.window.space.unsaved)
        self.assertIs(self.window._stack.currentWidget(), self.window.results)

    def test_a_failed_save_is_reported_and_still_counts_as_unsaved(self):
        self.polled(switch(1))
        with patch.object(app, "save_poll", side_effect=OSError("disk full")):
            self.window.save_poll()
        self.tell.assert_called_once_with(self.window, "The poll was not saved", "disk full")
        self.assertTrue(self.window.space.unsaved)
        self.assertIn("Not saved", self.window.results.subtitle.text())

    def test_new_results_put_the_last_comparison_away(self):
        save_poll(Poll([switch(1)]), self.path)
        page = self.window.comparison
        self.assertTrue(page._no_results.isVisibleTo(page))
        self.polled(switch(1, polled_at=LATER))
        self.assertTrue(page._ready.isVisibleTo(page))
        self.window.compare()
        self.assertTrue(page._full.isVisibleTo(page))
        self.window.open_poll()
        self.assertFalse(page._full.isVisibleTo(page))


class ComparePageTests(WindowCase):
    def compare(self, *, unpolled=(), later=None, version="1.0.0"):
        comparison = compare_polls(
            Poll([switch(1), switch(2)], app_version="1.0.0"),
            Poll(later or [switch(1, polled_at=LATER, link="Down", mac=MAC_2), switch(2, polled_at=LATER, mac=MAC_2)],
                 list(unpolled), version),
        )
        self.page = self.window.comparison
        self.page.show_comparison(comparison)
        self.window.go(app.COMPARE)
        return comparison

    def show(self, kind):
        self.page.lists._buttons[kind].click()
        return rows(self.page.tables[kind])

    def test_lag_changes_are_counted_apart_from_physical_ports(self):
        before = switch(1, lags=[LagEntry("6", interface="lg6", untagged_vlan="10")])
        after = switch(1, polled_at=LATER, link="Down", lags=[LagEntry("6", interface="lg6", untagged_vlan="11")])
        self.page = self.window.comparison
        self.page.show_comparison(compare_polls(Poll([before]), Poll([after])))
        self.window.go(app.COMPARE)
        changed = self.show(PORTS)
        self.assertIn("1 of 1 port changed  ·  1 LAG changed", self.page._caption.text())
        self.assertIn("1 port and 1 LAG", changed[0][0])
        self.assertEqual(changed[-1][:4], ["lg6", "Untagged VLAN", "10", "11"])
        self.assertIn("1 port and 1 LAG changed", self.show(SWITCHES)[0][-1])

    def test_each_list_shows_only_its_own_ports(self):
        self.compare()
        self.assertEqual(self.show(PORTS)[1:], [["1/1/1", "Link", "Up", "Down", "Desk"], ["", "MACs", "1 gone", "1 new", ""]])
        self.assertEqual(self.page._caption.text(), "1 of 2 ports changed  ·  Link 1")
        self.assertEqual([row[0] for row in self.show(MACS)], ["SW-02, 192.0.2.2, 1 port", "1/1/1"])
        self.assertEqual(self.show(MACS)[1], ["1/1/1", MAC_1, MAC_2, "Desk"])
        self.assertEqual([button.text().split()[-1] for button in self.page.lists._buttons.values()], ["1", "1", "2"])
        self.assertTrue(self.page.banner.isHidden())

    def test_every_comparison_starts_with_its_headings_open(self):
        for kind in (PORTS, MACS):
            self.compare()
            table = self.page.tables[kind]
            table.toggle(table.groups[0])
            self.assertFalse(table.is_open(table.groups[0]))
            self.compare()
            self.assertTrue(table.is_open(table.groups[0]), kind)

    def test_every_mac_that_came_or_went_is_copied(self):
        later = switch(2, polled_at=LATER)
        later.mac_table = parsed(macs=[(MAC_2, "1/1/1"), (MAC_3, "1/1/1")]).mac_table
        self.compare(later=[later])
        self.show(MACS)
        table = self.page.tables[MACS]
        self.assertEqual(right_click(table, 1, 1, "Copy MACs gone"), MAC_1)
        self.assertEqual(right_click(table, 1, 2, "Copy New MACs (all 2)"), f"{MAC_2}, {MAC_3}")

    def test_unknown_switches_come_first_with_the_reason(self):
        self.compare(later=[switch(1, polled_at=LATER)], unpolled=[UnpolledSwitch("192.0.2.2", "Timed out")])
        self.assertEqual(self.show(SWITCHES), [
            ["SW-02 192.0.2.2", UNKNOWN, "Not polled in the later poll: Timed out"], ["SW-01 192.0.2.1", COMPARED, "No changes"],
        ])
        self.assertEqual(self.page._caption.text(), "1 of 2 switches compared")
        self.assertEqual(self.page.banner.text.text(), "1 switch unknown: SW-02. The Switches list says why.")

    def test_the_selected_change_is_shown_in_full(self):
        self.compare()
        for kind, expected in (
            (PORTS, ["1/1/1", "SW-01  ·  192.0.2.1", "Desk", "Up", "Down", MAC_1, MAC_2]),
            (MACS, ["1/1/1", "SW-02  ·  192.0.2.2", "Desk", MAC_1, MAC_2]),
            (SWITCHES, ["SW-01", "192.0.2.1", COMPARED, "1 changed"]),
        ):
            with self.subTest(kind):
                self.show(kind)
                table = self.page.tables[kind]
                table.select(next(item for item in table.items if not isinstance(item, Group)))
                self.assertTrue(self.page.details.isVisibleTo(self.page))
                shown = text_of(self.page.details)
                for text in expected:
                    self.assertIn(text, shown)
                table.clearSelection()
                self.assertFalse(self.page.details.isVisibleTo(self.page))

    def test_lists_without_rows_say_so(self):
        self.compare(later=[switch(1, polled_at=LATER), switch(2, polled_at=LATER)])
        for kind, text in ((PORTS, "No port changes found"), (MACS, "No ports differ only by MAC address")):
            self.show(kind)
            self.assertIs(self.page._stack.currentWidget(), self.page._nothing)
            self.assertEqual(self.page._nothing.title.text(), text)
        self.show(SWITCHES)
        self.assertIs(self.page._stack.currentWidget(), self.page.tables[SWITCHES])

    def test_text_from_a_switch_is_never_read_as_markup(self):
        later = switch(1, polled_at=LATER)
        later.interfaces = [InterfaceEntry("1/1/1", "Up", "Forward", "Full", "1G", "No", "1", "<img src='http://192.0.2.99/x'>")]
        self.compare(later=[later])
        self.page.tables[PORTS].select(self.page.tables[PORTS].items[1])
        labels = [label for label in self.page.details.findChildren(app.Label) if "<img" in label.text()]
        self.assertTrue(labels)
        self.assertEqual({label.textFormat() for label in labels}, {app.Qt.PlainText})

    def test_misleading_comparisons_are_called_out(self):
        self.assertEqual(comparison_warnings(self.compare()), [])
        for text, options in (
            ("different versions of PiNT Live (1.0.0 and 1.1.0)", {"version": "1.1.0"}),
            ("1 switch polled before but not after", {"later": [switch(1, polled_at=LATER)]}),
            ("Check that you chose the right file", {"later": [parsed("198.51.100.1", "X", polled_at=LATER)]}),
            ("same poll twice", {"later": [switch(1), switch(2)]}),
        ):
            with self.subTest(text):
                warning, = comparison_warnings(self.compare(**options))
                self.assertIn(text, warning)
                self.assertEqual(self.page.banner.text.text(), warning)


if __name__ == "__main__":
    unittest.main()
