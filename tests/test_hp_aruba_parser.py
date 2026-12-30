import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from pint_live.compare import Change, compare_polls
from pint_live.models import InterfaceEntry, Poll
from pint_live.saved_poll import load_poll, save_poll
from pint_live.parsers.hp_aruba import _expand_hp_port_range, _split_mode, parse


def _raw(ports, config):
    return SimpleNamespace(
        host="192.0.2.3",
        system_output="  System Name        : ACCESS-01\n",
        interfaces_output=(
            "  Port    Type       | Intrusion  Enabled  Link    ActMode    SpDpx\n"
            "  ------- ---------- + ---------  -------  ------  ---------  ------\n"
            + "".join(
                f"  {port:<7} 1000T      |  No        Yes       Up     1000FDx    1000FDx\n"
                for port in ports
            )
        ),
        mac_table_output="",
        running_config_output=config,
    )


class HpSystemTests(unittest.TestCase):
    def test_two_columns_keep_the_base_mac_out_of_firmware_and_comparisons(self):
        def poll(hour, mac, version="WB.16.10.0012"):
            raw = _raw(["A8"], "")
            raw.system_output += f"  Software revision  : {version}     Base MAC Addr  : {mac}\n"
            switch = parse(raw)
            switch.polled_at = datetime(2026, 12, 26, hour)
            return Poll([switch])

        before = poll(9, "001122-334455")
        after = poll(10, "001122-334466")
        self.assertEqual(before.switches[0].firmware, "WB.16.10.0012")
        self.assertEqual(compare_polls(before, after).switches[0].notes, [])
        upgraded = poll(11, "001122-334466", "WB.16.10.0013")
        self.assertEqual(compare_polls(after, upgraded).switches[0].notes,
                         ["Firmware changed from WB.16.10.0012 to WB.16.10.0013"])

    def test_padded_values_do_not_merge_with_the_second_column(self):
        raw = _raw([], "")
        raw.system_output = (
            "System Name :  Edge    System Contact : Desk\n"
            "Chassis :  Aruba Switch    Serial Number : ABC\n"
            "Software revision :  WB.16.10    Base MAC Address : 001122-334455\n"
        )
        data = parse(raw)
        self.assertEqual((data.hostname, data.model, data.firmware), ("Edge", "Aruba Switch", "WB.16.10"))

    def test_model_uses_explicit_system_fields_then_config_header(self):
        raw = _raw([], "; JL256A Configuration Editor; Created on release #WC.16.10.0012\n")
        self.assertEqual(parse(raw).model, "JL256A")
        raw.system_output += "  Serial Number : ABC123    Model : Aruba 2930F\n"
        self.assertEqual(parse(raw).model, "Aruba 2930F")
        raw.system_output += "  Chassis : HP J9727A 2920-48G-PoE+ Switch    Serial Number : ABC123\n"
        self.assertEqual(parse(raw).model, "J9727A 2920-48G-PoE+")

    def test_model_is_not_guessed_from_other_fields_or_port_labels(self):
        raw = _raw(["1"], 'interface 1\n   name "JL256A Configuration Editor"\n   exit\n')
        raw.system_output += "  System Location : Chassis 2\n  Chassis Serial Number : JL256A\n"
        self.assertEqual(parse(raw).model, "")


class HpPortNameTests(unittest.TestCase):
    def test_interface_names_are_separate_from_vlan_names_and_follow_trunk_members(self):
        raw = _raw(["A1", "A2", "A3", "1/28-Trk1"], """interface a1-a2
   name "East wing"
   exit
vlan 10
   name "Users"
   untagged A1-A3
   exit
interface A3
   disable
   exit
interface 1/28
   name Uplink
   exit
interface trk1
   name "Core links"
   exit
""")
        data = parse(raw)
        self.assertEqual([(i.port, i.description) for i in data.interfaces], [
            ("A1", "East wing"), ("A2", "East wing"), ("A3", ""), ("1/28", "Uplink"),
        ])
        self.assertEqual(data.interfaces[0].untagged_vlan, "10 (Users)")
        self.assertEqual(data.lags[0].name, "Core links")

    def test_unrelated_names_and_impossible_ranges_never_rename_a_port(self):
        for config in ("interface 1\n!\nother section", "interface 1\nother section", "interface 1-5000"):
            with self.subTest(config=config):
                switch = parse(_raw(["1"], config + '\n   name "Other"\n   exit\n'))
                self.assertEqual(switch.interfaces[0].description, "")

    def test_comparison_reports_a_port_rename(self):
        def poll(hour, name):
            switch = parse(_raw(["A8"], f'interface A8\n   name "{name}"\n   exit\n'))
            switch.polled_at = datetime(2026, 12, 26, hour)
            return Poll([switch])

        result = compare_polls(poll(9, "East wing"), poll(10, "West wing"))
        self.assertEqual(
            [(port.port, port.changes) for port in result.switches[0].changed],
            [("A8", [Change("Description", "East wing", "West wing")])],
        )


