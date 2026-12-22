"""Save, open and compare from the app, without a desktop or live switches."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

from pint_live.compare import COMPARED, UNKNOWN, compare_polls
from pint_live.models import (
    InterfaceEntry, MacEntry, ParsedSwitchData, Poll, UnpolledSwitch,
)
from pint_live.saved_poll import load_poll, save_poll
from pint_live.ui.compare_view import _COLUMNS, CompareTable, CompareView, _summary, comparison_warnings
from tests.test_retry_flow import _app, _config, _switch

BEFORE = datetime(2026, 10, 13, 14, 12, tzinfo=timezone.utc)
AFTER = BEFORE + timedelta(days=1)


def _parsed(host, hostname, at=BEFORE, link="Up", mac="0000.0000.0001"):
    return ParsedSwitchData(
        host=host, hostname=hostname, polled_at=at,
        interfaces=[InterfaceEntry("1/1/1", link, "Forward", "Full", "1G", "No", "1", "Desk")],
        mac_table=[MacEntry(mac, "1/1/1", "1", "Dynamic")],
    )


class SavedPollFlowTests(unittest.TestCase):
    def setUp(self):
        self.app = _app()
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "poll.json"
        self.enterContext(patch("pint_live.ui.app.threading.Thread"))
        self.dialogs = self.enterContext(patch("pint_live.ui.app.messagebox"))
        self.files = self.enterContext(patch("pint_live.ui.app.filedialog"))
        self.files.asksaveasfilename.return_value = str(self.path)
        self.files.askopenfilename.return_value = str(self.path)

    def _poll(self, switches, outcomes, *, app=None, stopped=False, **config):
        app = app or self.app
        app._start_poll(_config(switches, **config))
        results = [parsed for parsed, _ in outcomes.values() if parsed]
        errors = [(row, error) for row, (_, error) in outcomes.items() if error]
        app._on_poll_finished(results, errors, stopped, outcomes)

    def _states(self):
        return [button.configure.call_args.kwargs["state"] for button in (
            self.app._open_btn, self.app._save_btn, self.app._compare_btn, self.app._export_btn,
        )]

    def test_failed_and_unreached_switches_are_saved_then_compared_as_unknown(self):
        rows = [_switch(f"row-{n}", f"192.0.2.{n}") for n in (1, 2, 3)]
        self._poll(rows, {f"row-{n}": (_parsed(f"192.0.2.{n}", f"SW-0{n}"), None) for n in (1, 2, 3)})
        self.app._save_poll()

        later = self.app = _app()
        self._poll(rows, {
            "row-1": (_parsed("192.0.2.1", "SW-01", AFTER, link="Down"), None),
            "row-2": (None, "Authentication failed"),
        }, stopped=True)
        self.assertEqual(later._unpolled, [
            UnpolledSwitch("192.0.2.2", "Authentication failed"),
            UnpolledSwitch("192.0.2.3", "The poll was stopped first"),
        ])
        later._compare_poll()
        comparison = later._compare_view.show.call_args.args[0]
        self.assertEqual([(s.name, s.status) for s in comparison.switches], [
            ("SW-01", COMPARED), ("SW-02", UNKNOWN), ("SW-03", UNKNOWN),
        ])
        self.assertEqual(comparison.before.taken_at, BEFORE)
        later._navigate.assert_called_with("compare")
        self.assertEqual([s.host for s in later._poll_results], ["192.0.2.1"])

    def test_successful_retry_is_no_longer_unknown_and_keeps_the_corrected_address(self):
        rows = [_switch("a", "192.0.2.1"), _switch("b", "192.0.2.22")]
        self._poll(rows, {"a": (_parsed("192.0.2.1", "SW-01"), None), "b": (None, "Timed out")})
        self.app._save_poll()
        self.assertEqual(load_poll(self.path).unpolled, [UnpolledSwitch("192.0.2.22", "Timed out")])
        self.assertFalse(self.app._unsaved)

        rows[1]["host"] = "192.0.2.2"
        self._poll(rows, {"b": (None, "Authentication failed")}, retry_failed=True)
        self.assertEqual(self.app._unpolled, [UnpolledSwitch("192.0.2.2", "Authentication failed")])
        self.assertFalse(self.app._unsaved, "a failed retry adds nothing worth saving")
        self._poll(rows, {"b": (_parsed("192.0.2.2", "SW-02"), None)}, retry_failed=True)
        self.assertEqual(self.app._unpolled, [])
        self.assertTrue(self.app._unsaved)

    def test_opening_a_poll_shows_it_and_ends_retries_for_the_old_one(self):
        save_poll(Poll([_parsed("192.0.2.9", "OLD")], [UnpolledSwitch("192.0.2.8", "Timed out")], "0.0.1"), self.path)
        self._poll([_switch("a", "192.0.2.1"), _switch("b", "192.0.2.2")],
                   {"a": (_parsed("192.0.2.1", "SW-01"), None), "b": (None, "Timed out")})
        self.dialogs.askyesno.return_value = False
        self.app._open_poll()
        self.assertEqual([s.hostname for s in self.app._poll_results], ["SW-01"])
        self.assertEqual(self.app._failed_row_ids, {"b"})

        self.dialogs.askyesno.return_value = True
        self.app._open_poll()
        self.assertEqual([s.hostname for s in self.app._poll_results], ["OLD"])
        self.app._sidebar.set_failed_switches.assert_called_with(set())
        subtitle = self.app._subtitle.configure.call_args.kwargs["text"]
        self.assertIn("Saved poll from", subtitle)
        self.assertIn("1 not polled", subtitle)
        # Saving it again keeps who collected it and what was unknown.
        self.app._save_poll()
        again = load_poll(self.path)
        self.assertEqual((again.app_version, len(again.unpolled)), ("0.0.1", 1))

        self.dialogs.askyesno.reset_mock()
        self.app._open_poll()
        self.dialogs.askyesno.assert_not_called()   # nothing unsaved to lose

    def test_opening_a_poll_clears_a_search_but_leaves_an_unused_box_alone(self):
        save_poll(Poll([_parsed("192.0.2.9", "OLD")]), self.path)
        self.app._open_poll()
        self.app._search.delete.assert_not_called()    # it would lose its hint
        self.app._search.get.return_value = "vlan 20"
        self.app._open_poll()
        self.app._search.delete.assert_called_once_with(0, "end")
        self.app._link_filter.set.assert_called_with("All ports")

    def test_new_poll_after_opening_one_is_live_again(self):
        save_poll(Poll([_parsed("192.0.2.9", "OLD")], [UnpolledSwitch("192.0.2.8", "x")], "0.0.1"), self.path)
        self.app._open_poll()
        self._poll([_switch("a", "192.0.2.1")], {"a": (_parsed("192.0.2.1", "SW-01"), None)})
        self.assertIn("Live switch data", self.app._subtitle.configure.call_args.kwargs["text"])
        self.assertEqual(self.app._unpolled, [])
        self.assertNotEqual(self.app._poll_version, "0.0.1")

    def test_actions_follow_the_results_and_wait_for_polling(self):
        self.app._refresh_actions()
        self.assertEqual(self._states(), ["normal", "disabled", "disabled", "disabled"])
        self.app._start_poll(_config([_switch("a", "192.0.2.1")]))
        self.assertEqual(self._states(), ["disabled"] * 4)
        for action in (self.app._open_poll, self.app._save_poll, self.app._compare_poll):
            action()
        self.files.askopenfilename.assert_not_called()
        self.files.asksaveasfilename.assert_not_called()
        self.app._on_poll_finished([], [], False, {"a": (_parsed("192.0.2.1", "SW-01"), None)})
        self.assertEqual(self._states(), ["normal"] * 4)

    def test_cancelled_or_unreadable_file_changes_nothing(self):
        self._poll([_switch("a", "192.0.2.1")], {"a": (_parsed("192.0.2.1", "SW-01"), None)})
        self.path.write_text("not a poll", encoding="utf-8")
        for action in (self.app._open_poll, self.app._compare_poll):
            action()
        self.assertEqual(self.dialogs.showerror.call_count, 2)
        self.files.askopenfilename.return_value = ""
        for action in (self.app._open_poll, self.app._compare_poll):
            action()
        self.assertEqual(self.dialogs.showerror.call_count, 2)
        self.assertEqual([s.hostname for s in self.app._poll_results], ["SW-01"])
        self.app._compare_view.show.assert_not_called()

    def test_failed_save_is_reported_and_still_counts_as_unsaved(self):
        self._poll([_switch("a", "192.0.2.1")], {"a": (_parsed("192.0.2.1", "SW-01"), None)})
        with patch("pint_live.ui.app.save_poll", side_effect=OSError("disk full")):
            self.app._save_poll()
        self.dialogs.showerror.assert_called_once()
        self.dialogs.showinfo.assert_not_called()
        self.assertTrue(self.app._unsaved)

    def test_export_of_a_saved_poll_explains_the_missing_raw_sheets(self):
        save_poll(Poll([_parsed("192.0.2.9", "OLD")]), self.path)
        self.app._open_poll()
        self.app._arp_table = None
        self.app._sidebar.include_raw_outputs = True
        self.files.asksaveasfilename.return_value = str(self.path.with_suffix(".xlsx"))
        self.app._export()
        self.assertIn("no raw sheets", self.dialogs.showinfo.call_args.args[1])


class CompareViewTests(unittest.TestCase):
    def _compare(self, *, unpolled=(), later=None, version="1.0.0"):
        return compare_polls(
            Poll([_parsed("192.0.2.1", "SW-01"), _parsed("192.0.2.2", "SW-02")], app_version="1.0.0"),
            Poll(later or [
                _parsed("192.0.2.1", "SW-01", AFTER, link="Down", mac="0000.0000.0002"),
                _parsed("192.0.2.2", "SW-02", AFTER, mac="0000.0000.0002"),
            ], list(unpolled), version),
        )

    def _table(self):
        table = object.__new__(CompareTable)
        table._tree, table._configure_columns = MagicMock(), Mock()
        table._tree.get_children.return_value = ()
        return table

    def _rows(self, kind, comparison):
        table = self._table()
        table.show(kind, comparison.switches)
        return [(call.kwargs["text"], tuple(call.kwargs.get("values", ())), tuple(call.kwargs.get("tags", ())))
                for call in table._tree.insert.call_args_list]

    def test_each_list_shows_only_its_own_ports(self):
        comparison = self._compare()
        self.assertEqual(self._rows("ports", comparison), [
            ("SW-01  192.0.2.1", (), ("switch",)),
            ("1/1/1", ("Link", "Up", "Down", "Desk"), ("down",)),
            ("1/1/1", ("MACs", "Gone 0000.0000.0001", "New 0000.0000.0002", "Desk"), ()),
        ])
        self.assertEqual(self._rows("macs", comparison), [
            ("SW-02  192.0.2.2", (), ("switch",)),
            ("1/1/1", ("0000.0000.0001", "0000.0000.0002", "Desk"), ()),
        ])
        self.assertEqual(_summary("ports", comparison.switches), "1 of 2 ports changed · Link 1")

    def test_unknown_switch_is_first_marked_and_explained(self):
        comparison = self._compare(
            later=[_parsed("192.0.2.1", "SW-01", AFTER)], unpolled=[UnpolledSwitch("192.0.2.2", "Timed out")],
        )
        rows = self._rows("switches", comparison)
        self.assertEqual(rows[0], (
            "SW-02  192.0.2.2", (UNKNOWN, "Not polled in the later poll: Timed out"), ("unknown",),
        ))
        self.assertEqual(rows[1], ("SW-01  192.0.2.1", (COMPARED, "No changes"), ()))
        self.assertEqual(comparison_warnings(comparison), [
            "⚠ 1 switch unknown: SW-02. See Switches for the reasons.",
        ])
        self.assertEqual(_summary("switches", comparison.switches), "1 of 2 switches compared")

    def test_selected_row_is_given_in_full_with_its_switch(self):
        rows = {
            "switch": ("", "SW-01  192.0.2.1", {}),
            "port": ("switch", "1/1/1", {
                "value_1": "Tagged VLANs", "value_2": "—", "value_3": "Added: 20 (VOICE), 30 (CCTV)",
            }),
        }
        table = self._table()
        table._kind, tree = "ports", table._tree
        tree.__getitem__.return_value = ("value_1", "value_2", "value_3", "value_4")
        tree.parent.side_effect = lambda row: rows[row][0]
        tree.item.side_effect = lambda row, option: rows[row][1]
        tree.set.side_effect = lambda row, column: rows[row][2].get(column, "")
        for selected, text in (
            (("port",), "SW-01  192.0.2.1  1/1/1  Tagged VLANs\nAfter: Added: 20 (VOICE), 30 (CCTV)"),
            (("switch",), "SW-01  192.0.2.1"),
            ((), ""),
        ):
            with self.subTest(selected):
                tree.selection.return_value = selected
                self.assertEqual(table.selected_text(), text)

    def test_lists_without_rows_say_so(self):
        view = object.__new__(CompareView)
        view._comparison = self._compare(later=[
            _parsed("192.0.2.1", "SW-01", AFTER), _parsed("192.0.2.2", "SW-02", AFTER),
        ])
        view._table = self._table()
        view._lists = {kind: kind for kind in ("ports", "macs", "switches")}
        view._empty, view._selected, view._caption = Mock(), Mock(), Mock()
        for kind, text in (("ports", "No port changes found"), ("macs", "No ports differ only by MAC address")):
            view._select(kind)
            view._empty.configure.assert_called_with(text=text)
            view._selected.insert.assert_called_with("1.0", "Select a row to read it in full.")
            view._selected.reset_mock()
        self.assertEqual(view._empty.place.call_count, 2)
        view._empty.place_forget.assert_not_called()
        view._select("switches")
        view._empty.place_forget.assert_called_once()

    def _widths(self, kind, available, name="SW-01", scale=1):
        """Column widths for a table this many pixels wide, if each character of a name takes 10."""
        table = self._table()
        del table._configure_columns    # use the real one
        table._kind, tree = kind, table._tree
        table._get_widget_scaling = Mock(return_value=scale)
        columns = ["#0", *(f"value_{index}" for index in range(1, len(_COLUMNS[kind])))]
        tree.__getitem__.return_value = columns[1:]
        tree.winfo_width.return_value = available
        tree.get_children.return_value = ("X", name)
        tree.item.side_effect = lambda row, option: row
        with patch("pint_live.ui.compare_view.tkfont.Font") as font:
            font.return_value.measure.side_effect = lambda text: 10 * len(text)
            table._configure_columns()
        widths = {call.args[0]: call.kwargs["width"] for call in tree.column.call_args_list}
        return [widths[column] for column in columns]

    def test_spare_width_goes_to_the_columns_that_are_cut_off(self):
        for kind, available, scale, expected in (
            ("ports", 600, 1, [190, 125, 195, 195, 140]),       # too narrow, so it scrolls
            ("ports", 845, 1, [190, 125, 195, 195, 140]),       # the default window
            ("ports", 1345, 1, [190, 125, 395, 395, 240]),
            ("macs", 1344, 1, [190, 457, 457, 240]),
            ("switches", 1345, 1, [260, 145, 940]),
            ("ports", 1690, 2, [380, 250, 390, 390, 280]),      # the default window at 200%
            ("ports", 2690, 2, [380, 250, 790, 790, 480]),
        ):
            with self.subTest(kind=kind, available=available, scale=scale):
                self.assertEqual(self._widths(kind, available, scale=scale), expected)

    def test_long_switch_names_get_spare_width_first(self):
        name = "N" * 30     # 300 pixels, plus 28 for the indent
        self.assertEqual(self._widths("ports", 945, name), [290, 125, 195, 195, 140])
        self.assertEqual(self._widths("ports", 1345, name), [328, 125, 339, 340, 213])
        self.assertEqual(self._widths("switches", 1345, name), [328, 145, 872])
        self.assertEqual(self._widths("ports", 1790, name, scale=2), [380, 250, 430, 430, 300])

    def test_widths_follow_the_rows_and_the_window(self):
        table, rows_added = self._table(), []
        table._configure_columns.side_effect = lambda: rows_added.append(table._tree.insert.call_count)
        for kind in _COLUMNS:
            table._tree.insert.reset_mock()
            table.show(kind, self._compare().switches)
        self.assertTrue(all(rows_added) and len(rows_added) == 3, rows_added)

        def build(table, master, **kwargs):
            table._tree = MagicMock()

        with patch("pint_live.ui.compare_view.TreeTable.__init__", build):
            table = CompareTable(None, on_select=Mock())
        table._fill_width = Mock()
        dict(call.args for call in table._tree.bind.call_args_list)["<Configure>"](None)
        table._fill_width.assert_called_once_with()

    def test_misleading_comparisons_are_called_out(self):
        self.assertEqual(comparison_warnings(self._compare()), [])
        for text, comparison in [
            ("different versions of PiNT Live (1.0.0 and 1.1.0)", self._compare(version="1.1.0")),
            ("1 switch polled before but not after", self._compare(later=[_parsed("192.0.2.1", "SW-01", AFTER)])),
            ("Check that you chose the right file", self._compare(later=[_parsed("198.51.100.1", "X", AFTER)])),
            ("same poll twice", self._compare(later=[
                _parsed("192.0.2.1", "SW-01"), _parsed("192.0.2.2", "SW-02")])),
        ]:
            with self.subTest(text):
                warning, = comparison_warnings(comparison)
                self.assertIn(text, warning)


if __name__ == "__main__":
    unittest.main()
