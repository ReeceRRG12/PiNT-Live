import unittest
from types import SimpleNamespace

from pint_live.parsers.cisco_ios import parse


def _raw(config="", version="", privilege="Current privilege level is 15"):
    return SimpleNamespace(
        host="192.0.2.1",
        version_output=version,
        interfaces_output=(
            "Port      Name               Status       Vlan       Duplex  Speed Type\n"
            "Gi1/0/1   UPLINK             connected    trunk        full   1000 10/100/1000BaseTX\n"
            "Gi1/0/2                      notconnect   20           auto   auto 10/100/1000BaseTX\n"
        ),
        mac_table_output="   20    aabb.cc11.2233    DYNAMIC     Gi1/0/2\n",
        running_config_output=config,
        privilege_output=privilege,
    )


def _trunk_config(*expressions):
    return "interface GigabitEthernet1/0/1\n" + "".join(
        f" switchport trunk allowed vlan {expression}\n" for expression in expressions
    ) + "!\n"


class CiscoParserTests(unittest.TestCase):
    def test_voice_vlan_is_separate_from_access_and_trunk_vlans(self):
        for command, expected in [
            ("switchport voice vlan 30", "30 (PHONES)"),
            ("switchport voice vlan 31", "31"),
            ("switchport voice vlan name PHONES", "30 (PHONES)"),
            ("switchport voice vlan DOT1P", "dot1p"),
            ("switchport voice vlan untagged", "untagged"),
            ("switchport voice vlan none", "none"),
            ("switchport voice vlan 30\n no switchport voice vlan", ""),
            ("switchport voice vlan 0", None),
            ("switchport voice vlan 4095", None),
            ("switchport voice vlan 31x", None),
            ("description switchport voice vlan 30", ""),
        ]:
            with self.subTest(command=command):
                raw = _raw("vlan 30\n name PHONES\n!\n"
                           "interface GigabitEthernet1/0/1\n switchport voice vlan 30\n!\n"
                           "interface GigabitEthernet1/0/2\n switchport access vlan 20\n"
                           f" {command}\n!\nend\n")
                trunk, access = parse(raw).interfaces
                self.assertIsNone(trunk.voice_vlan)
                self.assertEqual((access.untagged_vlan, access.tagged_vlans, access.voice_vlan),
                                 ("20", "", expected))

    def test_named_voice_vlan_must_resolve_to_one_known_vlan(self):
        for name, expected in [("VLAN0030", "30"), ("VOICE", "31 (VOICE)"), ("GUEST", None), ("VLAN0040", None)]:
            with self.subTest(name=name):
                raw = _raw(f"interface GigabitEthernet1/0/2\n switchport voice vlan name\t{name}\n!\nend")
                raw.vlans_output = "30 VLAN0030 active\n31 VOICE active\n32 GUEST active\n33 GUEST active\n"
                self.assertEqual(parse(raw).interfaces[1].voice_vlan, expected)

    def test_voice_settings_need_a_finished_access_port_block(self):
        header = "interface GigabitEthernet1/0/2\n switchport voice vlan "
        for suffix, status in [("3", "20"), ("30\n!\nend", "routed")]:
            with self.subTest(suffix=suffix):
                raw = _raw(header + suffix)
                raw.interfaces_output = f"Gi1/0/2 connected {status} full 1000\n"
                self.assertIsNone(parse(raw).interfaces[0].voice_vlan)

    def test_hardware_model_is_not_taken_from_software_banner(self):
        for banner, hardware, firmware, model in [
            (
                "Cisco IOS Software, C2960X Software, Version 15.2(7)E4, RELEASE SOFTWARE (fc2)",
                "cisco WS-C2960X-48FPS-L (APM86XXX) processor (revision H0) with 524288K bytes of memory.",
                "15.2(7)E4", "WS-C2960X-48FPS-L",
            ),
            (
                "Cisco IOS XE Software, Version 17.09.04a",
                "cisco C9200L-48P-4X (ARM64) processor (revision 1) with 793732K/6147K bytes of memory.",
                "17.09.04a", "C9200L-48P-4X",
            ),
        ]:
            with self.subTest(model=model):
                data = parse(_raw(version=f"{banner}\nSwitch01 uptime is 2 weeks\n{hardware}\n"))
                self.assertEqual(data.model, model)
                self.assertEqual(data.firmware, firmware)
                self.assertEqual(data.hostname, "Switch01")

    def test_software_only_output_does_not_invent_a_hardware_model(self):
        data = parse(_raw(version="Cisco IOS Software, C2960X Software, Version 15.2(7)E4\n"))
        self.assertEqual(data.model, "")

    def test_port_names_filling_or_mimicking_columns_keep_their_ports(self):
        # IOS truncates names to 18 characters, leaving one space before Status.
        for name, status, link in [
            ("ABCDEFGHIJKLMNOPQR", "connected", "Up"),
            ("Reception desk PC1", "notconnect", "Down"),
            ("LAB not connected!", "err-disabled", "Disabled"),
            ("Spare disabled por", "connected", "Up"),
            ("was connected", "notconnect", "Down"),
            ("connected", "disabled", "Disabled"),
            ("", "connected", "Up"),
        ]:
            with self.subTest(name=name, status=status):
                raw = _raw()
                raw.interfaces_output = (
                    f"{'Gi1/0/1':<9} {name:<18} {status:<12} {'20':<10} a-full a-1000 10/100/1000BaseTX\n"
                )
                self.assertEqual(
                    [(i.port, i.description, i.link, i.pvid, i.duplex, i.speed)
                     for i in parse(raw).interfaces],
                    [("Gi1/0/1", name, link, "20", "A-full", "a-1000")],
                )

    def test_monitoring_and_suspended_ports_keep_their_status_and_vlan(self):
        raw = _raw()
        raw.interfaces_output = (
            "Gi1/0/1   Mirror port     monitoring  10     a-full a-1000 10/100/1000BaseTX\n"
            "Gi1/0/2                   suspended   trunk  auto   auto   10/100/1000BaseTX\n"
            "Gi1/0/3   monitoring      connected   30     a-full a-1000 10/100/1000BaseTX\n"
        )
        self.assertEqual(
            [(i.port, i.description, i.link, i.state, i.tag, i.untagged_vlan) for i in parse(raw).interfaces],
            [
                ("Gi1/0/1", "Mirror port", "Up", "Monitoring", "No", "10"),
                ("Gi1/0/2", "", "Down", "Suspended", "Yes", ""),
                ("Gi1/0/3", "monitoring", "Up", "Connected", "No", "30"),
            ],
        )

    def _trunk_port(self, port, config):
        raw = _raw(config)
        raw.interfaces_output = f"{port:<9} {'':<18} connected    trunk      a-full a-1000\n"
        interface = parse(raw).interfaces[0]
        return interface.untagged_vlan, interface.tagged_vlans

    def test_every_interface_type_is_matched_to_its_configuration(self):
        for port, name in [
            ("Po1", "Port-channel1"),
            ("Fa0/1", "FastEthernet0/1"),
            ("Gi1/0/1", "GigabitEthernet1/0/1"),
            ("Tw1/0/1", "TwoGigabitEthernet1/0/1"),
            ("Fi1/0/1", "FiveGigabitEthernet1/0/1"),
            ("Te1/1/1", "TenGigabitEthernet1/1/1"),
            ("Twe1/0/1", "TwentyFiveGigE1/0/1"),
            ("Fif1/0/1", "FiftyGigE1/0/1"),
            ("Fou1/0/1", "FourHundredGigE1/0/1"),
            ("Ap1/0/1", "AppGigabitEthernet1/0/1"),
        ]:
            with self.subTest(name=name):
                config = (
                    f"interface {name}\n switchport trunk native vlan 99\n"
                    " switchport trunk allowed vlan 10,20\n!\n"
                )
                self.assertEqual(self._trunk_port(port, config), ("99", "10, 20"))

    def test_trunk_defaults_need_a_readable_configuration(self):
        header = "interface GigabitEthernet1/0/1\n switchport mode trunk\n"
        for config, expected in [
            (header + "!\n", ("1", "All (1-4094)")),
            (header + " switchport trunk allowed vlan 10\n!\n", ("1", "10")),
            (header + " switchport trunk allowed vlan 10-\n!\n", ("1", "")),
            ("", ("", "")),
            ("% Invalid input detected at '^' marker.\n", ("", "")),
        ]:
            with self.subTest(config=config):
                self.assertEqual(self._trunk_port("Gi1/0/1", config), expected)

    def test_unconfirmed_privilege_never_grants_default_vlans(self):
        config = "interface GigabitEthernet1/0/1\n description switchport trunk native vlan 99\n!\nend"
        for reply in ("", "% Authorization failed", "Current privilege level is 150",
                      "Current privilege level is 15\nCurrent privilege level is 1", "Level 15"):
            with self.subTest(reply=reply):
                switch = parse(_raw(config, privilege=reply))
                trunk = switch.interfaces[0]
                self.assertEqual((trunk.untagged_vlan, trunk.tagged_vlans), ("", ""))
                self.assertTrue(switch.warnings[0].startswith("show running-config"))
                self.assertIn("privilege level unknown", switch.warnings[0])
                self.assertEqual(switch.raw_outputs["show privilege"], reply)

    def test_restricted_trunk_needs_a_visible_starting_list_for_add_and_remove(self):
        for commands, expected in [
            (("add 10",), ""), (("remove 20",), ""), (("10", "add 20"), "10, 20"),
            (("10,20", "remove 20"), "10"), (("except 20",), "All except 20"),
            (("all",), "All (1-4094)"), (("none",), "None"),
        ]:
            with self.subTest(commands=commands):
                raw = _raw(_trunk_config(*commands), privilege="Current privilege level is 14")
                trunk = parse(raw).interfaces[0]
                self.assertEqual((trunk.untagged_vlan, trunk.tagged_vlans), ("", expected))

    def test_restricted_login_keeps_visible_native_access_and_voice_vlans(self):
        for line, voice in [("", None), (" switchport voice vlan 40\n", "40")]:
            with self.subTest(line=line):
                raw = _raw("interface Gi1/0/1\n switchport trunk native vlan 99\n!\n"
                           f"interface Gi1/0/2\n{line}!\nend", privilege="Current privilege level is 1")
                trunk, access = parse(raw).interfaces
                self.assertEqual((trunk.untagged_vlan, trunk.tagged_vlans), ("99", ""))
                self.assertEqual((access.untagged_vlan, access.voice_vlan), ("20", voice))

    def test_full_description_replaces_the_truncated_status_name(self):
        full = "Reception desk PC1 patched to panel B port 14"
        raw = _raw(f"interface GigabitEthernet1/0/1\n description {full}\n!\n")
        raw.interfaces_output = f"Gi1/0/1   {full[:18]} connected    20         a-full a-1000\n"
        self.assertEqual(parse(raw).interfaces[0].description, full)

    def test_add_remove_ranges_preserve_prior_list_and_vlan_names(self):
        config = (
            "vlan 10\n name USERS\n!\nvlan 20\n name SERVERS\n!\n"
            + _trunk_config("10,20-22", "add 21,30-32", "remove 22,31-32")
            + "interface GigabitEthernet1/0/2\n description SERVER\n switchport access vlan 20\n!\n"
        )
        data = parse(_raw(config))
        self.assertEqual(data.interfaces[0].tagged_vlans, "10 (USERS), 20 (SERVERS), 21, 30")
        self.assertEqual(data.interfaces[0].description, "UPLINK")
        self.assertEqual(data.interfaces[1].description, "SERVER")
        self.assertEqual(data.interfaces[1].untagged_vlan, "20 (SERVERS)")
        self.assertEqual(data.mac_table[0].mac, "AABB.CC11.2233")

    def test_commands_apply_in_order_including_default_all(self):
        cases = [
            (("add 10-20",), "All (1-4094)"),
            (("remove 10-12",), "All except 10, 11, 12"),
            (("10-12", "add 20", "30,40"), "30, 40"),
            (("none", "add 10-12", "remove 11"), "10, 12"),
            (("10-12", "all", "remove 20"), "All except 20"),
            (("10-12", "except 20-22", "add 21", "remove 30"), "All except 20, 22, 30"),
            (("10-12", "none"), "None"),
            (("10-12", "remove 10-12"), "None"),
            (("none", "add 4093-4094,1"), "1, 4093, 4094"),
        ]
        for commands, expected in cases:
            with self.subTest(commands=commands):
                self.assertEqual(parse(_raw(_trunk_config(*commands))).interfaces[0].tagged_vlans, expected)

    def test_no_command_restores_all_vlans(self):
        config = (
            "interface GigabitEthernet1/0/1\n"
            " switchport trunk allowed vlan 10-20\n"
            " no switchport trunk allowed vlan\n!\n"
        )
        self.assertEqual(parse(_raw(config)).interfaces[0].tagged_vlans, "All (1-4094)")

    def test_malformed_vlan_lines_preserve_previous_list_and_ports(self):
        for invalid in ["add", "add 10-", "10-2", "0", "4095", "1-999999999", "10,bad", "except none"]:
            with self.subTest(invalid=invalid):
                data = parse(_raw(_trunk_config("20", invalid)))
                self.assertEqual(len(data.interfaces), 2)
                self.assertEqual(data.interfaces[0].tagged_vlans, "20")

    def test_config_is_kept_per_interface(self):
        config = (
            _trunk_config("none", "add 10-12")
            + "interface GigabitEthernet1/0/2\n switchport trunk allowed vlan 20\n!\n"
        )
        raw = _raw(config)
        raw.interfaces_output = raw.interfaces_output.replace("notconnect   20", "connected    trunk")
        data = parse(raw)
        self.assertEqual(data.interfaces[0].tagged_vlans, "10, 11, 12")
        self.assertEqual(data.interfaces[1].tagged_vlans, "20")

    def test_inactive_trunk_allowed_list_is_ignored_on_access_and_routed_ports(self):
        for status_vlan in ("20", "routed"):
            with self.subTest(status_vlan=status_vlan):
                raw = _raw(
                    "interface GigabitEthernet1/0/2\n"
                    " switchport trunk allowed vlan 10,20\n!\n"
                )
                raw.interfaces_output = raw.interfaces_output.replace(
                    "notconnect   20", f"connected    {status_vlan}",
                )
                self.assertEqual(parse(raw).interfaces[1].tagged_vlans, "")

    def test_trunk_native_vlan_ignores_inactive_access_configuration(self):
        config = (
            "vlan 20\n name NATIVE\n!\n"
            "interface GigabitEthernet1/0/1\n"
            " switchport access vlan 10\n"
            " switchport trunk native vlan 20\n"
            " switchport mode trunk\n!\n"
        )
        self.assertEqual(parse(_raw(config)).interfaces[0].untagged_vlan, "20 (NATIVE)")

    def test_a_trunk_that_is_down_is_not_read_as_an_access_port(self):
        """Some models list its access VLAN until it connects."""
        trunk = ("interface GigabitEthernet1/0/2\n switchport trunk allowed vlan 10,30\n switchport mode trunk\n")
        for status in ("notconnect", "disabled", "err-disabled"):
            with self.subTest(status=status):
                raw = _raw(trunk + "!\nend")
                raw.interfaces_output = raw.interfaces_output.replace("notconnect ", status + " ")
                port = parse(raw).interfaces[1]
                self.assertEqual((port.tag, port.pvid, port.untagged_vlan, port.tagged_vlans), ("Yes", "", "1", "10, 30"))
        cut = parse(_raw(trunk)).interfaces[1]
        self.assertEqual((cut.tag, cut.untagged_vlan, cut.tagged_vlans), ("Yes", "", ""))
        raw.interfaces_output = raw.interfaces_output.replace("err-disabled", "connected")
        self.assertEqual(parse(raw).interfaces[1].untagged_vlan, "20", "a connected port shows the mode it uses")
        access = parse(_raw(trunk.replace("mode trunk", "mode access") + "!\nend")).interfaces[1]
        self.assertEqual((access.tag, access.untagged_vlan, access.tagged_vlans), ("No", "20", ""))

    def test_status_access_vlan_survives_missing_or_inactive_configuration(self):
        for config in (
            "",
            "interface GigabitEthernet1/0/2\n switchport trunk native vlan 10\n!\n",
        ):
            with self.subTest(config=config):
                data = parse(_raw("vlan 20\n name USERS\n!\n" + config))
                self.assertEqual(data.interfaces[1].untagged_vlan, "20 (USERS)")

    def test_routed_port_does_not_receive_stale_switchport_vlan(self):
        raw = _raw(
            "interface GigabitEthernet1/0/2\n"
            " switchport access vlan 20\n"
            " switchport trunk native vlan 10\n"
            " no switchport\n!\n"
        )
        raw.interfaces_output = raw.interfaces_output.replace("notconnect   20", "connected    routed")
        self.assertEqual(parse(raw).interfaces[1].untagged_vlan, "")


