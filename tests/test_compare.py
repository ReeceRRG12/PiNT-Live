"""Compare synthetic polls, especially where missing data could look like a change."""

import unittest
from datetime import datetime, timedelta, timezone

from pint_live.compare import (
    COMPARED, ONLY_AFTER, ONLY_BEFORE, UNKNOWN, compare_polls,
)
from pint_live.core.polling import collection_warnings
from pint_live.models import (
    InterfaceEntry, LagEntry, MacEntry, NeighborEntry, ParsedSwitchData, Poll,
    UnpolledSwitch, VlanEntry,
)
from pint_live.parsers.common import unread_macs

BEFORE = datetime(2026, 10, 13, 14, 12, tzinfo=timezone.utc)
AFTER = BEFORE + timedelta(days=1)
REFUSED = "Invalid input -> command\nType ? for a list"


def _port(port="1/1/1", link="Up", **overrides):
    values = dict(port=port, link=link, state="Forward", duplex="Full", speed="1G", tag="No", pvid="1")
    values.update(overrides)
    return InterfaceEntry(**values)


def _switch(host="192.0.2.1", hostname="SW-01", ports=None, macs=(), refused=(), **fields):
    return ParsedSwitchData(
        host=host, hostname=hostname, interfaces=[_port()] if ports is None else ports,
        mac_table=[MacEntry(mac, port, "1", "Dynamic") for port, mac in macs],
        # Use the poller's own wording, which the comparison has to recognise.
        warnings=collection_warnings({command: REFUSED for command in refused}),
        **fields,
    )


def _poll(*switches, at=BEFORE, unpolled=()):
    for switch in switches:
        switch.polled_at = switch.polled_at or at
    return Poll(list(switches), [UnpolledSwitch(*item) for item in unpolled])


def _compare(before, after):
    """Compare one switch with itself and return its result."""
    result, = compare_polls(_poll(before), _poll(after, at=AFTER)).switches
    return result


def _changes(result):
    return [(port.port, change.kind, change.before, change.after)
            for port in result.changed for change in port.changes]