class HpPortRangeTests(unittest.TestCase):
    def test_port_ranges_expand_for_every_numbering_style(self):
        for text, expected in [
            ("1-3,5", ["1", "2", "3", "5"]),
            ("A1-A3,Trk1", ["A1", "A2", "A3", "Trk1"]),
            ("Trk1-Trk2", ["Trk1", "Trk2"]),
            ("1/1-1/3,2/10", ["1/1", "1/2", "1/3", "2/10"]),
            ("1/9-1/11", ["1/9", "1/10", "1/11"]),
            ("1/A1-1/A2", ["1/A1", "1/A2"]),
        ]:
            with self.subTest(text=text):
                self.assertEqual(_expand_hp_port_range(text), expected)

    def test_unexpandable_ranges_keep_their_endpoints(self):
        # The ports in between are unknown, but one odd range must not
        # discard everything else collected from the switch.
        for text, expected in [
            ("1/47-2/2", ["1/47", "2/2"]),
            ("A1-B2", ["A1", "B2"]),
            ("uplink-core", ["uplink", "core"]),
        ]:
            with self.subTest(text=text):
                self.assertEqual(_expand_hp_port_range(text), expected)


class HpParserTests(unittest.TestCase):
    def test_ambiguous_mode_does_not_imply_a_regression(self):
        from pint_live.suspect import assess_ports

        raw = _raw(["A1"], "")
        baseline = Poll([parse(raw)])
        for mode in ("100FDx/1000FDx", "100HDx?", "10GigFDunknown"):
            with self.subTest(mode=mode):
                self.assertEqual(_split_mode(mode), (mode, ""))
                sample = _raw(["A1"], "")
                sample.interfaces_output = sample.interfaces_output.replace("1000FDx", mode)
                assessment, = assess_ports(Poll([parse(sample)]), baseline)
                self.assertEqual(assessment.state, "Unmeasured")

    def test_multigigabit_speeds_are_not_rounded_down(self):
        for mode, speed in [
            ("100FDx", "100M"), ("1000FDx", "1G"), ("2500FDx", "2.5G"),
            ("5000FDx", "5G"), ("10000FDx", "10G"), ("10GigFD", "10G"), ("40GigFD", "40G"),
            ("2500FDx*", "2.5G"),
        ]:
            with self.subTest(mode=mode):
                self.assertEqual(_split_mode(mode), (speed, "Full"))

    def test_marked_ports_and_empty_slots_are_listed_with_their_vlans_and_macs(self):
        raw = _raw([], "vlan 10\n   name \"USERS\"\n   untagged A8,E1,E3-E4\n   exit\n")
        raw.interfaces_output = '''
 Note: * indicates values dynamically overridden by RADIUS.

                           | Intrusion                           MDI  Flow Bcast
  Port         Type       | Alert     Enabled Status Mode       Mode Ctrl Limit
  ------------ ---------- + --------- ------- ------ ---------- ---- ---- -----
  A8*          SFP+SR     | No        Yes     Up     10GigFD    NA   off  0
  E1           100/1000T  | No        No      Down   1000FDx*   MDIX off  0
  E3                      | No        Yes     Down   .               off  0
  E4                      | No        Yes     Down                   off  0
'''
        raw.mac_table_output = "  aabbcc-112233 A8\n"
        data = parse(raw)
        self.assertEqual(
            [(i.port, i.link, i.speed, i.duplex, i.untagged_vlan) for i in data.interfaces],
            [
                ("A8", "Up", "10G", "Full", "10 (USERS)"),
                ("E1", "Disabled", "1G", "Full", "10 (USERS)"),
                ("E3", "Down", "", "", "10 (USERS)"),
                ("E4", "Down", "", "", "10 (USERS)"),
            ],
        )
        self.assertEqual([(m.port, m.mac) for m in data.mac_table], [("A8", "AABB.CC11.2233")])

    def test_macs_in_an_unknown_layout_are_reported(self):
        raw = _raw(["1"], "")
        raw.mac_table_output = "  001122-334455 1\n  Port 1: 00:11:22:33:44:66\n"
        self.assertEqual(
            parse(raw).warnings, ["show mac-address had 1 entry that could not be read"],
        )

    def test_stacked_switch_keeps_ports_and_vlans(self):
        config = (
            'vlan 1\n   name "DEFAULT_VLAN"\n   no untagged 1/1-1/2\n   untagged 2/1-2/2\n   exit\n'
            'vlan 10\n   name "USERS"\n   untagged 1/1-1/2\n   tagged 2/1-2/2\n   exit\n'
        )
        data = parse(_raw(["1/1", "1/2", "2/1", "2/2"], config))
        self.assertEqual(
            [(i.port, i.untagged_vlan, i.tagged_vlans) for i in data.interfaces],
            [
                ("1/1", "10 (USERS)", ""),
                ("1/2", "10 (USERS)", ""),
                ("2/1", "1 (DEFAULT_VLAN)", "10 (USERS)"),
                ("2/2", "1 (DEFAULT_VLAN)", "10 (USERS)"),
            ],
        )


