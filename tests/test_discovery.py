"""Discovery evidence from existing commands to saved polls, map and diagnostics."""

from copy import deepcopy
from pathlib import Path
import json
import tempfile
import unittest

from openpyxl import load_workbook

from pint_live.av import cisco_ios, hp_aruba
from pint_live.av.topology import topology
from pint_live.collectors import ruckus
from pint_live.compare import compare_polls
from pint_live.core.polling import collection_warnings
from pint_live.exporters.excel import export
from pint_live.fibre_report import fibre_rows
from pint_live.models import NeighborEntry, ParsedSwitchData, Poll
from pint_live.parsers.ruckus import parse
from pint_live.port_rows import port_rows
from pint_live.saved_poll import load_poll, save_poll
from pint_live.switch_map import build_map
from pint_live.vlan_trace import Point, trace
from scripts.av_example import Replay, core
from scripts.fibre_example import sample as optical
from scripts.map_example import sample as ordinary
from scripts.vlan_example import sample as vlan_poll
from tests.test_lldp_med import _CISCO, _FASTIRON


def phone():
    # A phone with a bridge and an ID which could otherwise match a real switch.
    return _FASTIRON.replace("1/1/4", "1/1/22").replace(
        "+ System capabilities", "+ System name: Stage\n    + Port ID (interface name): Gi1/0/3\n    + System capabilities",
    )


