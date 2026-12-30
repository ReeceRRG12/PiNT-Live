"""Keep the offline multicast examples reproducible through Open poll."""

import tempfile
import unittest
from pathlib import Path

from pint_live.saved_poll import load_poll
from pint_live.switch_map import build_map
from scripts.multicast_example import CASES, sample, write


class MulticastExampleTests(unittest.TestCase):
    def test_round_trip_keeps_per_switch_times_and_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            write(Path(folder))
            for case in CASES:
                with self.subTest(case=case):
                    self.assertEqual(load_poll(Path(folder) / f"{case}.json"), sample(case))

    def test_two_downstream_ports_share_one_bundle(self):
        poll = sample()
        stage, core, hall = poll.switches
        self.assertIn("groups refused", stage.av.gaps[0])
        self.assertEqual(core.av.igmp["20"].groups, ["239.20.0.1 (Po7)"] * 2)
        self.assertEqual(core.av.igmp["20"].observed_routers, "Gi1/0/1")
        self.assertEqual(hall.av.igmp["20"].observed_routers, "Po7")
        self.assertEqual(hall.av.igmp["20"].groups, ["239.20.0.1 (Gi1/0/8, Gi1/0/9)"])
        self.assertEqual(core.av.igmp["30"].groups, ["None"])
        self.assertEqual(hall.av.igmp["30"].groups, ["(192.0.2.7, 239.20.0.1) on Gi1/0/10"])
        self.assertEqual({v.vlan_id: set(v.untagged_ports) for v in hall.vlans if v.untagged_ports},
                         {"20": {"Gi1/0/8", "Gi1/0/9"}, "30": {"Gi1/0/10"}})
        bundle, = [link for link in build_map(poll).links if link.local and link.local.port == "Po7"]
        self.assertEqual(bundle.status, "Reciprocal")
        self.assertEqual((bundle.source.short, bundle.target.short, bundle.remote.port), ("Core", "Hall", "Po7"))

    def test_ordinary_and_partial_legacy_polls_preserve_missing_readings(self):
        ordinary = sample("ordinary")
        self.assertFalse(ordinary.av_vlans)
        self.assertFalse(any(s.av.igmp for s in ordinary.switches))
        legacy = sample("legacy")
        stage, = legacy.switches
        self.assertEqual(legacy.app_version, "1.8.0")
        self.assertIn("30", legacy.av_vlans)
        self.assertNotIn("30", stage.av.igmp)
        self.assertEqual(stage.av.igmp["20"].groups,
                         ["239.20.0.1 (ports unknown)", "unresolved entry on Gi1/0/1"])