class CiscoMacTableTests(unittest.TestCase):
    """Each model lays this table out differently. The addresses are made up."""

    def _parse(self, table):
        raw = _raw()
        raw.mac_table_output = table
        data = parse(raw)
        return [(entry.vlan, entry.mac, entry.entry_type, entry.port) for entry in data.mac_table], data.warnings

    def test_every_known_layout_gives_the_port(self):
        for layout, table, expected in [
            ("fixed switches", """
Vlan    Mac Address       Type        Ports
----    -----------       --------    -----
 All    0100.0ccc.cccc    STATIC      CPU
 All    0011.2233.4400    STATIC      CPU
  20    aabb.cc11.2233    DYNAMIC     Gi1/0/3
  20    aabb.cc11.2234    STATIC      Drop
""", [("20", "AABB.CC11.2233", "Dynamic", "Gi1/0/3")]),
            ("Catalyst 6500", """
Legend: * - primary entry
        R - router's gateway mac address entry
      vlan   mac address    type   learn    age                 ports
-----+----+---------------+-------+-----+----------+-----------------------------
 *       20 aabb.cc11.2233  dynamic  Yes        5     Po1
   R     20 0011.2233.4400   static   No       -      Router
         30 aabb.cc11.2234  dynamic  Yes      280     Te1/1/9
""", [("20", "AABB.CC11.2233", "Dynamic", "Po1"), ("30", "AABB.CC11.2234", "Dynamic", "Te1/1/9")]),
            ("Catalyst 4500", """
Unicast Entries
 vlan     mac address     type        protocols               port
---------+---------------+--------+---------------------+-------------------------
  20      aabb.cc11.2233   dynamic ip,ipx,assigned,other Port-channel15
  20      aabb.cc11.2234   dynamic ip,ipv6 GigabitEthernet1/48
  20      0011.2233.4400    static ip,ipx,assigned,other Switch
Multicast Entries
 vlan     mac address     type    ports
---------+---------------+-------+--------------------------------------------
  20      ffff.ffff.ffff   system Gi1/1,Gi1/2,Gi1/3,Gi1/4,Gi1/5,Gi1/6
                                  Gi1/7,Po15,Switch
""", [("20", "AABB.CC11.2233", "Dynamic", "Po15"), ("20", "AABB.CC11.2234", "Dynamic", "Gi1/48")]),
            ("older models", """
Destination Address  Address Type  VLAN  Destination Port
-------------------  ------------  ----  --------------------
aabb.cc11.2233       Dynamic         20  FastEthernet0/3
""", [("20", "AABB.CC11.2233", "Dynamic", "Fa0/3")]),
        ]:
            with self.subTest(layout=layout):
                self.assertEqual(self._parse(table), (expected, []))

    def test_entry_repeated_for_each_forwarding_engine_is_listed_once(self):
        row = "      20 aabb.cc11.2233  dynamic  Yes      160     Po1\n"
        entries, _ = self._parse(row + "*" + row[1:] + row.replace(" 20 ", " 30 "))
        self.assertEqual([(vlan, port) for vlan, _, _, port in entries], [("20", "Po1"), ("30", "Po1")])

    def test_static_entry_for_several_ports_is_listed_on_each(self):
        entries, _ = self._parse("  20    02bf.0a01.0a14    STATIC      Gi1/0/1 Gi1/0/2\n")
        self.assertEqual([port for *_, port in entries], ["Gi1/0/1", "Gi1/0/2"])

    def test_unknown_layout_is_reported_rather_than_left_blank(self):
        entries, warnings = self._parse(
            "  20    aabb.cc11.2233    DYNAMIC     Gi1/0/3\n"
            "  20    aabb.cc11.2234    DYNAMIC     -\n  20    aabb.cc11.2235    DYNAMIC     ?\n"
        )
        self.assertEqual(len(entries), 1)
        self.assertEqual(warnings, ["show mac address-table had 2 entries that could not be read"])


