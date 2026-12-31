"""Synthetic mixed neighbour detail. No device or network access."""

import unittest

from pint_live.models import FDP_EMPTY, NeighborEntry, ParsedSwitchData
from pint_live.parsers.fdp import parse_fdp


_PORT = "Port ID (outgoing port)"
_CISCO = f"""Device ID: Stage-1.example
Entry address(es):
 IP address: 192.0.2.9
Platform: cisco C9300, Capabilities: Switch
Interface: Eth 1/1/48, {_PORT}: GigabitEthernet1/0/47
Holdtime : 122 seconds
Version :
Interface: Eth 3/1/1, {_PORT}: Eth 1/2/5
IP address: 192.0.2.99
"""
_FOUNDRY = f"""Device ID: Gallery configured as default VLAN1, tag-type8100
Entry address(es):
 IPv6 address (Global): 2001:db8::35
 IP address: 192.0.2.35
Platform: FastIron Router,  Capabilities: Router
Interface: Eth 2/9
{_PORT}: Eth 1/2/3 is TAGGED in following VLAN(s):
 10 20
Holdtime : 123 seconds
Version :
Foundry lab image
"""


def parse(output):
    data = ParsedSwitchData(host="192.0.2.1")
    parse_fdp(output, data)
    return data


class FastIronDiscoveryTests(unittest.TestCase):
    def test_combined_and_split_detail_preserve_source_without_guessing_protocol(self):
        for ending in ("\n", "\r", "\r\n"):
            with self.subTest(ending=ending):
                data = parse((_CISCO + _FOUNDRY).replace("\n", ending))
                self.assertEqual(data.warnings, [])
                self.assertEqual(data.neighbors, [
                    NeighborEntry("CDP/FDP", "1/1/48", "Stage-1.example", "192.0.2.9",
                                  "GigabitEthernet1/0/47", "cisco C9300", "Switch",
                                  port_source=_PORT, port_id="GigabitEthernet1/0/47"),
                    NeighborEntry("CDP/FDP", "2/9", "Gallery", "192.0.2.35", "Eth 1/2/3",
                                  "FastIron Router", "Router", port_source=_PORT, port_id="Eth 1/2/3"),
                ])

    def test_dual_mode_and_untagged_ethernet_with_only_global_ipv6(self):
        for trailer in ("dual-mode with default traffic vlan 33 in following VLAN(s):", "UNTAGGED in VLAN 33"):
            with self.subTest(trailer=trailer):
                data = parse(f"""DEVICE ID: ICX Rack
configured as tag-type8100
Entry address(es):
 IPv6 address (Link-local): fe80::1
 IPv6 address (Global): 2001:db8:1::0012
Platform: ICX7450-48 Switch, Capabilities: Switch
Interface: ethernet1/1/17
{_PORT}: ethernet2/1/28 is {trailer}
 22 33 78
Holdtime: 32 seconds
""")
                self.assertEqual(data.warnings, [])
                row, = data.neighbors
                self.assertEqual((row.device_id, row.local_port, row.management_ip, row.port_id),
                                 ("ICX Rack", "1/1/17", "2001:db8:1::12", "ethernet2/1/28"))

    def test_repeated_reports_keep_distinct_ports_devices_and_other_protocols(self):
        data = ParsedSwitchData(host="core", neighbors=[NeighborEntry("LLDP", "2/9", "Gallery")])
        brocade = _FOUNDRY.replace("FastIron Router", "Brocade ICX 6450")
        parse_fdp(brocade * 2 + brocade.replace("Gallery", "Annex") + brocade.replace("2/9", "2/8"), data)
        self.assertEqual([(n.protocol, n.device_id, n.local_port) for n in data.neighbors], [
            ("LLDP", "Gallery", "2/9"), ("CDP/FDP", "Gallery", "2/9"),
            ("CDP/FDP", "Annex", "2/9"), ("CDP/FDP", "Gallery", "2/8"),
        ])

    def test_blanks_do_not_borrow_from_following_fields_or_next_report(self):
        data = parse(f"""Device ID:
Entry address(es):
IP address:
Platform: ICX 7250
Interface: Eth 1/1/2
{_PORT}:
Holdtime: 44 seconds
""" + _CISCO)
        first, second = data.neighbors
        self.assertEqual((first.device_id, first.management_ip, first.port_id, first.port_source), ("", "", "", ""))
        self.assertEqual(first.issue, "Incomplete neighbour report")
        self.assertEqual(second.device_id, "Stage-1.example")
        self.assertFalse(second.issue)
        self.assertTrue(data.warnings[0].startswith("show fdp neighbors detail"))

    def test_conflicting_fields_are_not_selected(self):
        data = parse(_FOUNDRY.replace("Holdtime", f"{_PORT}: Eth 2/2/9\nIP address: 192.0.2.99\nHoldtime"))
        row, = data.neighbors
        self.assertEqual((row.remote_port, row.port_id, row.management_ip), ("", "", ""))
        self.assertEqual(row.issue, "Conflicting neighbour report")
        self.assertTrue(data.warnings)

    def test_unknown_local_port_is_omitted_without_losing_adjacent_detail(self):
        for invalid in ("junk1/1/2", "Eth 1/1/1/2", "Eth 1/1/2\nInterface: Eth 1/1/4", ""):
            with self.subTest(local=invalid):
                data = parse(_FOUNDRY.replace("Eth 2/9", invalid) + _CISCO)
                self.assertEqual(data.neighbors, parse(_CISCO).neighbors)
                self.assertTrue(data.warnings)

    def test_missing_or_invalid_detail_remains_unverified(self):
        for reply in (_FOUNDRY.split(_PORT)[0], _CISCO.replace("192.0.2.9", "invalid address"),
                      _CISCO.replace("122 seconds", "0 seconds"), _FOUNDRY.replace("Eth 1/2/3", "\x07")):
            with self.subTest(reply=reply):
                data = parse(reply)
                row, = data.neighbors
                self.assertTrue(row.issue)
                self.assertTrue(data.warnings)
                self.assertNotIn("invalid address", repr(row))
                self.assertNotIn("\\x07", repr(row))

    def test_neighbours_keep_their_own_wording(self):
        for old, new, field in (
                ("Eth 1/2/3", "10GigabitEthernet1/2/1", "remote_port"), ("Eth 1/2/3", "enp3s0", "remote_port"),
                ("Eth 1/2/3", "bridge/ether1", "remote_port"), ("Gallery", "Rack #2", "device_id"),
                ("FastIron Router", "Debian GNU/Linux 12 (bookworm), x86_64", "platform")):
            with self.subTest(value=new):
                data = parse(_FOUNDRY.replace(old, new))
                row, = data.neighbors
                self.assertEqual((getattr(row, field), row.issue, data.warnings), (new, "", []))
        row, = parse(_FOUNDRY.replace("Gallery", "Rack\x1b[2J" + "x" * 300)).neighbors
        self.assertTrue(row.device_id.startswith("Rack[2Jxx"))
        self.assertEqual(len(row.device_id), 128)

    def test_explicit_empty_and_unavailable_are_different(self):
        for reply in ("No entries found.", "No neighbors"):
            empty = parse(reply)
            self.assertEqual((empty.neighbors, empty.warnings), ([], []))
        # FDP is off by default. Keep a note for Compare, but the switch is not incomplete.
        for reply in ("", "\n", "FDP is disabled", "Error: FDP is not enabled",
                      "Foundry Discovery Protocol is not enabled on this device"):
            with self.subTest(reply=reply):
                off = parse(reply)
                self.assertEqual((off.neighbors, off.warnings, off.problems), ([], [FDP_EMPTY], []))
        for reply in ("% Access denied", "Device ID: Rack", "Device ID   Local Int   Holdtm",
                      _FOUNDRY + "--More--", "unknown output"):
            with self.subTest(reply=reply):
                data = parse(reply)
                self.assertFalse(data.neighbors)
                self.assertTrue(data.warnings[0].startswith("show fdp neighbors detail"))
                self.assertNotIn("unknown output", repr(data.warnings))

    def test_interface_like_lines_in_version_text_are_not_another_device(self):
        data = parse(_CISCO.replace("Version :\n", "Version :\n  Device ID: Phantom\n") + _FOUNDRY)
        self.assertEqual([row.device_id for row in data.neighbors], ["Stage-1.example", "Gallery"])
