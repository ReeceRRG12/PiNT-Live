from tests.qt import WindowCase


class FlowChecks(WindowCase):
    def test_open_report_stays_readable_after_resize(self):
        from tests.qt import while_open, qt
        from pint_live.ui.av import AvFindings
        from pint_live.av.report import analyse
        from scripts.av_example import sample
        self.window.resize(1440, 900)
        poll = sample()
        form = AvFindings(self.window, poll, analyse(poll).findings)
        def shrink():
            self.window.resize(1000, 560)
            qt.processEvents()
            form.close_with(self.window.rect().contains(form.panel.geometry()))
        self.assertTrue(while_open(form, shrink))
