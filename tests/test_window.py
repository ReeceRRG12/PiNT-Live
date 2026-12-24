"""The window as a whole: its pages, themes, title bar and housekeeping."""

import gc
import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtCore import QPoint, QRect, QSize, Qt, qInstallMessageHandler
from PySide6.QtGui import QAccessible, QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QAbstractItemView, QApplication, QHeaderView, QLineEdit, QMenu, QToolButton, QWidget

from pint_live.compare import compare_polls
from pint_live.models import NeighborEntry, Poll
from pint_live.ui import app, theme
from tests.qt import WindowCase, parsed, qt, while_open

MAC = "0000.0000.0001"


class WindowTests(WindowCase):
    def test_every_page_is_drawn_in_every_theme_without_a_complaint_from_qt(self):
        self.addCleanup(theme.apply, theme.MIDNIGHT)
        self.addCleanup(qInstallMessageHandler, None)
        said = []
        qInstallMessageHandler(lambda kind, context, text: said.append(text))
        window = self.window
        switch = parsed(macs=[(MAC, "1/1/1")], warnings=["show lag was refused"],
                        neighbors=[NeighborEntry("LLDP", "1/1/1", "ap-lobby")])
        for filled in (False, True):
            if filled:
                self.polled(switch, "Timed out")
                window.comparison.show_comparison(compare_polls(Poll([parsed()]), window.space.poll))
                window.results.table.select(window.results.table.groups[0].rows[0])
                window.toast.say("Saved", "Open", Mock())
            for choice in (theme.DAYLIGHT, theme.MIDNIGHT):
                window._set_appearance(choice)
                for name in window.pages:
                    window.go(name)
                    self.assertFalse(window.grab().isNull())
        self.assertEqual(said, [])

    def test_the_theme_changes_everything_at_once_and_is_remembered(self):
        self.addCleanup(theme.apply, theme.MIDNIGHT)
        page = lambda: self.window.grab().toImage().pixelColor(600, 15).name().upper()
        self.assertEqual(page(), theme.THEMES[theme.MIDNIGHT].window)
        self.window.settings.appearance._buttons[theme.DAYLIGHT].click()
        self.assertEqual(page(), theme.THEMES[theme.DAYLIGHT].window)
        self.assertEqual(json.loads((self.folder / "updates.json").read_text()), {"appearance": "daylight"})
        again = app.MainWindow()
        self.addCleanup(self._close, again)
        self.assertEqual(again.settings.appearance.value, theme.DAYLIGHT)

    def test_a_theme_that_cannot_be_saved_still_applies(self):
        self.addCleanup(theme.apply, theme.MIDNIGHT)
        with patch.object(app.update_settings, "save_appearance", side_effect=PermissionError):
            self.window.settings.appearance._buttons[theme.DAYLIGHT].click()
        self.assertFalse(theme.current().dark)
        self.assertIn("could not be remembered", self.window.toast._text.text())

    def test_every_control_has_a_name_for_screen_readers(self):
        self.window.space.add("192.0.2.1")
        for filled in (False, True):
            if filled:
                self.polled(parsed(macs=[(MAC, "1/1/1")]), "Timed out")
                self.window.comparison.show_comparison(compare_polls(Poll([parsed()]), self.window.space.poll))
                self.window.results.search.setText("1/1/1")
            for name in self.window.pages:
                self.window.go(name)
                for control in self.window.findChildren(QWidget):
                    if isinstance(control, (QAbstractButton, QLineEdit, QAbstractItemView)) and control.isVisibleTo(self.window) \
                            and not isinstance(control, QHeaderView):
                        said = QAccessible.queryAccessibleInterface(control).text(QAccessible.Name)
                        self.assertTrue(said, f"{type(control).__name__} in {type(control.parent()).__name__} on {name}")

    def test_pages_open_ready_for_the_keyboard(self):
        window = self.window
        self.assertIs(window.focusWidget(), window.switches.entry)
        window.space.add("192.0.2.1")
        window.switches.refresh()
        for name, expected in ((app.SWITCHES, window.switches.table), (app.RESULTS, window.results), (app.COMPARE, window.comparison)):
            window.go(name)
            self.assertIs(window.focusWidget(), expected)
            self.assertTrue(window.nav[name].isChecked())
        self.polled(parsed())
        window.go(app.RESULTS)
        self.assertIs(window.focusWidget(), window.results.table)

    def test_the_program_opens_in_the_middle_of_a_small_screen(self):
        with patch.object(app, "_tidy_memory"), \
                patch.object(app, "QApplication", Mock(return_value=qt, platformName=qt.platformName)):
            _, window = app.start(allow_launch_check=False)
        self.addCleanup(self._close, window)
        self.assertEqual(window.screen().size(), QSize(800, 800))
        self.assertEqual(window.geometry(), QRect(20, 30, 760, 740))

    def test_button_menus_open_below_the_button_and_inside_the_window(self):
        window = self.window
        window.resize(window.minimumSize())
        self.polled(parsed())
        for page, button in ((app.RESULTS, window.results.export_button), (app.SWITCHES, window.switches.vendor)):
            with self.subTest(page), patch.object(QMenu, "popup") as popup:
                window.go(page)
                button.click()
                area = QRect(popup.call_args.args[0], button._menu.sizeHint().expandedTo(QSize(button.width(), 0)))
                edges = QRect(button.mapToGlobal(QPoint()), button.size())
                self.assertTrue(window.geometry().contains(area))
                self.assertTrue(area.left() == edges.left() or area.right() == edges.right())
                self.assertTrue(0 < area.top() - edges.bottom() < 10)

    def test_pressing_a_fields_icon_goes_to_the_field(self):
        entry = self.window.switches.entry
        self.window.switches.password.setFocus()
        self.assertIsNot(self.window.focusWidget(), entry)
        entry.findChild(QToolButton).click()        # as a screen reader does
        self.assertIs(self.window.focusWidget(), entry)

    def test_text_fields_have_a_menu_in_the_same_style(self):
        for field in (self.window.switches.entry, self.window.switches.password):
            field.setText("192.0.2.1")
            QApplication.sendEvent(field, QContextMenuEvent(QContextMenuEvent.Mouse, QPoint(5, 5), field.mapToGlobal(QPoint(5, 5))))
            choices = QApplication.activePopupWidget()
            self.assertTrue(choices.property("rounded"))
            self.assertIn("Select All", [action.text().split("\t")[0] for action in choices.actions()])
            choices.close()

    def test_a_long_file_name_leaves_room_for_the_button(self):
        self.window.resize(self.window.minimumSize())
        self.window.toast.say(f"Saved {'site-' * 50}.xlsx", "Open", Mock())
        toast = self.window.toast
        self.assertTrue(self.window.rect().contains(toast.geometry()), toast.geometry())
        self.assertRegex(toast._text.text(), r"^Saved site-.+….+\.xlsx$")

    def test_many_missing_switches_are_counted_not_listed(self):
        self.polled(parsed(), *["Timed out"] * 5)
        text = self.window.results.banner.text.text()
        self.assertTrue(text.startswith("5 switches not read: 192.0.2.2 (Timed out); 192.0.2.3"))
        self.assertTrue(text.endswith("; and 2 more"))

    def test_the_top_of_the_window_moves_it_on_a_mac_only(self):
        handle = Mock()
        for mac, sheets, height, moved in ((True, [], 10, 1), (True, [], 300, 0), (True, [Mock()], 10, 0), (False, [], 10, 0)):
            handle.reset_mock()
            self.window.sheets[:] = sheets
            with patch.object(app, "_MAC", mac), patch.object(app.MainWindow, "windowHandle", return_value=handle):
                QTest.mousePress(self.window.settings, Qt.LeftButton, pos=QPoint(400, height))
            self.assertEqual(handle.startSystemMove.call_count, moved)
        self.window.sheets.clear()

    def test_memory_is_tidied_on_the_main_thread_and_not_in_full_while_busy(self):
        for undo in (gc.enable, gc.unfreeze):
            self.addCleanup(undo)
        timer = app._tidy_memory(self.window)
        self.assertFalse(gc.isenabled(), "or a worker thread could delete a widget")
        for busy, full in ((False, 1), (True, 0)):
            self.window.polling = busy
            with patch.object(app.gc, "collect") as collect:
                for _ in range(60):
                    timer.timeout.emit()
            self.assertEqual((collect.call_count, collect.call_args_list.count(((2,),))), (60, full))
        self.window.polling = False

    def test_licences_are_read_from_a_packaged_build(self):
        shown = []
        with patch.object(app.dialogs, "Licences", side_effect=lambda window, notices: shown.append(notices) or Mock()):
            with patch.object(app, "asset", return_value=str(self.folder / "licences.txt")):
                self.window._licences()
                (self.folder / "licences.txt").write_text("Qt © The Qt Company", encoding="utf-8")
                self.window._licences()
        self.assertIn("running from source", shown[0])
        self.assertEqual(shown[1], "Qt © The Qt Company")

    def test_the_licences_have_room_to_be_read(self):
        heights = []
        for size in (self.window.size(), self.window.minimumSize()):
            self.window.resize(size)
            sheet = app.dialogs.Licences(self.window, "Qt © The Qt Company\n" * 500)
            while_open(sheet, lambda: (heights.append(sheet.notices.height()), sheet.close_with()))
        self.assertGreater(min(heights), 300)

    def test_the_title_bar_matches_the_theme_on_windows(self):
        self.addCleanup(theme.apply, theme.MIDNIGHT)
        asked, windows = {}, Mock()
        windows.dwmapi.DwmSetWindowAttribute.side_effect = (
            lambda window, attribute, value, size: asked.update({attribute: f"{value._obj.value:06X}"}))
        with patch.object(app.sys, "platform", "win32"), patch.object(app.ctypes, "windll", windows, create=True):
            theme.apply(theme.DAYLIGHT)
        shown = theme.THEMES[theme.DAYLIGHT]
        backwards = lambda colour: colour[5:7] + colour[3:5] + colour[1:3]      # Windows puts blue first
        self.assertEqual(asked, {35: backwards(shown.sidebar), 36: backwards(shown.muted)})

    def test_the_apps_icons_are_included(self):
        for name in ("pint-live.png", "pint-live.ico", "pint-live.icns"):
            self.assertTrue(Path(app.asset(name)).is_file(), name)


if __name__ == "__main__":
    unittest.main()