def fastiron(lldp, detail="No entries found."):
    return parse(ruckus.RawSwitchData("192.0.2.1", lldp_neighbors_output=lldp, cdp_neighbors_output=detail))


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def reopen(self, poll):
        return load_poll(save_poll(poll, self.folder / "poll.json"))

    def test_existing_commands_only_and_report_origin(self):
        replies = core(True)
        replies["show fdp neighbors detail"] = """Device ID: Stage
Interface: Eth 1/1/20
Port ID (outgoing port): GigabitEthernet1/0/1
Holdtime: 91 seconds"""
        connection = Replay(replies)
        device = parse(ruckus.collect(connection, "192.0.2.1"))
        self.assertEqual(connection.commands, [
            "show version", "show interfaces brief", "show mac-address", "show lag",
            "show lldp neighbors detail", "show fdp neighbors detail", "show running-config",
        ])
        other = ordinary().switches[1]
        other.neighbors.clear()
        link, = build_map(Poll([device, other])).links
        self.assertEqual([n.protocol for _, n in link.reports], ["LLDP", "CDP/FDP"])
        self.assertEqual(link.status, "One-sided")
        self.assertEqual(link.reports[1][1].port_source, "Port ID (outgoing port)")
        self.assertEqual([c for c in hp_aruba.COMMANDS if "lldp" in c], ["show lldp info remote-device"])
        self.assertEqual([c for c in cisco_ios.COMMANDS if "neighbors" in c],
                         ["show cdp neighbors detail", "show lldp neighbors detail"])

    def test_missing_fdp_reply_cannot_remove_a_neighbour_in_compare(self):
        before, after = ordinary().switches[0], ordinary().switches[0]
        before.neighbors = [NeighborEntry("CDP/FDP", "1/1/20", "Gallery", remote_port="Eth 2/9")]
        for reply in ("", "FDP is disabled", "% Invalid input", "--More--", "No entries found."):
            with self.subTest(reply=reply):
                parsed = fastiron("", reply)
                after.neighbors = parsed.neighbors
                after.warnings = parsed.warnings + collection_warnings({"show fdp neighbors detail": reply})
                comparison, = compare_polls(Poll([before]), Poll([after])).switches
                self.assertEqual(bool(comparison.changed), reply == "No entries found.")

    def test_saved_untrusted_protocols_and_fdp_cannot_establish_a_peer_or_fibre_pair(self):
        for protocol in ("CDP/FDP", "FDP", "EDP", "SONMP", "TDP", "LLDP-MED", "Unknown"):
            with self.subTest(protocol=protocol):
                poll = optical()
                for node in poll.switches[:2]:
                    node.neighbors[0].protocol = protocol
                poll = self.reopen(poll)
                reports = [l for l in build_map(poll).links if protocol == l.protocols]
                self.assertEqual(len(reports), 2)
                self.assertFalse(any(l.drawable for l in reports))
                end = topology(poll.switches)[0]
                self.assertFalse(end.peers or end.bridge)
                first, second = fibre_rows(poll)[:2]
                self.assertIsNone(first.peer)
                self.assertIsNotNone(second.peer)

    def test_fdp_cannot_supply_a_missing_reverse_or_confirm_another_bundle_member(self):
        poll = optical()
        a = poll.switches[0]
        first = deepcopy(a.neighbors[0])
        a.neighbors[0].protocol = "CDP/FDP"
        for ordered in (poll.switches, poll.switches[::-1]):
            link, = [l for l in build_map(Poll(ordered)).links if "FDP" in l.protocols]
            self.assertEqual((len(link.reports), link.status), (2, "One-sided"))
        self.assertIsNone(fibre_rows(poll)[0].peer)
        a.neighbors.extend((first, deepcopy(first)))
        self.assertIsNotNone(fibre_rows(poll)[0].peer)
        link, = [l for l in build_map(poll).links if "FDP" in l.protocols]
        self.assertEqual((len(link.reports), link.status), (3, "Reciprocal"))
        poll = ordinary()
        a, b = poll.switches[:2]
        a.neighbors[-1].remote_port = "Gi1/0/2"
        links = build_map(poll).links
        self.assertTrue(any(not l.drawable and l.protocols == "CDP/FDP" for l in links))
        self.assertTrue(any(l.shared and l.local.port == "lg6" for l in links))

    def test_fdp_only_path_cannot_carry_a_vlan_or_draw_to_an_unpolled_target(self):
        for case in ("consistent", "unreadable"):
            poll = vlan_poll(case)
            for device in poll.switches:
                for row in device.neighbors:
                    row.protocol = "CDP/FDP"
            graph = build_map(poll)
            self.assertFalse(any(link.drawable for link in graph.links))
            result = trace(graph, Point(graph.switches[0], "Gi1/0/1"),
                           Point(next(s for s in graph.switches if s.short == "Hall"), "Gi1/0/8"), "20")
            self.assertTrue(result.gaps)
            self.assertFalse(any(path.reached for path in result.paths))

    def test_med_is_scoped_to_one_peer_not_the_port_or_next_record(self):
        for separator in ("Neighbor: new", "Local port: 1/1/21", "Chassis ID: new\nNeighbor: new", ""):
            with self.subTest(separator=separator):
                a, b = fastiron(phone() + separator + "\nSystem name: Extreme-1\nPort ID: 2").neighbors
                self.assertEqual(a.med_power, "PD 5.3 W")
                self.assertEqual((b.protocol, b.device_id, b.med_advertisement), ("LLDP", "Extreme-1", ""))
        self.assertFalse(fastiron("Local port: 1/1/3\n+ MED capabilities: extendedPD\n"
                                  " MED device type: Endpoint Class III\n").neighbors)

    def test_cisco_med_in_av_only_no_inventory_from_the_med_section(self):
        data = ParsedSwitchData("192.0.2.2")
        detail = _CISCO.replace("Vlan ID", "System Name: phone\nEnabled Capabilities: B,T\nVlan ID")
        detail += "Local Intf: Gi1/0/7\nPort id: Te1/1/2\nSystem Name: Hall"
        ev = cisco_ios.parse(data, "", {"show lldp neighbors detail": detail})
        self.assertFalse(ev.gaps)
        a, b = data.neighbors
        self.assertEqual((a.protocol, a.med_device, a.med_power), ("LLDP", "Endpoint Class II", "PD 7.8 W"))
        self.assertIn("Voice VLAN 45", a.med_policy)
        self.assertEqual((b.local_port, b.med_advertisement), ("Gi1/0/7", ""))
        self.assertNotIn("DO-NOT-COPY", repr(data))

    def test_phone_identity_and_bridge_capability_never_create_a_switch_link(self):
        poll = ordinary()
        a, b = poll.switches[:2]
        b.neighbors.clear()
        a.neighbors = fastiron(phone()).neighbors
        for kind in ("Endpoint Class III", "Conflicting", "Unknown", ""):
            a.neighbors[0].med_device = kind
            link, = build_map(poll).links
            self.assertFalse(link.drawable)
            self.assertIsNone(link.target)
            end = next(e for e in topology(poll.switches) if e.port == "1/1/22")
            self.assertFalse(end.peers or end.bridge)
        a.neighbors[0].med_device = "Network Connectivity"
        self.assertTrue(build_map(poll).links[0].drawable)

    def test_med_is_searchable_and_saved_without_changing_carriage_power_or_excel(self):
        device = ordinary().switches[0]
        device.neighbors = fastiron(phone()).neighbors
        before = Poll([device])
        after = self.reopen(before)
        self.assertEqual(before, after)
        port = next(r for r in port_rows(after.switches[0]) if r.entry.port == "1/1/22")
        self.assertTrue(port.matches("LLDP-MED Voice"))
        self.assertFalse(port.carries("24"))
        self.assertIsNone(port.entry.voice_vlan)
        self.assertFalse(device.power.requested)
        text = (self.folder / "poll.json").read_text()
        self.assertNotIn("DO-NOT-COPY", text)
        self.assertNotIn("Private", text)
        plain, = device.neighbors
        plain.med_device = plain.med_policy = plain.med_power = ""
        saved = json.loads(save_poll(before, self.folder / "plain.json").read_text())
        self.assertNotIn("med_device", saved["switches"][0]["neighbors"][0])

        def cells(poll):
            workbook = load_workbook(export(poll, self.folder / "report.xlsx"))
            try:
                return {s.title: list(s.values) for s in workbook}
            finally:
                workbook.close()

        self.assertEqual(cells(before), cells(after))

    def test_duplicate_med_keeps_distinct_disagreements_for_review(self):
        poll = ordinary()
        a, b = poll.switches[:2]
        b.neighbors.clear()
        a.neighbors = fastiron(phone() * 2 + phone().replace("24", "25")).neighbors
        link, = build_map(poll).links
        self.assertEqual({n.med_policy for _, n in link.reports},
                         {"Voice VLAN 24 tagged, L2 5, DSCP 46", "Voice VLAN 25 tagged, L2 5, DSCP 46"})
        self.assertEqual(len(link.reports), 2)

    def test_typed_local_id_that_looks_like_a_port_cannot_validate_optics(self):
        poll = optical()
        core = poll.switches[0]
        ad, = fastiron("""Local port: Te1/1/1
+ System name: Stage
+ Port ID (locally assigned): Te1/1/1""").neighbors
        core.neighbors[0] = ad
        self.assertEqual(ad.port_id, "Te1/1/1")
        self.assertIsNone(fibre_rows(self.reopen(poll))[0].peer)
        # The other end names this port properly. The local ID alone does not.
        poll.switches[1].neighbors.pop(0)
        self.assertFalse(topology(poll.switches)[0].peers)

    def test_private_med_fields_cannot_replace_an_address_or_create_an_identity(self):
        detail = phone().replace("+ MED capabilities", "+ Management address (IPv4): 192.0.2.70\n+ MED capabilities")
        device = fastiron(detail + "  Address: Private street\n  IP address: 192.0.2.4\n")
        row, = device.neighbors
        self.assertEqual(row.management_ip, "192.0.2.70")
        data = ParsedSwitchData("192.0.2.2")
        cisco_ios.parse(data, "", {"show lldp neighbors detail": _CISCO + " IP: 192.0.2.4\nSystem Name: Private"})
        self.assertFalse(data.neighbors[0].management_ip or data.neighbors[0].device_id)
        self.assertTrue(data.neighbors[0].issue)

    def test_only_the_socket_with_an_extra_incomplete_report_loses_confirmation(self):
        for partial in ("+ System name: orphan", "+ MED capabilities: capabilities\n MED device type: Endpoint Class III"):
            poll = optical()
            node = poll.switches[0]
            item, = fastiron("Local port: Te1/1/1\nNeighbor: 2\n" + partial).neighbors
            node.neighbors.append(item)
            self.assertEqual([link.status for link in build_map(poll).links if link.drawable].count("Reciprocal"), 1)
            self.assertIsNone(fibre_rows(poll)[0].peer)
            self.assertFalse(topology(poll.switches)[0].peers)

    def test_same_name_in_return_report_is_uncertain_without_proving_a_conflict(self):
        poll = ordinary()
        core, stage, booth = poll.switches
        booth.hostname = stage.hostname
        core.neighbors = core.neighbors[2:3]
        stage.neighbors = stage.neighbors[2:3]
        stage.neighbors[0].protocol = "LLDP"
        core.neighbors[0].management_ip = ""
        direct, ambiguous = build_map(poll).links
        self.assertEqual((direct.status, ambiguous.status), ("One-sided", "Ambiguous peer"))
        core.neighbors.append(deepcopy(core.neighbors[0]))
        core.neighbors[-1].management_ip = stage.host
        self.assertNotIn("Reciprocal", [l.status for l in build_map(poll).links])

    def test_second_address_family_does_not_replace_ipv4_or_expose_location_text(self):
        lines = """Local port: 1/1/22
+ System name: Stage
+ Port ID (interface name): Gi1/0/3
+ Management address (IPv4): 192.0.2.2
+ Management address (IPv6): 2001:db8::11
+ Management address (IPv6): fe80::3
Address: Private street
"""
        ad, = fastiron(lines).neighbors
        self.assertEqual(ad.management_ip, "192.0.2.2")
        self.assertFalse(ad.issue)
        self.assertNotIn("Private", repr(ad))
        for extra in ("+ Management address (IPv4): 192.0.2.3", "+ Port ID (interface name): Gi1/0/4"):
            device = fastiron(lines + extra)
            entry, = device.neighbors
            self.assertEqual(entry.issue, "Conflicting neighbour report")
            self.assertFalse(entry.remote_port)
            self.assertTrue(device.warnings[0].startswith("show lldp neighbors detail"))