class PortChangeTests(unittest.TestCase):
    def test_mac_only_differences_are_listed_apart(self):
        result = _compare(
            _switch(ports=[_port("1/1/1"), _port("1/1/2"), _port("1/1/3"), _port("1/1/4")],
                    macs=[("1/1/1", "0000.0000.0001"), ("1/1/2", "0000.0000.0002")]),
            _switch(ports=[_port("1/1/1", "Down"), _port("1/1/2"),
                           _port("1/1/3", untagged_vlan="20 (VOICE)"), _port("1/1/4")],
                    macs=[("1/1/2", "0000.0000.0003")]),
        )
        self.assertEqual(_changes(result), [
            ("1/1/1", "Link", "Up", "Down"), ("1/1/3", "Untagged VLAN", "—", "20 (VOICE)"),
        ])
        self.assertEqual(result.changed[0].macs_gone, ["0000.0000.0001"])
        self.assertEqual([port.port for port in result.mac_only], ["1/1/2"])
        self.assertEqual(result.mac_only[0].macs_gone, ["0000.0000.0002"])
        self.assertEqual(result.mac_only[0].macs_new, ["0000.0000.0003"])
        self.assertEqual(result.port_count, 4)

    def test_same_macs_in_another_order_or_vlan_are_not_a_change(self):
        macs = [("1/1/1", "0000.0000.0001"), ("1/1/1", "0000.0000.0002")]
        result = _compare(_switch(macs=macs), _switch(macs=macs[::-1] + macs))
        self.assertEqual((result.changed, result.mac_only), ([], []))

    def test_speed_and_state_count_only_while_the_link_stays_up(self):
        down = dict(speed="None", duplex="None", state="None")
        for before, after, expected in [
            (_port(speed="1G"), _port(speed="100M"), [("1/1/1", "Speed", "1G Full", "100M Full")]),
            (_port(), _port(state="Blocking"), [("1/1/1", "State", "Forward", "Blocking")]),
            (_port(), _port(link="Down", **down), [("1/1/1", "Link", "Up", "Down")]),
            (_port(link="Down", speed="1G"), _port(link="Down", **down), []),
        ]:
            with self.subTest(before=before, after=after):
                self.assertEqual(_changes(_compare(_switch(ports=[before]), _switch(ports=[after]))), expected)

    def test_tagged_vlans_show_only_what_was_added_or_removed(self):
        result = _compare(
            _switch(ports=[_port(tagged_vlans="1 (DEFAULT), 20 (Floor 1, 2), 30")]),
            _switch(ports=[_port(tagged_vlans="30, 1 (DEFAULT), 40 (WIFI)")]),
        )
        self.assertEqual(_changes(result), [
            ("1/1/1", "Tagged VLANs", "Removed: 20 (Floor 1, 2)", "Added: 40 (WIFI)"),
        ])

    def test_cisco_trunk_wording_is_compared_as_a_whole(self):
        everything = "All (1-4094)"
        for before, after, changed in [
            (everything, everything, False), ("None", "", False), (everything, "10, 20", True),
            ("All except 5 (OLD)", "All except 5 (NEW)", False),
            ("All except 5", "All except 5, 6", True), ("5", "All except 5", True),
        ]:
            with self.subTest(before=before, after=after):
                found = _changes(_compare(
                    _switch(ports=[_port(tagged_vlans=before)]), _switch(ports=[_port(tagged_vlans=after)]),
                ))
                self.assertEqual(found, [("1/1/1", "Tagged VLANs", before, after)] if changed else [])

    def test_vlan_rename_is_one_switch_note_not_a_change_on_every_port(self):
        def named(name):
            return _switch(
                ports=[_port(untagged_vlan=f"10 ({name})", tagged_vlans=f"20, 10 ({name})")],
                vlans=[VlanEntry("10", name), VlanEntry("20", "")],
            )
        result = _compare(named("USERS"), named("STAFF"))
        self.assertEqual(result.changed, [])
        self.assertEqual(result.notes, ["VLANs renamed: 10 (USERS) to 10 (STAFF)"])

    def test_lag_membership_neighbour_and_description_changes(self):
        def neighbour(device, ip="", port="1/1/48"):
            return NeighborEntry("LLDP", "1/1/1", device, ip, port)
        result = _compare(
            _switch(ports=[_port(description="Old AP")], neighbors=[neighbour("CORE", "192.0.2.250")]),
            _switch(ports=[_port(description="Uplink")], neighbors=[neighbour("CORE", "192.0.2.251")],
                    lags=[LagEntry("5", "UPLINK", members=["1/1/1"])]),
        )
        self.assertEqual(_changes(result), [
            ("1/1/1", "Description", "Old AP", "Uplink"),
            ("1/1/1", "LAG", "—", "LAG 5 (UPLINK)"),
            ("1/1/1", "Neighbour", "CORE 1/1/48 (192.0.2.250)", "CORE 1/1/48 (192.0.2.251)"),
        ])

    def test_macs_learned_on_a_lag_are_not_dropped(self):
        lags = [LagEntry("5", "UPLINK", interface="lg5", members=["1/1/1"])]
        result = _compare(
            _switch(lags=lags, macs=[("lg5", "0000.0000.0001")]),
            _switch(lags=lags, macs=[("lg5", "0000.0000.0002")]),
        )
        port, = result.mac_only
        self.assertEqual((port.port, port.description), ("lg5", "UPLINK"))
        self.assertEqual(result.port_count, 1)

    def test_ports_in_only_one_poll_are_reported(self):
        result = _compare(
            _switch(ports=[_port("1/1/1"), _port("2/1/1")]), _switch(ports=[_port("1/1/1"), _port("3/1/1", "Down")]),
        )
        self.assertEqual(_changes(result), [
            ("3/1/1", "Port", "Not present", "Present, Down"), ("2/1/1", "Port", "Present, Up", "Not present"),
        ])
        self.assertEqual(result.port_count, 3)


