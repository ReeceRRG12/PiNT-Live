from tests.qt import WindowCase


class FlowChecks(WindowCase):
    def test_opening_editor_cancels_close_after_export(self):
        from tests.qt import parsed, QTimer
        self.polled(parsed())
        window = self.window
        window.exporting = window.space.results
        self.assertFalse(window.close())
        def finish():
            window._on_exported(self.folder / "out.xlsx", "")
            if window.sheets:
                window.sheets[-1].close_with()
        QTimer.singleShot(0, finish)
        window.switches.edit(window.space.switches[0])
        self.assertTrue(window.isVisible())
