"""The table every page shares: its columns, headings, keyboard and copying."""

import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest

from pint_live.ui import table as tables
from pint_live.ui.table import HEADING, ROW, Cell, Column, Group, Table
from tests.qt import qt, right_click, rows, wait_until

COLUMNS = [
    Column("Port", 100, 120, share=1), Column("Link", 60, 80),
    Column("Address", 80, 140, share=3, drop=2), Column("Description", 50, 100, drop=1),
]


class TableCase(unittest.TestCase):
    def setUp(self):
        self.described = []
        self.table = Table(COLUMNS, self._cells, "Ports", several=True)
        self.addCleanup(self.table.deleteLater)
        self.table.resize(440, 400)
        self.table.show()

    def _cells(self, item):
        self.described.append(item)
        return [Cell(item[0], strong=True), Cell("Up", pill=True), Cell("192.0.2.1", "Lease", "+2", mono=True), Cell("Desk")]

    def groups(self, *sizes):
        """Groups called A, B and so on, with rows A1, A2 and so on."""
        return [
            Group(name, f"Switch {name}", rows=[(f"{name}{number}",) for number in range(1, size + 1)])
            for name, size in zip("ABCDEF", sizes)
        ]

    def shown(self):
        return [row[0] for row in rows(self.table)]


class TextTests(unittest.TestCase):
    def drawn(self, cell, width):
        painter = Mock()
        tables._paint_text(painter, QRect(0, 0, width, ROW), cell)
        return [call.args[-1] for call in painter.drawText.call_args_list]

    def test_the_quieter_text_is_shortened_only_while_it_still_helps(self):
        address = Cell("192.0.2.1", "Lease")
        needed = tables._width(address) + 1
        self.assertEqual(self.drawn(address, needed), ["192.0.2.1", "Lease"])
        self.assertEqual(self.drawn(address, needed - 2), ["192.0.2.1"])
        name = self.drawn(Cell("99", "MANAGEMENT-AND-MONITORING"), 110)[1]
        self.assertTrue(name.startswith("MAN") and name.endswith("…"), name)


class ColumnTests(TableCase):
    def widths(self):
        return [self.table.columnWidth(index) for index in range(len(COLUMNS)) if not self.table.isColumnHidden(index)]

    def test_columns_fill_the_table_then_give_way_then_scroll(self):
        for room, expected in (
            (440, [120, 80, 140, 100]), (640, [170, 80, 290, 100]), (365, [110, 70, 110, 75]),
            (290, [100, 60, 80, 50]), (200, [100, 60, 80, 50]),
        ):
            with self.subTest(room=room):
                self.table.resize(room, 400)
                self.assertEqual(self.widths(), expected)

    def test_a_compact_table_drops_what_matters_least_instead_of_scrolling(self):
        self.table.set_compact(True)
        for room, hidden in ((290, []), (289, [2]), (210, [2]), (209, [2, 3]), (100, [2, 3])):
            with self.subTest(room=room):
                self.table.resize(room, 400)
                self.assertEqual([index for index in range(len(COLUMNS)) if self.table.isColumnHidden(index)], hidden)
                self.assertGreaterEqual(sum(self.widths()), room)
        self.table.set_compact(False)
        self.assertEqual(len(self.widths()), 4)

    def test_hidden_columns_leave_their_width_to_the_rest(self):
        self.table.set_hidden({2})
        self.assertEqual(sum(self.widths()), 440)
        self.assertEqual(len(self.widths()), 3)
        self.table.set_hidden(set())
        self.assertEqual(self.widths(), [120, 80, 140, 100])

    def test_a_column_set_by_hand_stays_until_it_is_reset(self):
        with patch.object(tables.QApplication, "mouseButtons", return_value=Qt.LeftButton):
            self.table.horizontalHeader().resizeSection(0, 200)
        self.table.resize(800, 400)
        self.assertEqual(self.widths(), [200, 80, 140, 100])
        self.table.horizontalHeader().sectionHandleDoubleClicked.emit(0)
        self.assertEqual(sum(self.widths()), 800)

    def test_columns_hidden_by_a_click_were_not_set_by_hand(self):
        self.table.resize(209, 400)
        with patch.object(tables.QApplication, "mouseButtons", return_value=Qt.LeftButton):
            self.table.set_compact(True)
            self.assertEqual(len(self.widths()), 2)
            self.table.set_compact(False)
        self.table.resize(640, 400)
        self.assertEqual(self.widths(), [170, 80, 290, 100])


