"""Compare synthetic polls, especially where missing data could look like a change."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pint_live.av.cisco_ios import parse as parse_av
from pint_live.collectors import cisco_ios as cisco_raw, hp_aruba as hp_raw
from pint_live.compare import (
    COMPARED, ONLY_AFTER, ONLY_BEFORE, UNKNOWN, compare_polls,
)
from pint_live.core.polling import collection_warnings
from pint_live.models import (
    InterfaceEntry, LagEntry, MacEntry, NeighborEntry, ParsedSwitchData, Poll,
    UnpolledSwitch, VlanEntry,
)
from pint_live.parsers import cisco_ios, hp_aruba
from pint_live.parsers.common import unread_macs
from pint_live.saved_poll import load_poll, save_poll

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
    def test_an_older_poll_with_a_described_port_is_not_a_neighbour_change(self):
        def polls(old, new, version):
            before, after = _poll(_switch(ports=[_port()])), _poll(_switch(ports=[_port()]))
            before.app_version, after.app_version = version, "2.2.1"
            for poll, port in ((before, old), (after, new)):
                poll.switches[0].neighbors = [NeighborEntry("LLDP", "1/1/1", "CORE", "192.0.2.9", port)]
            return compare_polls(before, after).switches[0]
        # Before v1.6.0 this field held the neighbour's port description.
        for old in ("GigabitEthernet1/0/1", "Uplink to ICX"):
            self.assertEqual(polls(old, "Gi1/0/1", "1.5.0").changed, [])
        self.assertEqual(polls("GigabitEthernet1/0/1", "Gi1/0/1", "2.0.0").changed, [])
        self.assertEqual(_changes(polls("Gi1/0/1", "Gi1/0/2", "2.0.0")),
                         [("1/1/1", "Neighbour", "CORE Gi1/0/1 (192.0.2.9)", "CORE Gi1/0/2 (192.0.2.9)")])

    def test_voice_vlan_compares_settings_by_id_and_skips_unknowns(self):
        def read(voice):
            return _switch(ports=[_port("Gi1", voice_vlan=voice)])

        for old, new, change in [
            ("30 (Voice)", "31 (Phones)", ("30 (Voice)", "31 (Phones)")),
            ("dot1p", "", ("dot1p", "—")), ("", "30", ("—", "30")),
            ("30 (Voice)", "30 (Phones)", None), (None, "30", None), ("30", None, None),
        ]:
            with self.subTest(old=old, new=new):
                self.assertEqual(_changes(_compare(read(old), read(new))),
                                 [("Gi1", "Voice VLAN", *change)] if change else [])

    def test_lag_pvid_changes_even_without_macs_and_does_not_add_a_physical_port(self):
        def read(vid, macs=()):
            lag = LagEntry("6", "Server", interface="lg6", pvid=vid, untagged_vlan=vid, tagged_vlans="20")
            return _switch(lags=[lag], macs=macs)

        for macs in ([], [("lg6", "0000.0000.0001")]):
            result = _compare(read("10", macs), read("11"))
            self.assertEqual(_changes(result), [("lg6", "Untagged VLAN", "10", "11")])
            self.assertEqual(result.port_count, 1)
            self.assertEqual(result.changed[0].macs_gone, [mac for _, mac in macs])
            self.assertEqual(result.mac_only, [])

    def test_hp_trunk_rename_needs_two_configs_that_can_supply_the_name(self):
        def read(name, refused=()):
            return _switch(lags=[LagEntry("1", name, interface="Trk1")], refused=refused)

        self.assertEqual(_changes(_compare(read("Core"), read("Office"))), [
            ("Trk1", "Description", "Core", "Office"),
        ])
        self.assertEqual(_changes(_compare(read("Core"), read("", ["show running-config"]))), [])

    def test_newly_collected_fields_do_not_suggest_a_change_to_an_older_switch(self):
        pairs = [
            (_switch(ports=[_port("A1", tag="", pvid="")], firmware="WB.16.10   Base MAC Addr : 001122-334455"),
             _switch(ports=[_port("A1", tag="", pvid="", description="Reception")], firmware="WB.16.10")),
            (_switch(ports=[_port(tag="Yes", pvid="10", tagged_vlans="20")],
                     lags=[LagEntry("6", interface="lg6", tagged_vlans="20")]),
             _switch(ports=[_port(tag="Yes", pvid="10", untagged_vlan="10", tagged_vlans="20")],
                     lags=[LagEntry("6", interface="lg6", pvid="10", untagged_vlan="10", tagged_vlans="20")])),
        ]
        for before, after in pairs:
            with self.subTest(port=before.interfaces[0].port):
                old, new = _poll(before), _poll(after, at=AFTER)
                old.app_version = "1.0.1"
                for left, right in [(old, new), (new, old)]:
                    result, = compare_polls(left, right).switches
                    self.assertEqual((_changes(result), result.notes), ([], []))
                # The same blank in a current, complete poll really is a change.
                self.assertTrue(_changes(_compare(before, after)))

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

    def test_filtered_cisco_configuration_does_not_report_trunk_or_voice_changes(self):
        def read(level, ports):
            return cisco_ios.parse(cisco_raw.RawSwitchData(
                "192.0.2.1", privilege_output=f"Current privilege level is {level}",
                interfaces_output="Gi1/0/1 connected trunk full 1000\nGi1/0/2 connected 20 full 1000\n",
                running_config_output=f"Current configuration\nhostname CORE\n{ports}end\n",
            ))

        trunk = "interface Gi1/0/1\n switchport mode trunk\n"
        access = "interface Gi1/0/2\n"
        full = read(15, trunk + " switchport trunk native vlan 99\n switchport trunk allowed vlan 10,20\n!\n"
                    + access + " switchport voice vlan 40\n!\n")
        port = full.interfaces[0]
        self.assertEqual((port.untagged_vlan, port.tagged_vlans), ("99", "10, 20"))
        self.assertFalse(full.warnings)
        for ports in (trunk + "!\n" + access + "!\n", ""):
            with self.subTest(ports=ports):
                restricted = read(5, ports)
                port = restricted.interfaces[0]
                self.assertEqual((port.untagged_vlan, port.tagged_vlans), ("", ""))
                self.assertTrue(restricted.warnings[0].startswith("show running-config"))
                result = _compare(full, restricted)
                self.assertIn("privilege level 5", result.notes[0])
                self.assertEqual(_changes(result), [])

        visible = read(5, trunk + " switchport trunk allowed vlan 20,30\n!\n")
        self.assertEqual(_changes(_compare(full, visible)), [
            ("Gi1/0/1", "Tagged VLANs", "Removed: 10", "Added: 30"),
        ])

    def test_cut_short_cisco_config_does_not_reset_trunk_vlans(self):
        header = "Current configuration : 2100 bytes\n!\ninterface GigabitEthernet1/0/1\n"
        full = header + " switchport trunk native vlan 42\n switchport trunk allowed vlan 42,50\n!\nend\n"

        def read(config, access):
            switch = cisco_ios.parse(cisco_raw.RawSwitchData(
                "192.0.2.1", running_config_output=config, privilege_output="Current privilege level is 15",
                version_output="Lab uptime is 1 day", vlans_output="42 VLAN0042 active", mac_table_output="Total entries 0",
                interfaces_output=f"Gi1/0/1 connected trunk full 1000\nGi1/0/2 connected {access} full 1000\n",
            ))
            switch.warnings += collection_warnings(switch.raw_outputs)
            return switch

        before, after = read(full, 10), read(header, 20)
        result = _compare(before, after)
        self.assertIn("show running-config was cut short", result.notes[0])
        # The access port's status is independent of the missing configuration.
        expected = [("Gi1/0/2", "Untagged VLAN", "10", "20")]
        with self.subTest(source="fresh poll"):
            self.assertEqual(_changes(result), expected)
            trunk = after.interfaces[0]
            self.assertEqual((trunk.untagged_vlan, trunk.tagged_vlans), ("", ""))

        # A cut in the middle of 42 or 50 leaves a valid but wrong VLAN number.
        for partial in (
            header + " switchport trunk native vlan 4",
            header + " switchport trunk native vlan 42\n switchport trunk allowed vlan 42,5",
            "interface GigabitEthernet1/0/1\n",
        ):
            with self.subTest(partial=partial):
                broken = read(partial, 20)
                self.assertEqual(_changes(_compare(before, broken)), expected)

        # Older polls stored defaults even when the trunk's settings never arrived.
        after.interfaces[0].untagged_vlan = "1 (default)"
        after.interfaces[0].tagged_vlans = "All (1-4094)"
        with tempfile.TemporaryDirectory() as folder:
            old = load_poll(save_poll(Poll([after], app_version="1.0.0"), Path(folder) / "old.json"))
        self.assertEqual(_changes(compare_polls(old, _poll(before)).switches[0]), expected)

        # Older polls also kept unfinished numbers. The original reply is unavailable.
        old.switches[0].interfaces[0].tagged_vlans = "42, 5"
        old.app_version = "0.9.4"
        self.assertEqual(_changes(compare_polls(old, _poll(before)).switches[0]), expected)
        self.assertEqual(old.switches[0].interfaces[0].tagged_vlans, "42, 5")

        # New polls know when the explicit list belongs to a finished block.
        explicit = read(full.replace("42,50", "1,20").replace("end\n", "interface Gi1/0/3\n"), 10)
        self.assertEqual(_changes(_compare(before, explicit)), [
            ("Gi1/0/1", "Tagged VLANs", "Removed: 42, 50", "Added: 1, 20"),
        ])

        # Defaults on a complete trunk are genuine, even if a later block is cut off.
        complete = read(header + "!\ninterface GigabitEthernet1/0/3\n", 10)
        self.assertEqual(_changes(_compare(before, complete)), [
            ("Gi1/0/1", "Untagged VLAN", "42", "1"),
            ("Gi1/0/1", "Tagged VLANs", "42, 50", "All (1-4094)"),
        ])

    def test_monitoring_or_suspension_is_not_a_removed_cisco_port(self):
        def read(status):
            return cisco_ios.parse(cisco_raw.RawSwitchData(
                "192.0.2.1", running_config_output="end\n",
                interfaces_output=f"Gi1/0/1 connected 10 full 1000\nGi1/0/2 {status} 20 full 1000\n",
            ))

        for status, expected in (("monitoring", ("State", "Connected", "Monitoring")),
                                 ("suspended", ("Link", "Up", "Down"))):
            with self.subTest(status=status):
                self.assertEqual(_changes(_compare(read("connected"), read(status))), [("Gi1/0/2", *expected)])

    def test_a_lost_cisco_member_has_not_left_its_bundle(self):
        own = " switchport trunk allowed vlan 10,20\n switchport mode trunk\n"
        config = f"interface Port-channel1\n{own}!\n" + "".join(
            f"interface GigabitEthernet1/0/{n}\n{own} channel-group 1 mode active\n!\n" for n in (1, 2)) + "end"

        def read(flag, status, privilege=15):
            switch = cisco_ios.parse(cisco_raw.RawSwitchData(
                "192.0.2.1", privilege_output=f"Current privilege level is {privilege}", running_config_output=config,
                interfaces_output=f"Gi1/0/1 connected trunk full 1000\nGi1/0/2 {status} full 1000\nPo1 connected trunk full 1000\n"))
            switch.av = parse_av(switch, config, {"show etherchannel summary": f"1 Po1(SU) LACP Gi1/0/1(P) Gi1/0/2({flag})"})
            return switch

        def older(switch, version="2.2.0"):
            """The same reading as v2.2.0 saved it, without the lost member or its trunk mode."""
            port, lag = switch.interfaces[1], switch.lags[0]
            if port.link != "Up":
                port.tag, port.pvid, port.untagged_vlan, port.tagged_vlans = "No", "1", "1", ""
                lag.members.remove(port.port)
                lag.member_states.pop(port.port)
            poll = _poll(switch)
            poll.app_version = version
            return poll

        whole, lost = ("P", "connected trunk"), ("D", "notconnect 1")
        link = [("Gi1/0/2", "Link", "Up", "Down")]
        result = _compare(read(*whole), read(*lost))
        self.assertEqual((_changes(result), result.port_count), (link, 2))
        for before, after, expected in (
            (older(read(*whole)), _poll(read(*lost), at=AFTER), link),
            (older(read(*whole)), older(read(*lost)), link),
            (older(read(*lost)), _poll(read(*lost), at=AFTER), []),
        ):
            after.switches[0].polled_at = AFTER
            with self.subTest(before=before.app_version, after=after.app_version):
                self.assertEqual(_changes(compare_polls(before, after).switches[0]), expected)
        # A port running on its own is up, but the bundle has lost it.
        self.assertEqual(_changes(_compare(read(*whole), read("I", "connected trunk"))),
                         [("Gi1/0/2", "LAG", "LAG 1", "—")])
        # The setting is out of reach at a lower privilege level.
        hidden = read(*lost, privilege=5)
        hidden.interfaces[1].tag, hidden.interfaces[1].pvid, hidden.interfaces[1].untagged_vlan = "No", "1", "1"
        hidden.interfaces[1].tagged_vlans = ""
        self.assertEqual(_changes(_compare(read(*whole), hidden)), link)

    def test_a_port_channel_is_not_counted_as_a_port(self):
        def read(status):
            return cisco_ios.parse(cisco_raw.RawSwitchData(
                "192.0.2.1", running_config_output="end\n",
                interfaces_output=f"Gi1/0/1 {status} 10 full 1000\nPo1 {status} 10 full 1000\n"))

        result = _compare(read("connected"), read("notconnect"))
        self.assertEqual(result.port_count, 1)
        self.assertEqual([(port.port, port.is_lag) for port in result.changed], [("Gi1/0/1", False), ("Po1", True)])

    def test_hp_trunk_membership_needs_evidence_when_configuration_was_refused(self):
        def read(config, suffix=""):
            switch = hp_aruba.parse(hp_raw.RawSwitchData(
                "192.0.2.1", running_config_output=config,
                system_output="System Name : Lab", mac_table_output="MAC Address  Located on Port",
                interfaces_output=f"1/28{suffix} SFP+SR | No Yes Up 10GigFD\n3/28 SFP+SR | No Yes Up 10GigFD\n",
            ))
            switch.warnings += collection_warnings(switch.raw_outputs)
            return switch

        baseline = read("trunk 1/28,3/28 trk1 lacp")
        incomplete = read(REFUSED)
        result = _compare(baseline, incomplete)
        self.assertIn("show running-config was refused", result.notes[0])
        self.assertEqual(_changes(result), [])
        self.assertEqual(_changes(_compare(baseline, read(REFUSED, "-Trk2"))), [
            ("1/28", "LAG", "LAG 1", "LAG 2"),
        ])
        self.assertEqual(_changes(_compare(baseline, read("vlan 1\n exit"))), [
            ("1/28", "LAG", "LAG 1", "—"), ("3/28", "LAG", "LAG 1", "—"),
        ])
        with tempfile.TemporaryDirectory() as folder:
            old = load_poll(save_poll(Poll([baseline], app_version="1.0.0"), Path(folder) / "old.json"))
        self.assertEqual(_changes(compare_polls(_poll(incomplete), old).switches[0]), [])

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
