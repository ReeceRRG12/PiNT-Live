import unittest


class DataChecks(unittest.TestCase):
    def test_hidden_sheet_uses_the_window_size(self):
        from tests.qt import qt
        from PySide6.QtWidgets import QWidget
        from pint_live.ui.widgets import Sheet
        window = QWidget()
        window.resize(1000, 560)
        form = Sheet(window)
        self.assertEqual(form.size(), window.size())
