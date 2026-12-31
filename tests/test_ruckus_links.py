"""Links around Ruckus switches: FastIron's default LLDP fields, and CDP it passes on. Synthetic data."""

from copy import deepcopy
import unittest

from pint_live.av.topology import topology
from pint_live.fibre_report import _peers
from pint_live.models import InterfaceEntry, LagEntry, NeighborEntry, ParsedSwitchData, Poll, UnpolledSwitch
from pint_live.parsers.ruckus import _parse_neighbors
from pint_live.switch_map import build_map
from pint_live.vlan_trace import Point, trace


def switch(number, *ports):
    return ParsedSwitchData(f"192.0.2.{number}", f"ICX-{number}", interfaces=[
        InterfaceEntry(port, "Up", "Forward", "Full", "10G", tag="Yes", pvid="N/A") for port in ports])


def advert(local, peer, port, capabilities="bridge, router", enabled="bridge, router", kind="MAC address"):
    """The layout FastIron prints when its port ID is left at the default."""
    return f"""Local port: {local}
  Neighbor: 0200.0000.00{peer:02d}, TTL 101 seconds
    + Chassis ID (MAC address): 0200.0000.00{peer:02d}
    + Port ID ({kind}): {"0200.0000.0a01" if kind == "MAC address" else "7"}
    + Time to live: 120 seconds
    + System name         : "ICX-{peer}"
    + Port description    : "{port}"
    + System capabilities : {capabilities}
      Enabled capabilities: {enabled}
    + Management address (IPv4): 192.0.2.{peer}
"""


class RuckusLinkTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b = switch(1, "1/1/1", "1/2/1"), switch(2, "1/1/1", "1/2/3")
        self.poll = Poll([self.a, self.b], [], "2.2.1")

    def hear(self, listener, *args, **kwargs):
        _parse_neighbors(advert(*args, **kwargs), "LLDP", listener)

    def link(self):
        link, = build_map(self.poll).links
        return link

    def test_default_lldp_draws_the_link_from_both_ends(self):
        self.hear(self.a, "1/2/1", 2, "10GigabitEthernet1/2/3")
        self.assertEqual(self.link().status, "One-sided")
        self.hear(self.b, "1/2/3", 1, "10GigabitEthernet1/2/1")
        link = self.link()
        self.assertEqual((link.status, link.local.port, link.remote.port, link.drawable),
                         ("Reciprocal", "1/2/1", "1/2/3", True))
        ends = {(e.switch.host, e.port): e for e in topology(self.poll.switches)}
        self.assertEqual(ends["192.0.2.1", "1/2/1"].peers, {ends["192.0.2.2", "1/2/3"]})
        # The saved evidence still says how the port was named.
        self.assertEqual(self.a.neighbors[0].issue, "Unverified port description")

    def test_a_description_needs_a_real_port_on_the_polled_switch(self):
        for text in ("10GigabitEthernet1/2/9", "To core 1/2/3", "GigabitEthernet"):
            with self.subTest(text=text):
                self.a.neighbors.clear()
                self.hear(self.a, "1/2/1", 2, text)
                link = self.link()
                self.assertFalse(link.drawable)
                self.assertEqual(link.status, "Unverified port description")
                self.assertFalse(any(e.peers for e in topology(self.poll.switches)))

    def test_a_description_without_a_port_id_still_proves_nothing(self):
        text = advert("1/2/1", 2, "10GigabitEthernet1/2/3")
        _parse_neighbors("\n".join(l for l in text.splitlines() if "Port ID" not in l), "LLDP", self.a)
        self.assertEqual(self.a.neighbors[0].port_source, "Port description")
        self.assertFalse(self.link().drawable)

    def test_a_switch_that_names_no_port_is_still_an_uplink(self):
        self.hear(self.a, "1/2/1", 9, "", kind="MAC address")     # Not in this poll.
        ends = {e.port: e for e in topology([self.a])}
        self.assertTrue(ends["1/2/1"].bridge)
        self.assertEqual(ends["1/2/1"].role, "LLDP, trunk/tagged")

    def test_only_enabled_capabilities_make_a_bridge(self):
        self.hear(self.a, "1/1/1", 9, "", "bridge, wlan access point, router, station only", "station only")
        self.assertEqual(self.a.neighbors[0].capabilities, "station only")
        self.assertFalse(topology([self.a])[0].bridge)
        self.a.neighbors.clear()
        self.hear(self.a, "1/1/1", 9, "", "bridge", "")
        self.assertEqual(self.a.neighbors[0].capabilities, "")

    def test_a_phone_that_bridges_is_not_an_uplink(self):
        self.hear(self.a, "1/1/1", 9, "", "bridge, telephone", "bridge, telephone")
        self.a.neighbors[0].med_device = "Endpoint Class III"
        self.assertFalse(topology([self.a])[0].bridge)

    def test_a_report_without_a_port_is_not_a_rival_when_it_names_the_same_switch(self):
        self.hear(self.a, "1/2/1", 2, "10GigabitEthernet1/2/3")
        # Cisco records FastIron's default port ID as it was sent.
        vague = NeighborEntry("LLDP", "1/2/3", "ICX-1", "192.0.2.1", "0200.0000.0a01", port_source="Port ID")
        self.b.neighbors = [vague]
        placed = [l for l in build_map(self.poll).links if l.drawable]
        self.assertEqual([(l.status, l.shared) for l in placed], [("One-sided", False)])
        self.assertTrue(topology(self.poll.switches)[1].peers)

        rival = deepcopy(vague)
        rival.device_id, rival.management_ip = "Somebody else", "192.0.2.77"
        self.b.neighbors.append(rival)
        placed = [l for l in build_map(self.poll).links if l.drawable]
        self.assertEqual([l.shared for l in placed], [True])
        self.assertFalse(any(e.peers for e in topology(self.poll.switches)))


