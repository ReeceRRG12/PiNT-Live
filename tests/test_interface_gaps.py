import unittest


class DataChecks(unittest.TestCase):
    def test_truncated_port_row_does_not_report_a_removed_port(self):
        from scripts.av_example import STAGE, BOOTH, CORE, sample, stage, booth, core
        from pint_live.compare import compare_polls
        for host, data, cut in ((STAGE, stage(True), "Gi1/0/2 connected trunk"),
                                (BOOTH, booth(True), "2 1000T |"), (CORE, core(True), "1/1/21 Up Forward")):
            with self.subTest(host=host):
                command = "show interfaces status" if host == STAGE else "show interfaces brief"
                before = sample(replies={host:data}, selected=[host])
                lines = data[command].splitlines()
                data[command] = "\n".join([line for line in lines if not line.lstrip().startswith(cut.split()[0] + " ")] + [cut])
                after = sample(replies={host:data}, selected=[host])
                warnings = after.switches[0].warnings
                self.assertTrue(any(w.startswith(command) for w in warnings))
                self.assertFalse(any(c.kind == "Port" for row in compare_polls(before, after).switches[0].changed
                                     for c in row.changes))