class UnknownTests(unittest.TestCase):
    def test_switch_that_failed_in_either_poll_is_unknown_never_removed(self):
        good, failure = _switch(), ("192.0.2.1", "Authentication failed")
        other = _switch("192.0.2.9", "SW-09")
        for poll, polls in [
            ("later", (_poll(good, other), _poll(_switch("192.0.2.9", "SW-09"), at=AFTER, unpolled=[failure]))),
            ("earlier", (_poll(other, unpolled=[failure]), _poll(_switch(), _switch("192.0.2.9", "SW-09"), at=AFTER))),
        ]:
            with self.subTest(failed_in=poll):
                result, = (s for s in compare_polls(*polls).switches if s.host == "192.0.2.1")
                self.assertEqual((result.status, result.name), (UNKNOWN, "SW-01"))
                self.assertEqual(result.notes, [f"Not polled in the {poll} poll: Authentication failed"])
                self.assertEqual((result.changed, result.mac_only, result.port_count), ([], [], 0))

    def test_failure_is_unknown_even_when_the_other_poll_never_tried(self):
        results = compare_polls(
            _poll(_switch(), unpolled=[("192.0.2.8", "Timed out")]),
            _poll(_switch(), at=AFTER, unpolled=[("192.0.2.7", "Timed out")]),
        ).switches
        self.assertEqual([(s.host, s.status) for s in results], [
            ("192.0.2.1", COMPARED), ("192.0.2.7", UNKNOWN), ("192.0.2.8", UNKNOWN),
        ])
        self.assertEqual(results[1].notes, [
            "Not in the earlier poll's switch list", "Not polled in the later poll: Timed out",
        ])

    def test_switch_left_out_of_a_poll_is_described_without_claiming_removal(self):
        results = compare_polls(
            _poll(_switch(), _switch("192.0.2.2", "SW-02")),
            _poll(_switch(), _switch("192.0.2.3", "SW-03"), at=AFTER),
        ).switches
        self.assertEqual([(s.name, s.status) for s in results], [
            ("SW-01", COMPARED), ("SW-03", ONLY_AFTER), ("SW-02", ONLY_BEFORE),
        ])

    def test_refused_configuration_makes_blank_vlans_unknown(self):
        before = _switch(
            ports=[_port(untagged_vlan="10 (USERS)", tagged_vlans="20", description="Long description"),
                   _port("1/1/2", untagged_vlan="10 (USERS)")],
            vlans=[VlanEntry("10", "USERS")],
        )
        # The PVID still arrives without the configuration, so it can be compared.
        after = _switch(
            ports=[_port(link="Down", description="Long desc"), _port("1/1/2", untagged_vlan="30")],
            refused=["show running-config"],
        )
        result = _compare(before, after)
        self.assertEqual(_changes(result), [
            ("1/1/1", "Link", "Up", "Down"), ("1/1/2", "Untagged VLAN", "10 (USERS)", "30"),
        ])
        self.assertEqual(result.notes, [
            "Incomplete in the later poll: show running-config was refused. "
            "Missing details are not counted as changes",
        ])

    def test_refused_mac_table_does_not_look_like_every_device_left(self):
        macs = [("1/1/1", "0000.0000.0001")]
        for command in ("show mac-address", "show mac address-table"):
            for before, after in [
                (_switch(macs=macs), _switch(refused=[command])), (_switch(refused=[command]), _switch(macs=macs)),
            ]:
                with self.subTest(command=command, before=before.warnings):
                    result = _compare(before, after)
                    self.assertEqual(result.mac_only, [])
                    self.assertIn(f"{command} was refused", result.notes[0])

    def test_partly_read_mac_table_does_not_look_like_devices_moved(self):
        before = _switch(macs=[("1/1/1", "0000.0000.0001")])
        before.warnings = unread_macs("show mac address-table", ["20 0000.0000.0002 ?"])
        result = _compare(before, _switch(macs=[("1/1/1", "0000.0000.0002")]))
        self.assertEqual(result.mac_only, [])
        self.assertIn("1 entry that could not be read", result.notes[0])

    def test_refused_vlan_table_does_not_look_like_vlans_were_removed(self):
        vlans = [VlanEntry("1", "default"), VlanEntry("10", "USERS")]
        result = _compare(_switch(vlans=vlans), _switch(refused=["show vlan brief"]))
        self.assertEqual(len(result.notes), 1)
        self.assertIn("show vlan brief was refused", result.notes[0])

    def test_unsupported_cdp_neither_hides_lldp_changes_nor_adds_a_note(self):
        cdp = ["show cdp neighbors detail"]
        neighbour = NeighborEntry("LLDP", "1/1/1", "CORE", remote_port="1/1/48")
        result = _compare(_switch(neighbors=[neighbour], refused=cdp), _switch(refused=cdp))
        self.assertEqual(_changes(result), [("1/1/1", "Neighbour", "CORE 1/1/48", "—")])
        self.assertEqual(result.notes, [])

    def test_neighbours_an_older_version_could_not_ask_for_are_not_new(self):
        before = _switch(refused=["show cdp neighbors detail"])
        after = _switch(neighbors=[NeighborEntry("CDP/FDP", "1/1/1", "PHONE")])
        self.assertEqual(_changes(_compare(before, after)), [])
        found = _changes(_compare(_switch(), after))
        self.assertEqual(found, [("1/1/1", "Neighbour", "—", "PHONE")])

    def test_refused_neighbour_command_makes_only_that_protocol_unknown(self):
        neighbours = [NeighborEntry("LLDP", "1/1/1", "CORE"), NeighborEntry("CDP", "1/1/1", "PHONE")]
        result = _compare(_switch(neighbors=neighbours), _switch(refused=["show lldp neighbors detail"]))
        self.assertEqual(_changes(result), [("1/1/1", "Neighbour", "PHONE", "—")])
        self.assertEqual(len(result.notes), 1)

    def test_refused_lag_command_matters_only_without_the_configuration(self):
        before = _switch(lags=[LagEntry("5", members=["1/1/1"])])
        self.assertEqual(_changes(_compare(before, _switch(refused=["show lag"]))), [("1/1/1", "LAG", "LAG 5", "—")])
        self.assertEqual(_changes(_compare(before, _switch(refused=["show lag", "show running-config"]))), [])

    def test_replacement_with_different_port_names_is_unknown(self):
        result = _compare(_switch(ports=[_port("1"), _port("2")]), _switch(ports=[_port("Gi1/0/1")]))
        self.assertEqual((result.status, result.changed), (UNKNOWN, []))
        self.assertIn("No port names in common", result.notes[0])