class HeadingTests(TableCase):
    def test_a_search_opens_everything_without_forgetting_what_was_closed(self):
        groups = self.groups(2, 1, 1)
        self.table.show_groups(groups)
        self.table.toggle(groups[0])
        self.assertEqual(self.shown(), ["Switch A", "Switch B", "B1", "Switch C", "C1"])
        self.table.show_groups(groups, all_open=True)
        self.assertEqual(len(self.shown()), 7)
        self.table.show_groups(groups)
        self.assertEqual(len(self.shown()), 5)

        self.table.show_groups(groups, all_open=True)
        self.table.toggle(groups[1])        # only the one that was clicked
        self.assertEqual(self.shown(), ["Switch A", "A1", "A2", "Switch B", "Switch C", "C1"])
        self.table.show_groups(groups, all_open=True)       # the next letter of the search
        self.assertEqual(len(self.shown()), 7)
        self.table.show_groups(groups)
        self.assertEqual(self.shown(), ["Switch A", "Switch B", "B1", "Switch C", "C1"], "as it was before the search")

    def test_mouse_and_keyboard_both_open_and_close(self):
        self.table.show_groups(self.groups(1, 1))
        QTest.mouseClick(self.table.viewport(), Qt.LeftButton, pos=QPoint(40, 10))
        self.assertEqual(self.shown(), ["Switch A", "Switch B", "B1"])
        self.table.select(self.table.groups[0])
        for key, expected in ((Qt.Key_Right, 4), (Qt.Key_Right, 4), (Qt.Key_Left, 3), (Qt.Key_Space, 4), (Qt.Key_Return, 3)):
            QTest.keyClick(self.table, key)
            self.assertEqual(len(self.shown()), expected)
            self.assertEqual(self.table.selection(), [self.table.groups[0]])

    def test_the_heading_of_the_rows_in_view_stays_in_view(self):
        self.table.resize(440, 200)
        first, second = self.groups(20, 20)
        self.table.show_groups([first, second])
        scroll = self.table.verticalScrollBar()
        self.assertIsNone(self.table._pinned(), "already at the top")
        scroll.setValue(ROW)
        self.assertEqual((self.table._pinned()[0], self.table._pinned()[1].top()), (first, 0))
        scroll.setValue(20 * ROW + 10)      # the next heading pushes it out
        self.assertEqual((self.table._pinned()[0], self.table._pinned()[1].top()), (first, -10))
        scroll.setValue(HEADING + 20 * ROW + 5)
        self.assertEqual(self.table._pinned()[0], second)
        QTest.mouseClick(self.table.viewport(), Qt.LeftButton, pos=QPoint(40, 10))
        self.assertFalse(self.table.is_open(second), "and it can be clicked there")

    def test_a_row_reached_by_the_keyboard_is_never_behind_a_heading(self):
        self.table.resize(440, 200)
        self.table.show_groups(self.groups(20, 20))
        self.table.setFocus()
        for key in (Qt.Key_Down, Qt.Key_Up):
            for _ in range(41):
                QTest.keyClick(self.table, key)
                row = self.table.currentIndex().row()
                top, item = self.table.rowViewportPosition(row), self.table.items[row]
                self.assertGreaterEqual(top, 0 if isinstance(item, Group) else HEADING, item)
                self.assertLessEqual(top + self.table.rowHeight(row), self.table.viewport().height(), item)

    def test_every_row_keeps_its_own_height_as_headings_move(self):
        groups = self.groups(2, 1)
        self.table.show_groups(groups)
        for _ in range(2):
            self.table.toggle(groups[0])
        self.assertEqual([self.table.rowHeight(row) for row in range(5)], [HEADING, ROW, ROW, HEADING, ROW])

    def test_a_large_site_is_described_only_as_it_is_seen(self):
        self.table.show_groups(self.groups(5000))
        self.table.grab()
        self.assertLess(len(set(self.described)), 30)


