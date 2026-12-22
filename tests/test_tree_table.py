import unittest
from unittest.mock import Mock, patch

from pint_live.models import InterfaceEntry, ParsedSwitchData
from pint_live.ui.compare_view import CompareTable
from pint_live.ui.results_table import ResultsTable
from pint_live.ui.tree_table import TreeTable


class FakeTree:
    """Holds column widths the way a Treeview does, without needing a display."""

    def __init__(self, available):
        self.available, self.columns, self.widths = available, (), {}
        self.heading = self.tag_configure = Mock()

    def configure(self, columns):
        self.columns = columns

    def __getitem__(self, option):
        return self.columns

    def column(self, column, option=None, **settings):
        if option:
            return self.widths[column]
        self.widths[column] = settings["width"]

    def winfo_width(self):
        return self.available


def _switch(hostname, *ports):
    return ParsedSwitchData(host="192.0.2.1", hostname=hostname, interfaces=[
        InterfaceEntry(port, "Up", "Forward", "Full", "1G", "No", "1") for port in ports
    ])


class ColumnWidthTests(unittest.TestCase):
    def _table(self, kind, available, name="X", model="", scale=1):
        table = object.__new__(ResultsTable if kind in ("results", "arp") else CompareTable)
        table._kind, table._arp_table = kind, kind if kind == "arp" else None
        table._tree, table._names, table._headings = FakeTree(available), ["X", name], ["X", name + model]
        table._get_widget_scaling = Mock(return_value=scale)
        table._text_width = lambda text: 10 * len(text)
        table._configure_columns()
        return table

    def _widths(self, *args, **kwargs):
        return list(self._table(*args, **kwargs)._tree.widths.values())

    def test_columns_fill_the_window(self):
        for kind, available, scale, expected in (
            ("results", 848, 1, [250, 70, 70, 70, 135, 120, 125, 140]),     # too narrow, so it scrolls
            ("results", 980, 1, [250, 70, 70, 70, 135, 120, 125, 140]),
            ("results", 1080, 1, [250, 70, 70, 70, 135, 200, 125, 160]),
            ("results", 1180, 1, [250, 70, 70, 70, 145, 220, 165, 190]),
            ("results", 1178, 1, [250, 70, 70, 70, 144, 219, 165, 190]),    # the opening size
            ("results", 2360, 2, [500, 140, 140, 140, 290, 440, 330, 380]),
            ("arp", 1178, 1, [250, 70, 70, 70, 135, 120, 125, 120, 150, 120, 140]),
            ("arp", 1690, 1, [250, 70, 70, 70, 145, 220, 165, 160, 190, 160, 190]),
            ("ports", 600, 1, [190, 125, 195, 195, 140]),
            ("ports", 845, 1, [190, 125, 195, 195, 140]),
            ("ports", 1345, 1, [190, 125, 395, 395, 240]),
            ("macs", 1344, 1, [190, 457, 457, 240]),
            ("switches", 1345, 1, [260, 145, 940]),
            ("ports", 1690, 2, [380, 250, 390, 390, 280]),
            ("ports", 2690, 2, [380, 250, 790, 790, 480]),
        ):
            with self.subTest(kind=kind, available=available, scale=scale):
                self.assertEqual(self._widths(kind, available, scale=scale), expected)

    def test_long_switch_names_get_spare_width_first(self):
        name = "N" * 30     # 300 pixels, plus 28 for the indent, both doubled at 200%
        for kind, available, scale, expected in (
            ("results", 1000, 1, [270, 70, 70, 70, 135, 120, 125, 140]),
            ("results", 1098, 1, [328, 70, 70, 70, 135, 160, 125, 140]),
            ("results", 1258, 1, [328, 70, 70, 70, 145, 220, 165, 190]),
            ("ports", 945, 1, [290, 125, 195, 195, 140]),
            ("ports", 1345, 1, [328, 125, 339, 340, 213]),
            ("switches", 1345, 1, [328, 145, 872]),
            ("ports", 1790, 2, [480, 250, 390, 390, 280]),
            ("ports", 2690, 2, [656, 250, 679, 680, 425]),
        ):
            with self.subTest(kind=kind, available=available, scale=scale):
                self.assertEqual(self._widths(kind, available, name * scale, scale=scale), expected)

    def test_switch_model_waits_until_the_lists_have_their_usual_width(self):
        name, model = "N" * 30, "M" * 10    # 328 pixels, or 428 with the model
        for available, expected in (
            (1178, [328, 70, 70, 70, 135, 200, 125, 180]),
            (1228, [378, 70, 70, 70, 135, 200, 125, 180]),
            (1278, [428, 70, 70, 70, 135, 200, 125, 180]),
            (1358, [428, 70, 70, 70, 145, 220, 165, 190]),
        ):
            with self.subTest(available=available):
                self.assertEqual(self._widths("results", available, name, model), expected)

    def test_widths_follow_the_window_until_a_column_is_dragged(self):
        for kind in ("results", "ports"):
            with self.subTest(kind=kind):
                table = self._table(kind, 1345)
                automatic = dict(table._tree.widths)
                for available in (1900, 1345):
                    table._tree.available = available
                    table._fill_width()
                    self.assertEqual(sum(table._tree.widths.values()), available)
                self.assertEqual(table._tree.widths, automatic)

                table._tree.widths["value_1"] += 40
                dragged = dict(table._tree.widths)
                table._tree.available = 1900
                table._fill_width()
                self.assertEqual(table._tree.widths, dragged)

                table._tree.available = 1345
                table._configure_columns()      # as when address data is loaded
                self.assertEqual(table._tree.widths, automatic)

    def test_resizing_the_window_updates_the_widths(self):
        def build(table, master, **kwargs):
            table.grid_rowconfigure = table.grid_columnconfigure = Mock()
            table._get_widget_scaling = Mock(return_value=1)

        with (
            patch("pint_live.ui.tree_table.ctk.CTkFrame.__init__", build),
            patch("pint_live.ui.tree_table.ctk.CTkScrollbar"),
            patch("pint_live.ui.tree_table.ttk") as ttk, patch("pint_live.ui.tree_table.tkfont"),
            patch.object(TreeTable, "_fill_width") as fill_width,
        ):
            ResultsTable(None)
            fill_width.reset_mock()
            dict(call.args for call in ttk.Treeview.return_value.bind.call_args_list)["<Configure>"](None)
            fill_width.assert_called_once_with()

    def test_results_fit_every_switch_even_while_a_search_hides_some(self):
        table = object.__new__(ResultsTable)
        table._arp_table, table._tree, table._fill_width = None, Mock(), Mock()
        table._tree.get_children.return_value = ()
        switches = [_switch("SW-01", "1/1/1"), _switch("SW-LONG-NAME", "1/1/2"), _switch("", "1/1/3")]
        for switch in switches:
            switch.model = "ICX7150"
        switches[0].warnings = ["A MAC table could not be read"]
        self.assertEqual(table.populate(switches, "1/1/1"), 1)
        self.assertEqual(table._names, ["⚠ SW-01  192.0.2.1", "SW-LONG-NAME  192.0.2.1", "192.0.2.1"])
        self.assertEqual(table._headings, [
            "⚠ SW-01  192.0.2.1 · ICX7150", "SW-LONG-NAME  192.0.2.1 · ICX7150", "192.0.2.1  ICX7150",
        ])
        table._fill_width.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
