import unittest
from pathlib import Path


class DataChecks(unittest.TestCase):
    def test_port_case_without_trunks(self):
        from pint_live.parsers.hp_aruba import parse
        from pint_live.collectors.hp_aruba import RawSwitchData
        data = parse(RawSwitchData("lab", interfaces_output="A1 1000T | No Yes Up 1000FDx",
                                   mac_table_output="00aabb-001122 a1 10"))
        self.assertEqual(data.mac_table[0].port, "A1")

    def test_reopened_module_port_does_not_look_like_a_mac_move(self):
        from datetime import datetime
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from pint_live.models import InterfaceEntry, MacEntry, ParsedSwitchData, Poll
        from pint_live.saved_poll import load_poll, save_poll
        from pint_live.compare import compare_polls

        def poll(port):
            interface = InterfaceEntry("A1", "Up", "", "", "", "", "")
            entry = MacEntry("0200.0000.0042", port, "20", "")
            return Poll([ParsedSwitchData("lab", interfaces=[interface], mac_table=[entry], polled_at=datetime.now())])

        with TemporaryDirectory() as folder:
            old = poll("a1")
            old.app_version = "1.2.0"
            loaded = load_poll(save_poll(old, Path(folder) / "before.json"))
            self.assertEqual(loaded.switches[0].mac_table[0].port, "A1")
            self.assertFalse(compare_polls(loaded, poll("A1")).switches[0].mac_only)
