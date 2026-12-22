import unittest
from types import SimpleNamespace

from pint_live.parsers.cisco_ios import parse


def _raw(config="", version=""):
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
    )


def _trunk_config(*expressions):
    return "interface GigabitEthernet1/0/1\n" + "".join(
        f" switchport trunk allowed vlan {expression}\n" for expression in expressions
    ) + "!\n"


class CiscoParserTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
