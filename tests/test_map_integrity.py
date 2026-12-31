"""Cross-view checks using only the synthetic optical poll and neighbour tables."""

from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from pint_live.av import cisco_ios, hp_aruba
from pint_live.av.topology import port_key, topology
from pint_live.fibre_report import fibre_rows
from pint_live.models import NeighborEntry, Poll
from pint_live.parsers.ruckus import _parse_neighbors
from pint_live.saved_poll import load_poll, save_poll
from pint_live.suspect import assess_ports
from pint_live.switch_map import build_map
from scripts.fibre_example import sample


def _roundtrip(poll):
    with tempfile.TemporaryDirectory() as folder:
        return load_poll(save_poll(poll, Path(folder) / "example.json"))


class MapIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.poll = sample()
        self.core, self.stage, self.rack = self.poll.switches
        self.core.neighbors = self.core.neighbors[:2]

    def _rename(self, port):
        self.core.interfaces[0].port = self.core.fibre.optics[0].port = port
        self.core.neighbors[0].local_port = self.stage.neighbors[0].remote_port = port

    def _first_unpaired(self):
        for poll in (self.poll, _roundtrip(self.poll)):
            first, second = fibre_rows(poll)[:2]
            self.assertIsNone(first.peer)
            self.assertIsNotNone(second.peer)
            self.assertEqual(first.direction(), "")
            if poll.app_version != "1.5.0":
                self.assertFalse(topology(poll.switches)[0].peers)
            self.assertEqual(sum(l.status == "Reciprocal" for l in build_map(poll).links), 1)

    def test_different_qualified_sites_do_not_share_a_short_alias(self):
        self.stage.host = "stage.north.example"
        self.core.neighbors[1].management_ip = self.stage.host
        ad = self.core.neighbors[0]
        ad.device_id, ad.management_ip = "stage.south.example", ""
        self._first_unpaired()
        self.assertIn("Conflicting identity", [l.status for l in build_map(self.poll).links])
        ad.device_id = "STAGE.NORTH.EXAMPLE."
        self.assertIsNotNone(fibre_rows(self.poll)[0].peer)

    def test_typed_fastiron_id_survives_different_description(self):
        self._rename("1/1/20")
        self.core.neighbors.pop(0)
        _parse_neighbors("""Local port: 1/1/20
  + Port ID (interface name): "Te1/1/3"
  + Port description: "Te1/1/1"
  + System name: "Stage" """, "LLDP", self.core)
        ad = _roundtrip(self.poll).switches[0].neighbors[-1]
        self.assertEqual((ad.remote_port, ad.port_id, ad.port_source, ad.port_description),
                         ("Te1/1/3", "Te1/1/3", "Port ID (interface name)", "Te1/1/1"))
        self._first_unpaired()

    def test_description_and_legacy_labels_cannot_prove_a_pair(self):
        self._rename("1/1/20")
        self.poll.app_version = "1.5.0"
        self._first_unpaired()
        self.assertIn("Unverified legacy port source", [l.status for l in build_map(self.poll).links])
        self.core.neighbors.pop(0)
        _parse_neighbors("""Local port: 1/1/20
  + Port description: "Te1/1/1"
  + System name: "Stage" """, "LLDP", self.core)
        self.assertTrue(self.core.neighbors[-1].issue)
        self._first_unpaired()

    def test_every_version_that_could_substitute_a_description_is_marked(self):
        self._rename("1/1/20")
        for version, status in (("0.9.0", True), ("0.9.4", True), ("1.0.0", True), ("1.5.0", True),
                                ("1.6.0", False), ("2.2.1", False), ("10.5.0", False)):
            with self.subTest(version=version):
                self.poll.app_version = version
                found = [l.status for l in build_map(self.poll).links]
                self.assertEqual("Unverified legacy port source" in found, status)

    def test_ios_truncated_claim_blocks_only_its_physical_socket(self):
        for cdp, partial in ((False, "Local Intf: Te1/1/1"), (True, "Device ID: Other\nInterface: Te1/1/1,")):
            with self.subTest(cdp=cdp):
                self.core.neighbors = self.core.neighbors[:2]
                self.assertFalse(cisco_ios._neighbours(self.core, partial, cdp))
                last = self.core.neighbors[-1]
                self.assertEqual(last.local_port, "Te1/1/1")
                self.assertEqual(last.protocol, "CDP" if cdp else "LLDP")
                self.assertTrue(last.issue)
                self._first_unpaired()

    def test_procurve_truncation_retains_the_competing_socket(self):
        self._rename("A1")
        self.core.neighbors.pop(0)
        hp_aruba._lldp(self.core, """LocalPort | ChassisId       PortId              PortDescr SysName
A1        | 020000-000001   Te1/1/1             Port      Stage
A1        | 020000-000002   Te1/1/5             Port      Rack...
""", {"a1": "A1"}, self.core.av)
        self.assertEqual(self.core.neighbors[-2].device_id, "Stage")
        self.assertEqual(self.core.neighbors[-1].local_port, "A1")
        self.assertTrue(self.core.neighbors[-1].issue)
        self.assertTrue(self.core.av.gaps)
        self._first_unpaired()

    def test_shared_reciprocal_claims_are_not_two_confirmed_cables(self):
        self.rack.interfaces = [deepcopy(self.stage.interfaces[0])]
        self.rack.neighbors = [deepcopy(self.stage.neighbors[0])]
        self.core.neighbors.append(NeighborEntry("CDP", "Te1/1/1", "Rack", self.rack.host, "Te1/1/1"))
        self._first_unpaired()
        self.assertEqual(sum(l.shared for l in build_map(self.poll).links), 2)

    def test_canonical_collision_is_also_ambiguous_in_av(self):
        entry = deepcopy(self.stage.interfaces[0])
        entry.port = "TenGigabitEthernet1/1/1"
        self.stage.interfaces.append(entry)
        self._first_unpaired()
        self.assertFalse(topology(self.poll.switches)[0].peers)

    def test_distinct_reports_share_a_line_but_retain_their_evidence(self):
        ad = self.core.neighbors[0]
        first, second = deepcopy(ad), deepcopy(ad)
        first.platform = "Platform A"
        second.capabilities = "Router"
        self.core.neighbors.extend([first, second, deepcopy(second)])
        links = build_map(_roundtrip(self.poll)).links
        self.assertEqual(len(links), 2)
        link, = [l for l in links if l.local.port == ad.local_port]
        self.assertEqual(len(link.reports), 4)
        self.assertEqual(link.status, "Reciprocal")

    def test_ethernet_aliases_use_the_target_inventory(self):
        self._rename("Et1/0/1")
        self.core.interfaces[0].speed = "100"
        previous = deepcopy(self.core)
        previous.interfaces[0].port = "Ethernet1/0/1"
        previous.interfaces[0].speed = "1G"
        self.stage.neighbors[0].remote_port = "Ethernet1/0/1"
        for vendor in ("", "Cisco IOS"):
            self.core.av.vendor = previous.av.vendor = vendor
            self.assertEqual(assess_ports(self.poll, Poll([previous]))[0].state, "Regression")
            self.assertIsNotNone(fibre_rows(self.poll)[0].peer)
        self.assertEqual(port_key("Ethernet 1/1/2", self.core), "et1/1/2")
        previous.interfaces.append(deepcopy(self.core.interfaces[0]))
        self.assertEqual(assess_ports(self.poll, Poll([previous]))[0].state, "Unknown")
        self.core.av.vendor = "Ruckus"
        self.assertEqual(port_key("Ethernet 1/1/2", self.core), "1/1/2")
