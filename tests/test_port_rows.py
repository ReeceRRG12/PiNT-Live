"""What each port is shown with, and what a search finds."""

import unittest

from pint_live.arp import ArpEntry, ArpTable
from pint_live.models import InterfaceEntry, LagEntry, MacEntry, NeighborEntry, ParsedSwitchData
from pint_live.port_rows import DISABLED, DOWN, UNKNOWN_LINK, UP, has_mac, link_state, port_rows


def _port(name, link="Up", **changes):
    return InterfaceEntry(name, link, "Forward", "Full", "1G", "No", "1", **changes)


def _switch():
    return ParsedSwitchData(
        host="192.0.2.1", hostname="CORE-01",
        interfaces=[_port("1/1/1", description="AP Reception"), _port("1/1/2", "Down"), _port("1/2/1")],
        mac_table=[MacEntry("0011.2233.4455", "1/1/1", "10", "Dynamic"), MacEntry("0011.2233.4466", "lg1", "20", "Dynamic")],
        lags=[LagEntry("1", "UPLINK", "Dynamic", True, "lg1", members=["1/2/1"], untagged_vlan="1", tagged_vlans="10, 20")],
        neighbors=[NeighborEntry("LLDP", "1/2/1", "DIST-01", "192.0.2.250", "1/1/48")],
    )


class PortRowTests(unittest.TestCase):
    def test_each_row_has_what_was_learned_on_it(self):
        one, two, member, lag = port_rows(_switch())
        self.assertEqual([mac.mac for mac in one.macs], ["0011.2233.4455"])
        self.assertEqual((two.macs, two.neighbours), ([], []))
        self.assertEqual((member.member_of.name, member.lag), ("UPLINK", None))
        self.assertEqual([item.device_id for item in member.neighbours], ["DIST-01"])
        self.assertEqual((lag.entry.port, lag.lag.name, lag.member_of), ("lg1", "UPLINK", None))
        self.assertEqual([mac.mac for mac in lag.macs], ["0011.2233.4466"])

    def test_only_explicit_link_readings_establish_a_known_state(self):
        for link, expected in [
            ("Up", UP), ("Down", DOWN), ("Disabled", DISABLED), ("Disable", DISABLED),
            ("ERR-DIS", DISABLED), ("err-disabled", DISABLED), ("notconnect", DOWN),
            ("  UP ", UP), (" Inactive ", DOWN), ("Suspended", DOWN), ("", UNKNOWN_LINK),
            ("   ", UNKNOWN_LINK), ("Unknown", UNKNOWN_LINK), ("N/A", UNKNOWN_LINK),
            ("Discovering", UNKNOWN_LINK), ("Testing", UNKNOWN_LINK),
        ]:
            with self.subTest(link=link):
                self.assertEqual(link_state(link), expected)

    def test_missing_bundle_status_needs_sufficient_member_evidence(self):
        switch = _switch()
        lag, = switch.lags
        for members, expected in [
            ([], UNKNOWN_LINK), (["missing"], UNKNOWN_LINK), (["1/1/2", "missing"], UNKNOWN_LINK),
            (["1/1/2", "1/2/1"], UNKNOWN_LINK), (["1/1/2"], DOWN), (["1/1/1", "missing"], UP),
        ]:
            with self.subTest(members=members):
                switch.interfaces[-1].link = "Unknown"
                lag.members = members
                self.assertEqual(port_rows(switch)[-1].state, expected)
        lag.link = "Down"
        self.assertEqual(port_rows(switch)[-1].state, DOWN)


class SearchTests(unittest.TestCase):
    def test_every_word_must_be_found_on_the_port_or_its_switch(self):
        rows = port_rows(_switch(), ArpTable(entries=[ArpEntry("10.0.0.5", "001122334455", "till-3", "Static")]))
        for query, expected in [
            ("reception", ["1/1/1"]), ("core-01 down", ["1/1/2"]), ("till-3 static", ["1/1/1"]),
            ("10.0.0.5", ["1/1/1"]), ("unknown", ["lg1"]), ("dist-01", ["1/2/1"]), ("printer", []),
            ("lag 1", ["1/2/1", "lg1"]), ("uplink", ["1/2/1", "lg1"]), ("lag 2", []), ("lag 10", []), ("lan", []),
            ("", ["1/1/1", "1/1/2", "1/2/1", "lg1"]),
        ]:
            with self.subTest(query=query):
                self.assertEqual([row.entry.port for row in rows if row.matches(query)], expected)

    def test_a_vlan_is_found_by_its_number_and_nothing_else(self):
        ports = [
            _port("1/1/20", untagged_vlan="10 (STAFF)", description="Spare for VLAN 30"), _port("2", untagged_vlan="20 (VOICE)"),
            _port("3", untagged_vlan="1", tagged_vlans="10 (STAFF), 200"), _port("4", untagged_vlan="120 (CORP LAN)"),
            _port("5", tagged_vlans="All (1-4094)"), _port("6", tagged_vlans="All except 20 (VOICE), 30"), _port("7", description="Old VLAN"),
        ]
        macs = [MacEntry("20:aa:bb:cc:dd:ee", "7", "1", "Dynamic")]
        rows = port_rows(ParsedSwitchData(host="192.0.9.1", hostname="SW", interfaces=ports, mac_table=macs))
        for query, expected in [
            ("vlan 20", ["2", "5"]), ("VLAN20", ["2", "5"]), ("vlan  200", ["3", "5", "6"]), ("vlan 10", ["1/1/20", "3", "5", "6"]),
            ("vlan 30", ["1/1/20", "5"]), ("vlan 2", ["5", "6"]), ("lan", ["1/1/20", "4", "7"]), ("vlan 20 voice", ["2"]),
            ("vlan", ["1/1/20", "2", "3", "4", "5", "6", "7"]), ("20", ["1/1/20", "2", "3", "4", "6", "7"]), ("vlans", []),
        ]:
            with self.subTest(query=query):
                self.assertEqual([row.entry.port for row in rows if row.matches(query)], expected)

    def test_a_mac_is_found_in_any_format_but_not_by_chance(self):
        for term, found in [
            ("0011.2233.4455", True), ("00:11:22:33:44:55", True), ("00-11-22-33-44-55", True),
            ("001122334455", True), ("001122", True), ("22:33", True), ("2233", False),
            ("33.44", False), ("switch", False), ("00:11:22:33:44:66", False),
        ]:
            with self.subTest(term=term):
                self.assertEqual(has_mac("0011.2233.4455", term), found)


if __name__ == "__main__":
    unittest.main()
