"""Check the example files independently of the comparison logic."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pint_live.saved_poll import load_poll
from scripts.av_compare_example import samples, write
from scripts.av_example import CORE, STAGE


class ComparisonExampleTests(unittest.TestCase):
    def test_saved_pairs_have_reproducible_times_and_no_raw_output(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            write(root)
            names = ["before", "after", "members-before", "members-after"]
            self.assertEqual({p.stem for p in root.iterdir()}, set(names))
            start = datetime(2026, 12, 30, 9, tzinfo=timezone.utc)
            for index, name in enumerate(names):
                path = root / f"{name}.json"
                poll = load_poll(path)
                self.assertEqual(poll.av_vlans, ["20", "30"])
                self.assertNotIn("synthetic-config-marker", path.read_text(encoding="utf-8"))
                for seconds, switch in enumerate(poll.switches):
                    self.assertFalse(switch.raw_outputs)
                    self.assertEqual(switch.polled_at, start + timedelta(minutes=15 * index, seconds=seconds))

    def test_av_replays_and_single_member_change(self):
        polls = samples()
        before, after = [{s.host: s.av for s in polls[key].switches} for key in ("before", "after")]
        self.assertEqual(before[STAGE].igmp["30"].active, "None")
        self.assertEqual(after[STAGE].igmp["30"].active, "192.0.2.2")
        self.assertEqual(before[CORE].igmp["20"].observed, "Disabled")
        self.assertEqual(after[CORE].igmp["20"].observed, "Enabled")
        self.assertNotEqual(before[STAGE].qos, after[STAGE].qos)

        earlier, later = polls["members-before"], polls["members-after"]
        hall = next(s for s in earlier.switches if s.hostname == "Hall")
        self.assertEqual(hall.av.igmp["20"].groups, ["239.20.0.1 (Gi1/0/8, Gi1/0/9)"])
        hall.av.igmp["20"].groups = ["239.20.0.1 (Gi1/0/8)"]
        for switch in earlier.switches:
            switch.polled_at += timedelta(minutes=15)
        self.assertEqual(earlier, later)
