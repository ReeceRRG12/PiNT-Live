from unittest.mock import patch

from tests.qt import WindowCase


class FlowChecks(WindowCase):
    def test_coordinator_and_export_failure_leave_no_stuck_controls(self):
        import threading
        from tests.qt import parsed
        self.polled(parsed())
        self.choose_file(self.folder / "site.xlsx")
        with patch.object(threading.Thread, "start", side_effect=RuntimeError("no thread")):
            self.window.export(False)
            self.assertIsNone(self.window.exporting)
            self.window.wait_for_export()
            self.window.space.remove(self.window.space.switches)
            self.start_poll("one")
            self.assertFalse(self.window.polling)
            self.assertTrue(self.window.switches.open_button.isEnabled())
            self.assertEqual(len(self.window.space.failed), 1)

    def test_first_worker_failure_runs_in_the_coordinator(self):
        import threading
        from tests.qt import MadeUpSwitch

        self.network["one"] = MadeUpSwitch("one")
        original = threading.Thread.start

        def start(worker):
            if worker.name == "pint-poll-1":
                raise RuntimeError("no thread")
            original(worker)

        with patch.object(threading.Thread, "start", start):
            self.start_poll("one")
            self.finish_poll()
        self.assertEqual([s.host for s in self.window.space.results], ["one"])

    def test_second_worker_failure_keeps_first_worker_results(self):
        import threading
        from tests.qt import MadeUpSwitch
        self.window.space.at_once = 2
        self.network = {h: MadeUpSwitch(h) for h in ("a", "b")}
        original = threading.Thread.start
        def start(worker):
            if worker.name == "pint-poll-2":
                raise RuntimeError("no thread")
            original(worker)
        with patch.object(threading.Thread, "start", start):
            self.start_poll("a", "b")
            self.finish_poll()
        self.assertEqual([s.host for s in self.window.space.results], ["a", "b"])