TRUNK_CONFIG = """trunk 1/28,3/28 trk1 lacp
vlan 10
   name "USERS"
   untagged 1/1,Trk1
   exit
vlan 20
   name "VOICE"
   tagged trk1
   exit
"""


def _trunk_raw(config=TRUNK_CONFIG):
    raw = _raw(["1/1"], config)
    raw.interfaces_output += (
        "  1/28-Trk1    SFP+SR     | No        Yes     Up     10GigFD    NA   off  0\n"
        "  3/28-Trk1    SFP+SR     | No        Yes     Down   10GigFD    NA   off  0\n"
    )
    raw.mac_table_output = "  001122-334455     Trk1          20\n  001122-334466     1/1           10\n"
    return raw


class HpTrunkTests(unittest.TestCase):
    def _rows(self, switch):
        return [(row.port, row.link, row.untagged_vlan, row.tagged_vlans) for row in switch.ports_and_lags]

    def test_members_and_trunk_show_the_trunks_vlans_and_macs(self):
        switch = parse(_trunk_raw())
        self.assertEqual(self._rows(switch), [
            ("1/1", "Up", "10 (USERS)", ""),
            ("1/28", "Up", "10 (USERS)", "20 (VOICE)"),
            ("3/28", "Down", "10 (USERS)", "20 (VOICE)"),
            ("Trk1", "Up", "10 (USERS)", "20 (VOICE)"),
        ])
        trunk, = switch.lags
        self.assertEqual((trunk.lag_id, trunk.mode, trunk.members, trunk.member_states), (
            "1", "LACP", ["1/28", "3/28"], {"1/28": "Up", "3/28": "Down"},
        ))
        self.assertEqual([(mac.port, mac.vlan) for mac in switch.mac_table], [("Trk1", "20"), ("1/1", "10")])

    def test_members_are_found_without_the_trunk_in_the_configuration(self):
        switch = parse(_trunk_raw(config=""))
        self.assertEqual([row[0] for row in self._rows(switch)], ["1/1", "1/28", "3/28", "Trk1"])
        self.assertEqual(switch.lags[0].members, ["1/28", "3/28"])

    def test_poll_saved_before_trunks_were_read_opens_with_them(self):
        old = parse(_raw(["1/1"], TRUNK_CONFIG))
        old.lags = []
        old.interfaces += [InterfaceEntry("1/28-Trk1", "Up", "Connected", "Full", "10G", "", "")]
        old.polled_at = datetime(2026, 12, 1, 9, 0)
        with tempfile.TemporaryDirectory() as folder:
            switch, = load_poll(save_poll(Poll([old]), Path(folder) / "old.json")).switches
        self.assertEqual(self._rows(switch)[1:], [
            ("1/28", "Up", "10 (USERS)", "20 (VOICE)"), ("Trk1", "Up", "10 (USERS)", "20 (VOICE)"),
        ])


if __name__ == "__main__":
    unittest.main()
