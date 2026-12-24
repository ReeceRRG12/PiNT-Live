import unittest
from types import SimpleNamespace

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
        raw.mac_table_output = "  001122-334455 A8\n"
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
        self.assertEqual([entry.port for entry in data.mac_table], ["A8"])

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


if __name__ == "__main__":
    unittest.main()