class CiscoVlanNameTests(unittest.TestCase):
    TABLE = """
VLAN Name                             Status    Ports
---- -------------------------------- --------- -------------------------------
1    default                          active    Gi1/0/3, Gi1/0/4
10   USERS                            active    Gi1/0/5
20   Not active yet                   active
30   VLAN0030                         active
40   GUEST                            act/lshut
50   OLD                              suspended
1002 fddi-default                     act/unsup
"""

    def _vlans(self, config, table=""):
        raw = _raw(config)
        raw.vlans_output = table
        data = parse(raw)
        return data, {vlan.vlan_id: vlan.name for vlan in data.vlans}

    def test_names_missing_from_the_configuration_come_from_the_vlan_table(self):
        # A VTP server or client leaves every VLAN out of its configuration.
        data, vlans = self._vlans(_trunk_config("10,20,30,40"), self.TABLE)
        self.assertEqual(vlans, {
            "1": "default", "10": "USERS", "20": "Not active yet", "30": "", "40": "GUEST", "50": "OLD",
        })
        self.assertEqual(data.interfaces[0].untagged_vlan, "1 (default)")
        self.assertEqual(
            data.interfaces[0].tagged_vlans, "10 (USERS), 20 (Not active yet), 30, 40 (GUEST)",
        )
        self.assertEqual(data.interfaces[1].untagged_vlan, "20 (Not active yet)")

    def test_configuration_supplies_what_the_vlan_table_does_not(self):
        config = "vlan 10\n name STAFF\n!\nvlan 60-62,70\n!\nvlan internal allocation policy ascending\n!\n"
        for table, expected in [
            ("", {"10": "STAFF", "60": "", "61": "", "62": "", "70": ""}),
            ("% Invalid input detected at '^' marker.", {"10": "STAFF", "60": "", "61": "", "62": "", "70": ""}),
            ("10   USERS                            active\n",
             {"10": "STAFF", "60": "", "61": "", "62": "", "70": ""}),
        ]:
            with self.subTest(table=table):
                self.assertEqual(self._vlans(config, table)[1], expected)


if __name__ == "__main__":
    unittest.main()
