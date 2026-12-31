import unittest

from pint_live.parsers import cisco_ios
from scripts.av_example import BOOTH, CORE, STAGE, booth, core, stage, sample


class IncompleteTablesTests(unittest.TestCase):
    def test_paging(self):
        from pint_live.core.polling import collection_warnings
        for text in ("Gi1 connected 42 full 1000\n--More--", "Gi1 connected 42 full 1000\n -- More -- "):
            self.assertTrue(collection_warnings({"show interfaces status":text}))
        self.assertFalse(collection_warnings({"show running-config":"description --More--"}))

    def test_refusals_worded_by_the_login_server(self):
        from pint_live.core.polling import collection_warnings
        for reply in ("Error - Authorization failed", "User lab is not authorized to run this command",
                      "Command not allowed", "This command requires a higher privilege level.",
                      "Error: command authorization failed", "% Not authorized"):
            for command in ("show running-config", "show mac-address"):
                with self.subTest(reply=reply, command=command):
                    self.assertEqual(collection_warnings({command: reply}), [f"{command} was refused"])
        config = "show running-config"
        self.assertEqual(collection_warnings({config: "Please contact the network team."}),
                         [f"{config} returned no configuration"])
        for reply in ("Current configuration:\n!\nend", "Running configuration:\n\n; J9773A Configuration Editor",
                      "hostname LAB", "vlan 1\n exit"):
            self.assertEqual(collection_warnings({config: reply}), [])

    def test_cisco_cut(self):
        from pint_live.collectors.cisco_ios import RawSwitchData
        raw = RawSwitchData("lab", interfaces_output="Gi1 connected trunk full 1000",
                            privilege_output="Current privilege level is 15",
                            running_config_output="Current configuration\ninterface Gi1\n switchport mode trunk\n!\n--More--")
        port, = cisco_ios.parse(raw).interfaces
        self.assertEqual((port.untagged_vlan,port.tagged_vlans), ("",""))

    def test_finished_block(self):
        from pint_live.collectors.cisco_ios import RawSwitchData
        raw = RawSwitchData("lab", interfaces_output="Gi1 connected trunk full 1000",
                            privilege_output="Current privilege level is 15",
                            running_config_output="Current configuration\ninterface Gi1\n switchport mode trunk\n!\ninterface Gi2\n")
        self.assertEqual(cisco_ios.parse(raw).interfaces[0].untagged_vlan, "1")

    def test_empty_inventory(self):
        from pint_live.core.polling import collection_warnings
        for command in ("show version", "show system", "show vlan brief", "show mac address-table", "show mac-address"):
            self.assertTrue(collection_warnings({command: ""}), command)
        self.assertFalse(collection_warnings({"show lag": ""}))

    def test_paged_table_cannot_confirm_partial_vlan_numbers(self):
        for host, replies, config in (
            (STAGE, stage(True), "interface Gi1/0/3\n switchport trunk allowed vlan 2"),
            (CORE, core(True), "vlan 2 by port\n tagged lag 6"),
            (BOOTH, booth(True), "vlan 2\n   tagged 1"),
        ):
            with self.subTest(host=host):
                replies["show running-config"] = config + "\n--More--"
                switch, = sample(replies={host: replies}, selected=[host]).switches
                self.assertTrue(any("page break" in s for s in switch.warnings))
                self.assertFalse(any(x.tagged_vlans for x in switch.ports_and_lags))

    def test_paged_fastiron_config_cannot_turn_a_tagged_pvid_into_untagged_membership(self):
        from pint_live.collectors.ruckus import RawSwitchData
        from pint_live.core.polling import collection_warnings
        from pint_live.parsers.ruckus import parse

        for ending in ("\n", "\r", "\r\n"):
            with self.subTest(ending=ending):
                config = ending.join(["vlan 42 by port", " tagged ethe 1/1/9", " -- More -- "])
                raw = RawSwitchData("lab", running_config_output=config,
                                    interfaces_output="1/1/9 Up Forward Full 1G None Yes 42 0 0200.0000.0001")
                data = parse(raw)
                port, = data.interfaces
                self.assertEqual((port.pvid, port.untagged_vlan, port.tagged_vlans), ("42", "", ""))
                self.assertEqual(data.raw_outputs["show running-config"], config)
                self.assertTrue(any("page break" in text for text in collection_warnings(data.raw_outputs)))