class MatchingTests(unittest.TestCase):
    def _pairs(self, before, after):
        return [(s.name, s.host, s.status, s.notes) for s in compare_polls(_poll(*before), _poll(*after, at=AFTER)).switches]

    def test_order_given_does_not_matter(self):
        polls = _poll(_switch()), _poll(_switch(ports=[_port(link="Down")]), at=AFTER)
        for first, second in (polls, polls[::-1]):
            comparison = compare_polls(first, second)
            self.assertIs(comparison.before, polls[0])
            self.assertEqual(_changes(comparison.switches[0]), [("1/1/1", "Link", "Up", "Down")])

    def test_order_survives_the_clocks_going_back(self):
        # 01:30 BST is 40 minutes before 01:10 GMT, though its clock time is later.
        bst = datetime(2026, 10, 25, 1, 30, tzinfo=timezone(timedelta(hours=1)))
        gmt = datetime(2026, 10, 25, 1, 10, tzinfo=timezone.utc)
        early, late = _poll(_switch(), at=bst), _poll(_switch(), at=gmt)
        self.assertIs(compare_polls(late, early).before, early)

    def test_switch_moved_to_a_new_address_is_matched_by_name(self):
        self.assertEqual(self._pairs([_switch("192.0.2.1", "CORE")], [_switch("192.0.2.9", "core")]), [
            ("core", "192.0.2.9", COMPARED, ["Address changed from 192.0.2.1 to 192.0.2.9"]),
        ])

    def test_reused_address_does_not_pair_two_different_switches(self):
        self.assertEqual(self._pairs(
            [_switch("192.0.2.1", "CORE")], [_switch("192.0.2.1", "NEW"), _switch("192.0.2.9", "CORE")],
        ), [
            ("NEW", "192.0.2.1", ONLY_AFTER, ["Not in the earlier poll's switch list"]),
            ("CORE", "192.0.2.9", COMPARED, ["Address changed from 192.0.2.1 to 192.0.2.9"]),
        ])

    def test_renamed_or_unnamed_switch_is_matched_by_address(self):
        for old, new, notes in [("OLD", "NEW", ["Name changed from OLD to NEW"]), ("", "NEW", []), ("", "", [])]:
            with self.subTest(old=old, new=new):
                (_, _, status, found), = self._pairs([_switch(hostname=old)], [_switch(hostname=new)])
                self.assertEqual((status, found), (COMPARED, notes))

    def test_shared_names_never_match_across_addresses(self):
        before = [_switch("192.0.2.1", "Switch"), _switch("192.0.2.2", "Switch")]
        after = [_switch("192.0.2.1", "Switch"), _switch("192.0.2.3", "Switch")]
        self.assertEqual([(host, status) for _, host, status, _ in self._pairs(before, after)], [
            ("192.0.2.1", COMPARED), ("192.0.2.3", ONLY_AFTER), ("192.0.2.2", ONLY_BEFORE),
        ])

    def test_address_polled_twice_uses_the_latest_success(self):
        stale = _switch(ports=[_port(link="Down")])
        fresh = _switch(ports=[_port(link="Up")])
        stale.polled_at, fresh.polled_at = AFTER, AFTER + timedelta(minutes=1)
        for order in ([stale, fresh], [fresh, stale]):
            result, = compare_polls(
                _poll(_switch()), _poll(*order, unpolled=[("192.0.2.1", "Timed out")]),
            ).switches
            self.assertEqual((result.status, result.changed), (COMPARED, []))

    def test_firmware_and_vlan_list_changes_are_noted_on_the_switch(self):
        result = _compare(
            _switch(model="ICX7150", firmware="09.0.10h", vlans=[VlanEntry("10", "USERS")]),
            _switch(model="ICX7150", firmware="10.0.10g", vlans=[VlanEntry("20", "VOICE"), VlanEntry("30", "")]),
        )
        self.assertEqual(result.notes, [
            "Firmware changed from 09.0.10h to 10.0.10g", "VLANs added: 20 (VOICE), 30", "VLANs removed: 10 (USERS)",
        ])


if __name__ == "__main__":
    unittest.main()