class CdpAcrossRuckusTests(unittest.TestCase):
    """Two Ciscos either side of a Ruckus, which passes CDP on but keeps LLDP to itself."""

    def setUp(self):
        def cisco(number, name):
            return ParsedSwitchData(f"192.0.2.{number}", name, interfaces=[
                InterfaceEntry(port, "Connected", "Connected", "Full", "1G", "Yes", "", untagged_vlan="1",
                               tagged_vlans="1, 20") for port in ("Gi1/0/1", "Gi1/0/2", "Gi1/0/24")])

        self.stage, self.hall = cisco(11, "STAGE"), cisco(12, "HALL")
        self.middle = switch(1, "1/1/1", "1/1/2", "1/1/3")
        for entry in self.middle.interfaces:
            entry.untagged_vlan, entry.tagged_vlans, entry.pvid = "1", "20", "1"
        for near, far in ((self.stage, self.hall), (self.hall, self.stage)):
            near.neighbors.append(NeighborEntry("CDP", "Gi1/0/24", far.hostname, far.host, "Gi1/0/24"))
        self.poll = Poll([self.stage, self.middle, self.hall])

    def lldp(self, a, port, b, far):
        for near, local, other, remote in ((a, port, b, far), (b, far, a, port)):
            near.neighbors.append(NeighborEntry("LLDP", local, other.hostname, other.host, remote))

    def links(self):
        return {(l.source.short, l.target.short if l.target else ""): l for l in build_map(self.poll).links}

    def peers(self):
        return {(e.switch.hostname, p.switch.hostname) for e in topology(self.poll.switches) for p in e.peers}

    def route(self):
        graph = build_map(self.poll)
        nodes = {n.short: n for n in graph.switches}
        return trace(graph, Point(nodes["STAGE"], "Gi1/0/2"), Point(nodes["HALL"], "Gi1/0/2"), "20")

    def test_cdp_alone_is_drawn_with_a_warning_and_never_verified(self):
        link = self.links()["STAGE", "HALL"]
        self.assertEqual((link.status, link.drawable), ("CDP only · direct link unverified", True))
        self.assertFalse(self.peers() or _peers(build_map(self.poll)))
        # Both ports still lead to a switch.
        self.assertEqual([e.port for e in topology(self.poll.switches) if e.bridge], ["Gi1/0/24", "Gi1/0/24"])
        path, = self.route().paths
        self.assertIn("No verified inter-switch hop. Map gap · CDP only", path.summary)

    def test_cdp_still_counts_when_no_ruckus_was_polled(self):
        self.poll.switches.remove(self.middle)
        self.assertEqual(self.links()["STAGE", "HALL"].status, "Reciprocal")
        self.assertEqual(self.peers(), {("STAGE", "HALL"), ("HALL", "STAGE")})

    def test_lldp_puts_the_ruckus_on_the_cable(self):
        self.lldp(self.stage, "Gi1/0/24", self.middle, "1/1/1")
        self.lldp(self.hall, "Gi1/0/24", self.middle, "1/1/2")
        for switches in (self.poll.switches, self.poll.switches[::-1]):
            self.poll.switches = switches
            links = build_map(self.poll).links
            self.assertEqual([l.status for l in links], ["Reciprocal", "Reciprocal", "Seen through another switch"])
            self.assertEqual([l.drawable for l in links], [True, True, False])
            self.assertEqual(len(links[2].reports), 2)
            self.assertEqual(self.peers(), {("STAGE", "ICX-1"), ("ICX-1", "STAGE"), ("HALL", "ICX-1"), ("ICX-1", "HALL")})
            self.assertEqual(len(_peers(build_map(self.poll))), 4)
        result = self.route()
        path, = result.paths
        self.assertTrue(path.reached)
        self.assertFalse(result.gaps)
        self.assertEqual([s.label for s in path.steps], ["Start", "Hop 1", "Hop 2", "End"])
        self.assertIn("Last verified hop 2 to HALL / Gi1/0/24", path.summary)

    def test_lldp_at_one_end_is_enough(self):
        self.middle.neighbors.append(NeighborEntry("LLDP", "1/1/1", "STAGE", self.stage.host, "Gi1/0/24"))
        links = self.links()
        self.assertEqual(links["STAGE", "HALL"].status, "Seen through another switch")
        self.assertEqual((links["ICX-1", "STAGE"].status, links["ICX-1", "STAGE"].shared), ("One-sided", False))

    def test_a_cisco_beyond_the_ruckus_need_not_be_polled(self):
        self.lldp(self.stage, "Gi1/0/24", self.middle, "1/1/1")
        self.poll.switches.remove(self.hall)
        for unpolled in ([], [UnpolledSwitch(self.hall.host, "Timed out")]):
            self.poll.unpolled = unpolled
            links = {l.status: l for l in build_map(self.poll).links}
            self.assertEqual(set(links), {"Reciprocal", "Seen through another switch"})
            self.assertFalse(links["Seen through another switch"].drawable)
            self.assertEqual(len(self.peers()), 2)

    def test_lldp_confirms_a_cable_between_the_ciscos(self):
        for one_way in (True, False):
            self.stage.neighbors.append(NeighborEntry("LLDP", "Gi1/0/24", "HALL", self.hall.host,
                                                      "cc4e.24ab.cde0" if one_way else "Gi1/0/24",
                                                      port_source="Port ID"))
            links = [l for l in build_map(self.poll).links if l.drawable]
            self.assertEqual([(l.status, l.shared) for l in links], [("Reciprocal", False)])
            self.assertEqual(self.peers(), {("STAGE", "HALL"), ("HALL", "STAGE")})

    def test_lldp_on_one_member_vouches_for_the_bundle(self):
        for device in (self.stage, self.hall):
            device.lags = [LagEntry("1", interface="Po1", members=["Gi1/0/1", "Gi1/0/2"], link="Up")]
            far = self.hall if device is self.stage else self.stage
            device.neighbors = [NeighborEntry("CDP", "Gi1/0/2", far.hostname, far.host, "Gi1/0/2")]
        self.assertEqual(self.links()["STAGE", "HALL"].status, "CDP only · direct link unverified")
        self.lldp(self.stage, "Gi1/0/1", self.hall, "Gi1/0/1")
        link, = build_map(self.poll).links
        self.assertEqual((link.status, link.local.port, len(link.reports)), ("Reciprocal", "Po1", 4))

    def test_another_switch_named_by_lldp_is_still_a_conflict(self):
        booth = ParsedSwitchData("192.0.2.13", "BOOTH", interfaces=[InterfaceEntry("A1", "Up", "", "", "", "Yes", "1")])
        self.lldp(self.stage, "Gi1/0/24", booth, "A1")      # Not known to pass CDP on.
        self.poll.switches.append(booth)
        self.assertTrue(self.links()["STAGE", "BOOTH"].shared)
        self.assertFalse(self.peers())


if __name__ == "__main__":
    unittest.main()