class RowTests(TableCase):
    def setUp(self):
        super().setUp()
        self.items = [("1",), ("2",), ("3",)]
        self.table.show_items(self.items)

    def test_the_selection_survives_a_refresh_but_not_a_removal(self):
        picked = Mock()
        self.table.picked.connect(picked)
        self.table.select(self.items[1])
        picked.assert_called_with(self.items[1])
        self.table.show_items(self.items[1:])
        self.assertEqual(self.table.selection(), [self.items[1]])
        self.table.show_items(self.items[:1])
        self.assertEqual(self.table.selection(), [])
        picked.assert_called_with(None)
        self.table.selectAll()
        picked.reset_mock()
        self.table.show_items(self.items)
        self.table.selectAll()
        picked.assert_called_with(None)     # several at once have no single one to show

    def test_shift_and_the_keyboard_carry_on_from_the_same_row_after_a_refresh(self):
        items = [(str(number),) for number in range(9)]
        click = lambda row, held=Qt.NoModifier: QTest.mouseClick(
            self.table.viewport(), Qt.LeftButton, held, QPoint(40, row * ROW + ROW // 2))
        opened = Mock()
        self.table.opened.connect(opened)
        for after in (items, items[1:]):        # a change of status, and a switch removed
            self.table.show_items(items)
            click(3)
            self.table.show_items(list(after))
            QTest.keyClick(self.table, Qt.Key_Return)
            opened.assert_called_with(items[3])
            click(after.index(items[6]), Qt.ShiftModifier)
            self.assertEqual(self.table.selection(), items[3:7])
            self.table.select(items[4])         # with Shift still held
            self.assertEqual(self.table.selection(), [items[4]])

    def test_a_refresh_leaves_the_view_where_it_was(self):
        items = [(str(number),) for number in range(50)]
        self.table.resize(200, 400)             # too narrow for every column
        self.table.show_items(items)
        self.table.select(items[2])
        bars = self.table.verticalScrollBar(), self.table.horizontalScrollBar()
        for bar in bars:
            bar.setValue(60)
        self.table.show_items(items[:-1])
        self.assertEqual([bar.value() for bar in bars], [60, 60])
        self.assertEqual(self.table.selection(), [items[2]])

    def test_a_large_selection_is_restored_in_one_step(self):
        items = [(str(number),) for number in range(300)]
        self.table.show_items(items)
        self.table.selectAll()
        picked = Mock()
        self.table.picked.connect(picked)
        self.table.show_items(items[1:])
        self.assertEqual(self.table.selection(), items[1:])
        self.assertLessEqual(picked.call_count, 2)

    def test_a_cell_that_shows_only_some_values_is_copied_in_full(self):
        every = [f"0000.0000.000{number}" for number in range(3)]
        self.table._model._describe = lambda item: [
            Cell(item[0]), Cell("Up"), Cell(every[0], badge="+2", every=every), Cell(every=["", "till-3", ""])]
        self.table.show_items(self.items[:1])
        self.assertEqual(right_click(self.table, 0, 2, "Copy Address (all 3)"), ", ".join(every))
        self.assertEqual(right_click(self.table, 0, 3, "Copy Description"), "till-3")
        self.assertEqual(right_click(self.table, 0, 1, "Copy Link"), "Up")
        # Blanks keep each value in step with the others on the row, and a narrow window leaves nothing out.
        row = f"1\tUp\t{', '.join(every)}\t, till-3, "
        self.assertEqual(right_click(self.table, 0, 0, "Copy row"), row)
        self.table.resize(209, 400)
        self.table.set_compact(True)
        self.assertTrue(self.table.isColumnHidden(2) and self.table.isColumnHidden(3))
        self.assertEqual(right_click(self.table, 0, 0, "Copy row"), row)

    def test_copying_gives_the_visible_columns_without_headings(self):
        self.table.set_hidden({3})
        self.table.selectAll()
        QTest.keySequence(self.table, "Ctrl+C")
        self.assertEqual(qt.clipboard().text(), "\n".join(f"{number}\tUp\t192.0.2.1 Lease +2" for number in (1, 2, 3)))
        groups = self.groups(1)
        self.table.show_groups(groups)
        self.table.select(groups[0])
        self.table.copy()
        self.assertIn("192.0.2.1", qt.clipboard().text(), "a heading alone has nothing to copy")

    def test_a_row_opens_and_offers_its_own_buttons(self):
        opened, removed = Mock(), Mock()
        self.table.opened.connect(opened)
        self.table.actions_for = lambda item: [("trash", "Remove", lambda: removed(item))]
        middle = QPoint(40, ROW + ROW // 2)
        QTest.mouseClick(self.table.viewport(), Qt.LeftButton, pos=middle)
        QTest.mouseDClick(self.table.viewport(), Qt.LeftButton, pos=middle)
        opened.assert_called_once_with(self.items[1])
        self.table.select(self.items[2])
        QTest.keyClick(self.table, Qt.Key_Return)
        opened.assert_called_with(self.items[2])

        QTest.mouseMove(self.table.viewport(), middle)
        self.table._hover = 1       # as the mouse leaves it
        (button, _), = self.table._buttons(1)
        self.assertEqual(self.table._tip(button.center()), "Remove")
        QTest.mouseClick(self.table.viewport(), Qt.LeftButton, pos=button.center())
        wait_until(lambda: removed.called)
        removed.assert_called_once_with(self.items[1])

    def test_only_text_that_was_cut_short_has_a_tooltip(self):
        long = "A description much too long for a column of this width. " * 4
        self.table._model._describe = lambda item: [Cell("1/1/1"), Cell("Up"), Cell(), Cell(long)]
        self.table.show_items(self.items)
        inside = lambda column: QPoint(self.table.columnViewportPosition(column) + 20, 10)
        self.assertEqual([self.table._tip(inside(column)) for column in (0, 1, 3)], ["", "", long])


if __name__ == "__main__":
    unittest.main()
