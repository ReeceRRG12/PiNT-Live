from unittest.mock import patch

from tests.qt import WindowCase


class FlowChecks(WindowCase):
    def test_new_scoped_poll_clears_the_other_rows_previous_status(self):
        from scripts.av_example import STAGE, stage, Replay
        from pint_live.ui.av import AvScope
        from tests.qt import rows
        self.network = {STAGE: Replay(stage(True)), "other": ConnectionError("Old failed login")}
        self.start_poll(STAGE, "other")
        self.finish_poll()
        page = self.window.switches
        page.table.select(self.window.space.switches[0])
        with patch.object(AvScope, "run", return_value=(("20",), ("20",))):
            self.window.poll(av=True)
            self.finish_poll()
        self.assertEqual(rows(page.table)[1][-1], "Ready")
