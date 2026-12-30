"""Only poll evidence may generate a map line."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pint_live.models import NeighborEntry, Poll
from pint_live.saved_poll import load_poll, save_poll
from pint_live.switch_map import build_map
from scripts.av_example import sample as av_sample
from scripts.map_example import sample


class SwitchMapTests(unittest.TestCase):
    def test_same_ordinary_map_before_and_after_save_without_network(self):
        def snapshot(poll):
            graph = build_map(poll)
            self.assertEqual([s.unknown for s in graph.switches], [False, False, False, True])
            self.assertEqual(len(graph.links), 3)
            self.assertTrue(all(link.drawable for link in graph.links))
            return {(l.source.short, l.local.port, l.target.short, l.remote.port, l.status, len(l.reports))
                    for l in graph.links}

        expected = {
            ("Core", "lg6", "Stage", "Po2", "Reciprocal", 5),
            ("Core", "1/1/22", "Stage", "Gi1/0/3", "Reciprocal", 2),
            ("Stage", "Gi1/0/4", "Booth", "A1", "One-sided", 1),
        }
        with tempfile.TemporaryDirectory() as folder, patch("socket.socket", side_effect=AssertionError), \
                patch("socket.getaddrinfo", side_effect=AssertionError):
            poll = sample()
            self.assertEqual(snapshot(poll), expected)
            reopened = load_poll(save_poll(poll, Path(folder) / "ordinary.json"))
            self.assertEqual(snapshot(reopened), expected)

    def test_empty_isolated_and_failed_switches(self):
        self.assertEqual(build_map(Poll([])).switches, [])
        graph = build_map(Poll([], sample().unpolled))
        self.assertTrue(graph.switches[0].unknown)
        self.assertFalse(graph.links)
        poll = sample()
        for switch in poll.switches:
            switch.neighbors.clear()
        self.assertEqual(len(build_map(poll).switches), 4)
        self.assertFalse(build_map(poll).links)
        poll.switches[0].neighbors = [NeighborEntry("LLDP", "1/1/22", "Spare", "192.0.2.4", "2")]
        link, = build_map(poll).links
        self.assertTrue(link.drawable)
        self.assertTrue(link.target.unknown)
        self.assertIsNone(link.remote)
        self.assertIn("unknown", link.status)

    def test_different_members_cannot_confirm_each_other(self):
        poll = sample()
        core, stage, _ = poll.switches
        core.neighbors = [core.neighbors[0]]
        stage.neighbors = [stage.neighbors[1]]
        link, = build_map(poll).links
        self.assertEqual(link.status, "One-sided")
        core.neighbors.append(sample().switches[0].neighbors[1])
        link, = build_map(poll).links
        self.assertEqual(link.status, "Partly reciprocal")
        core.neighbors *= 2
        link, = build_map(poll).links
        self.assertEqual(len(link.reports), 3)

    def test_duplicate_names_and_conflicting_addresses_are_never_guessed(self):
        poll = sample()
        core, stage, booth = poll.switches
        stage.neighbors.clear()
        stage.hostname = "stage.north.example"
        booth.hostname = "stage.south.example"
        for device, address, status in (
            ("Stage", "", "Ambiguous peer"), ("Stage", stage.host, "One-sided"),
            ("stage.north.example", booth.host, "Conflicting identity"),
            ("stage.west.example", "", "Missing peer"), ("Core", "", "Self report"),
            ("", "", "Missing peer"), ("Stage", "192.0.2.99", "Conflicting identity"),
        ):
            with self.subTest(device=device, address=address):
                core.neighbors = [NeighborEntry("LLDP", "1/1/20", device, address, "Gi1/0/1")]
                link, = build_map(poll).links
                self.assertEqual(link.status, status)
                self.assertEqual(link.drawable, status == "One-sided")
        stage.hostname = booth.hostname = "Stage"
        booth.host = stage.host
        core.neighbors[0].management_ip = stage.host
        self.assertEqual(build_map(poll).links[0].status, "Ambiguous peer")

    def test_ambiguous_and_missing_ports_remain_unresolved(self):
        poll = sample()
        core, stage, booth = poll.switches
        stage.neighbors.clear()
        booth.interfaces[1].port = "a1"
        for local, remote, status in (("1/1/22", "A1", "Ambiguous port"),
                                      ("1/1/22", "", "Unknown port"), ("", "A1", "Ambiguous port")):
            core.neighbors = [NeighborEntry("LLDP", local, "Booth", booth.host, remote)]
            link, = build_map(poll).links
            self.assertFalse(link.drawable)
            self.assertEqual(link.status, status)

    def test_av_bundle_stays_one_link_without_an_invented_second_pair(self):
        graph = build_map(av_sample())
        bundle, = [l for l in graph.links if l.local and l.local.port == "Po2"]
        self.assertEqual(bundle.remote.port, "lg6")
        self.assertFalse(any("1/0/2" in n.local_port or "1/0/2" in n.remote_port for _, n in bundle.reports))

    def test_unknown_address_cannot_pick_one_of_two_identical_names(self):
        poll = sample()
        core, stage, booth = poll.switches
        stage.neighbors.clear()
        booth.host, booth.hostname = "other.test", stage.hostname
        core.neighbors = [NeighborEntry("LLDP", "1/1/22", "Stage", "192.0.2.70", "A1")]
        link, = build_map(poll).links
        self.assertEqual(link.status, "Ambiguous peer")
        self.assertIsNone(link.target)
        core.neighbors[0].management_ip = stage.host
        core.neighbors[0].remote_port = "Gi1/0/3"
        link, = build_map(poll).links
        self.assertIn(stage.host, link.caption)

    def test_shared_incoming_reports_do_not_mask_reciprocal_pair(self):
        poll = sample()
        core, stage, booth = poll.switches
        booth.neighbors = [NeighborEntry("LLDP", "A2", "Core", core.host, "1/1/22")]
        links = build_map(poll).links
        self.assertEqual(sum(l.status == "Reciprocal" for l in links), 2)
        other, = [l for l in links if l.source.record is booth]
        self.assertIn("Shared", other.status)

    def test_fastiron_short_ports_and_dotted_chassis_ids(self):
        poll = sample()
        core, stage, booth = poll.switches
        stage.neighbors.clear()
        stage.interfaces[2].port = "2/9"
        booth.hostname = "0200"
        core.neighbors = [
            NeighborEntry("CDP/FDP", "1/1/22", "Stage", "", "Eth 2/9"),
            NeighborEntry("LLDP", "1/1/21", "0200.0000.0001", "", "A1"),
        ]
        stage.neighbors = [NeighborEntry("LLDP", "2/9", "Core", "", "Ethernet 1/1/22")]
        pair, unresolved = build_map(poll).links
        # The short port aliases match, but only LLDP supports adjacency.
        self.assertEqual(pair.status, "One-sided")
        self.assertEqual(len(pair.reports), 2)
        self.assertEqual(unresolved.status, "Missing peer")
        self.assertFalse(unresolved.drawable)
