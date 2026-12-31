"""Keyboard, mouse, file and Results paths without any switch connection."""

from unittest.mock import patch

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from openpyxl import load_workbook

from pint_live.models import NeighborEntry, Poll
from pint_live.ui import app, theme
from scripts.map_example import sample
from tests.qt import WindowCase, parsed, qt, wait_until


class MapTests(WindowCase):
    def setUp(self):
        super().setUp()
        self.page = self.window.map_page
        self.canvas = self.page.canvas
        self.enterContext(patch("socket.socket", side_effect=AssertionError("Map opened a socket")))
        self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("Map tried DNS")))
        self.addCleanup(self.assertEqual, self.logins, [])

    def show_map(self, *answers):
        self.polled(*answers)
        self.window.nav[app.MAP].click()
        qt.processEvents()

    def test_keyboard_search_and_correct_member_in_collapsed_filtered_results(self):
        self.show_map(*sample().switches, "Timed out")
        results = self.window.results
        results.table.open_all(False)
        results._search("unmatched")
        self.window._find()
        self.assertIs(self.window.focusWidget(), self.page.search)
        self.page.search.setText("Core")
        QTest.keyClick(self.page.search, Qt.Key_Return)
        self.assertIs(self.window.focusWidget(), self.page.main)
        QTest.keyClick(self.page.main, Qt.Key_Down)
        QTest.qWait(180)
        self.assertIn("lg6", self.page.main.currentItem().text())
        QTest.keyClick(self.page.main, Qt.Key_Return)
        tree = self.page.details
        self.assertIs(self.window.focusWidget(), tree)
        self.assertEqual(tree.topLevelItem(0).childCount(), 2)
        self.assertIn("Up", tree.topLevelItem(0).child(0).text(0))
        QTest.keyClick(tree, Qt.Key_Left)
        self.assertFalse(tree.topLevelItem(0).isExpanded())
        QTest.keyClick(tree, Qt.Key_Right)
        QTest.keyClick(tree, Qt.Key_Down)
        QTest.keyClick(tree, Qt.Key_Down)
        QTest.keyClick(tree, Qt.Key_Return)
        self.assertTrue(results.details.isVisible())
        port, = results.table.selection()
        self.assertEqual((port.switch.hostname, port.entry.port), ("Core", "1/1/21"))

    def test_save_reopen_and_export_from_map(self):
        self.show_map(*sample().switches, "Timed out")

        def endpoints():
            return [(link.caption, link.status, len(link.reports)) for link in self.page.graph.links]

        before = endpoints()
        self.assertEqual(len(before), 3)
        path = self.folder / "saved.json"
        self.choose_file(path)
        self.window.save_poll()
        self.show_map(parsed())
        self.assertFalse(self.page.graph.links)
        self.choose_file(path)
        self.page.open_button.click()
        self.window.go(app.MAP)
        self.assertTrue(self.window.space.opened)
        self.assertEqual(endpoints(), before)
        self.assertEqual(len(self.canvas.scene().items()), 7)
        self.assertTrue(self.page.graph.switches[-1].unknown)
        self.page.main.setCurrentRow(6)
        self.assertIn("Timed out", self.page.context.text())
        self.assertFalse(self.page.results_button.isEnabled())
        workbook = self.folder / "reopened.xlsx"
        self.choose_file(workbook)
        self.window.export(False)
        wait_until(lambda: self.window.exporting is None)
        book = load_workbook(workbook)
        self.addCleanup(book.close)
        self.assertEqual(len(book.sheetnames), 6)
        self.assertEqual(book.sheetnames[0], "Summary")
        self.assertIn("Gi1/0/4", [cell.value for sheet in book for row in sheet for cell in row])

    def test_mouse_link_switch_zoom_pan_fit_and_both_themes(self):
        self.addCleanup(theme.apply, theme.MIDNIGHT)
        self.show_map(*sample().switches, "Timed out")
        view = self.canvas
        for mode, size in ((theme.MIDNIGHT, (1440, 900)), (theme.DAYLIGHT, (1000, 560))):
            theme.apply(mode)
            self.window.resize(*size)
            qt.processEvents()
            self.page.fit_button.click()
            for link in self.page.graph.links:
                point = view.mapFromScene(view._items[link].centre)
                QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=point)
                self.assertEqual(self.page.heading.text(), link.caption)
            booth = self.page.graph.switches[2]
            point = view.mapFromScene(view._items[booth].pos())
            QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=point)
            self.assertEqual(self.page.heading.text(), booth.title)
            self.assertEqual(self.page.details.topLevelItemCount(), 2)
            self.assertFalse(view.grab().isNull())
            fitted = view.transform().m11()
            centre = view.viewport().rect().center()
            origin = view.mapToScene(centre)
            QTest.mousePress(view.viewport(), Qt.LeftButton, pos=centre)
            QTest.mouseMove(view.viewport(), centre + QPoint(40, 20))
            QTest.mouseRelease(view.viewport(), Qt.LeftButton, pos=centre + QPoint(40, 20))
            self.assertNotEqual(view.mapToScene(centre), origin)
            self.page.fit_button.click()
            self.assertEqual(view.mapToScene(centre), origin)
            for _ in range(4):
                self.page.zoom_in.click()
            self.assertGreater(view.transform().m11(), fitted)
            bar = view.horizontalScrollBar()
            bar.setValue((bar.maximum() + bar.minimum()) // 2)
            previous = bar.value()
            start = view.viewport().rect().center()
            QTest.mousePress(view.viewport(), Qt.LeftButton, pos=start)
            QTest.mouseMove(view.viewport(), start + QPoint(40, 0))
            QTest.mouseRelease(view.viewport(), Qt.LeftButton, pos=start + QPoint(40, 0))
            self.assertNotEqual(previous, bar.value())
            self.assertEqual(self.page.heading.text(), booth.title)
            self.page.fit_button.click()
            self.assertAlmostEqual(view.transform().m11(), fitted)

    def test_a_scroll_zooms_by_how_far_it_moved(self):
        self.show_map(*sample().switches)
        view = self.canvas

        def scroll(distance, times=1):
            view.fit()
            before = view.transform().m11()
            centre = QPointF(view.viewport().rect().center())
            for _ in range(times):
                qt.sendEvent(view.viewport(), QWheelEvent(
                    centre, view.viewport().mapToGlobal(centre), QPoint(), QPoint(0, distance),
                    Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))
            return view.transform().m11() / before

        notch = scroll(120)                     # A wheel moves 120 for each notch.
        self.assertAlmostEqual(notch, 1.2)
        self.assertAlmostEqual(scroll(-120), 1 / 1.2)
        self.assertLess(scroll(6), 1.02)        # A trackpad sends many small steps.
        self.assertAlmostEqual(scroll(6, 20), notch)

    def test_empty_failed_only_unresolved_and_missing_member_state(self):
        self.window.go(app.MAP)
        self.assertTrue(self.page.empty.isVisible())
        self.show_map("No reply")
        self.assertIn("Unknown", self.page.context.text())
        self.assertFalse(self.page.results_button.isEnabled())
        poll = sample()
        core = poll.switches[0]
        core.lags[0].link = core.interfaces[0].link = ""
        core.neighbors = [NeighborEntry("LLDP", "1/1/20", "Outside", "", "22")]
        self.show_map(core)
        self.assertIn("Missing peer", self.page.context.text())
        self.assertEqual(len(self.canvas.scene().items()), 1)
        lag = self.page.details.topLevelItem(0)
        self.assertIn("Unknown", lag.text(0))
        self.assertIn("Unknown", lag.child(0).text(0))
        self.page.search.setText("nothing found")
        wait_until(lambda: not self.page.main.count())
        self.assertEqual(self.page.details.topLevelItemCount(), 0)
        self.assertFalse(self.page.results_button.isEnabled())
        self.page.set_poll(Poll([]))
        self.assertFalse(self.page.search.text())
        self.assertTrue(self.page.empty.isVisible())

    def test_retry_replaces_unknown_without_keeping_the_old_site(self):
        first = parsed(neighbors=[NeighborEntry("LLDP", "1/1/1", "Edge", "192.0.2.2", "2")])
        self.show_map(first, "No reply")
        link, = self.page.graph.links
        self.assertTrue(link.target.unknown)
        self.page.search.setText("Unknown")
        job, = self.window.space.start(retry=True)
        edge = parsed("192.0.2.2", "Edge", ports=("2",),
                      neighbors=[NeighborEntry("LLDP", "2", "SW-01", "", "1/1/1")])
        self.window._on_polled({job["row_id"]: (edge, None)}, False)
        link, = self.page.graph.links
        self.assertEqual(link.status, "Reciprocal")
        self.assertFalse(self.page.search.text())
        self.assertFalse(link.target.unknown)
        self.assertEqual(len(self.canvas.scene().items()), 3)

    def test_conflicting_inventory_shows_both_states_without_navigation(self):
        booth = sample().switches[2]
        booth.interfaces[1].port = "A1"
        booth.interfaces[1].link = "Down"
        self.show_map(booth)
        top = self.page.details.topLevelItem(0)
        self.assertIn("Ambiguous port", top.text(0))
        self.assertIn("Up", top.child(0).text(0))
        self.assertIn("Down", top.child(1).text(0))
        for item in (top, top.child(0), top.child(1)):
            self.page.details.setCurrentItem(item)
            self.assertFalse(self.page.results_button.isEnabled())
        with patch.object(self.window.results.table, "select") as select:
            self.window.results.show_port(booth, "A1")
            select.assert_not_called()

    def test_ambiguous_name_no_line_and_ports_still_accessible(self):
        self.show_map(parsed(neighbors=[NeighborEntry("LLDP", "1/1/1", "Edge", "", "2")]),
                      parsed("192.0.2.2", "Edge", ports=("2",)), parsed("192.0.2.3", "Edge", ports=("2",)))
        self.assertEqual(len(self.canvas.scene().items()), 3)
        self.assertIn("Ambiguous peer", self.page.context.text())
        self.page.main.setCurrentRow(3)
        self.page.results_button.click()
        port, = self.window.results.table.selection()
        self.assertEqual(port.switch.host, "192.0.2.3")
