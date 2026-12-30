"""AV comparison from the normal Open and Compare actions."""

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from pint_live.av.differences import CONFIG, GAP, MEMBERS, OBSERVED
from pint_live.compare import compare_polls
from pint_live.saved_poll import save_poll
from pint_live.ui import theme
from pint_live.ui.av_compare import AVComparison
from scripts.av_compare_example import write
from scripts.multicast_example import sample
from tests.qt import WindowCase, qt, text_of


class AVCompareFlow(WindowCase):
    def setUp(self):
        super().setUp()
        write(self.folder)
        self.page = self.window.comparison

    def opened(self, name, other):
        self.choose_file(self.folder / name)
        self.window.results.open_button.click()
        self.choose_file(self.folder / other)
        self.window.results.compare_button.click()
        qt.processEvents()
        self.assertIs(self.window._stack.currentWidget(), self.page)
        self.assertTrue(self.page.av_button.isVisible())
        form = AVComparison(self.window, self.page._comparison)
        self.addCleanup(form.close)
        form.show()
        qt.processEvents()
        return form

    def test_reverse_order_time_and_scope_keyboard_and_both_themes(self):
        self.window.resize(1000, 560)
        self.addCleanup(theme.apply, theme.MIDNIGHT)
        for mode in (theme.DAYLIGHT, theme.MIDNIGHT):
            theme.apply(mode)
            form = self.opened("before.json", "after.json")
            self.assertTrue(form.rect().contains(form.panel.geometry()))
            self.assertIn("VLANs 20, 30", " ".join(text_of(form)))
            self.assertEqual(form.tabs.value, CONFIG)
            form.tabs._buttons[OBSERVED].click()
            form.table.setFocus()
            QTest.keyClick(form.table, Qt.Key_Down)
            qt.processEvents()
            self.assertIn("IGMP snooping", text_of(form.details))
            self.assertIn("Disabled", text_of(form.details))
            self.assertIn("Enabled", text_of(form.details))
            self.assertIn("Next check", text_of(form.details))
            stamp = self.page._comparison.before.switches[1].polled_at.isoformat(sep=" ", timespec="seconds")
            self.assertIn(stamp, " ".join(text_of(form.details)))
            form.tabs._buttons[GAP].click()
            self.assertIn("refused", " ".join(text_of(form.details)))
            form.close()
        self.assertFalse(self.logins)

    def test_only_transient_membership_and_an_empty_configuration_list(self):
        form = self.opened("members-after.json", "members-before.json")
        self.assertEqual(form.tabs.value, MEMBERS)
        self.assertIn("Gi1/0/9", " ".join(text_of(form.details)))
        form.tabs._buttons[CONFIG].click()
        self.assertTrue(form.empty.isVisible())
        self.assertFalse(form.details.isVisible())
        form.tabs._buttons[MEMBERS].click()
        self.assertTrue(form.details.isVisible())

    def test_ordinary_and_av_coverage_then_an_ordinary_comparison(self):
        ordinary = sample("ordinary")
        save_poll(ordinary, self.folder / "ordinary.json")
        form = self.opened("after.json", "ordinary.json")
        self.assertEqual(form.tabs.value, GAP)
        self.assertIn("ordinary poll", " ".join(text_of(form.details)))
        form.close()
        self.page.show_comparison(compare_polls(ordinary, ordinary))
        self.assertFalse(self.page.av_button.isVisible())
