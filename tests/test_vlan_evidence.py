"""Exercise per-end evidence without contacting a switch."""

import unittest

from pint_live.av.topology import grouped_ports
from pint_live.models import InterfaceEntry, LagEntry, ParsedSwitchData, VlanEntry
from pint_live.vlan_evidence import describe


class VlanEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.port = InterfaceEntry("Gi1/0/1", "Up", "Forward", "Full", "1G", "Yes", "1",
                                   untagged_vlan="1 (Native)", tagged_vlans="20 (Users), 30 (AV)")
        self.switch = ParsedSwitchData("192.0.2.1", interfaces=[self.port],
                                       vlans=[VlanEntry("20", "Users"), VlanEntry("30", "AV")])

    def read(self, vid="20", selected=""):
        end, = grouped_ports(self.switch)
        return describe(end, vid, selected)

    def test_access_tagged_and_explicit_exclusion(self):
        self.assertEqual(self.read().membership, "Tagged")
        self.assertEqual(self.read("1").membership, "Untagged")
        self.assertEqual(self.read("2").membership, "Excluded")
        self.port.tagged_vlans = ""
        self.assertEqual(self.read().membership, "Unknown")
        self.port.tagged_vlans = "None"
        self.assertEqual(self.read().membership, "Excluded")
        self.switch.warnings.append("show running-config was cut short")
        self.assertEqual(self.read().membership, "Unknown")

    def test_labels_are_not_additional_vlan_ids(self):
        self.port.tagged_vlans = "30 (AV, 20 (old))"
        self.assertEqual(self.read().membership, "Excluded")
        for tags in ("30, incomplete", "30 (AV", "All except ", "All except 30, 4x", "30, 5000"):
            with self.subTest(tags=tags):
                self.port.tagged_vlans = tags
                self.assertEqual(self.read().membership, "Unknown")

    def test_ios_native_can_be_pruned_and_all_does_not_prove_existence(self):
        self.switch.av.vendor = "Cisco IOS"
        self.port.pvid = ""
        self.port.untagged_vlan = "20 (Users)"
        self.port.tagged_vlans = "All (1-4094)"
        self.assertEqual(self.read().membership, "Untagged")
        self.assertEqual(self.read("30").membership, "Tagged")
        self.assertEqual(self.read("55").membership, "Unknown")
        self.port.tagged_vlans = "All except 20 (Users)"
        self.assertEqual(self.read().membership, "Excluded")
        self.assertEqual(self.read().native, "20")
        self.port.tagged_vlans = ""
        self.assertEqual(self.read().membership, "Unknown")

    def test_pvid_alone_does_not_reintroduce_a_suppressed_untagged_vlan(self):
        self.port.untagged_vlan = ""
        self.port.tagged_vlans = "20"
        evidence = self.read()
        self.assertIn("PVID 1", evidence.detail)
        self.assertEqual(evidence.native, "")
        self.assertEqual(evidence.membership, "Tagged")
        self.assertNotEqual(self.read("1").membership, "Untagged")
        self.port.untagged_vlan = "99"
        self.assertEqual(self.read().membership, "Conflict")
        self.assertFalse(self.read().native)

    def test_voice_vlan_and_unknown_forwarding(self):
        self.port.voice_vlan = "20 (Users)"
        self.port.tag, self.port.tagged_vlans = "No", ""
        self.assertEqual(self.read().membership, "Tagged")
        for raw in ("Up", "", "Learning", "Monitoring"):
            self.port.state = raw
            self.assertEqual(self.read().state, "Unknown")
        self.port.state = "Connected"       # All that a Cisco or HP poll can say.
        self.assertEqual(self.read().state, "Connected")
        self.port.state = "Discarding"
        self.assertEqual(self.read().state, "Blocked")
        self.port.link, self.port.state = "Down", "Down"
        self.assertEqual(self.read().state, "Down")
        self.port.state = "Forward"
        self.assertEqual(self.read().state, "Conflict")

    def test_access_port_in_another_vlan_is_excluded(self):
        self.port.tag, self.port.tagged_vlans = "No", ""
        self.port.untagged_vlan, self.port.pvid = "30 (AV)", "30"
        self.port.voice_vlan = ""
        self.assertEqual(self.read().membership, "Excluded")
        self.assertEqual(self.read("30").membership, "Untagged")
        self.port.voice_vlan = None         # IOS may still carry VLAN 20 for phones.
        self.assertEqual(self.read().membership, "Unknown")
        self.port.port = "1/1/1"            # Ruckus and HP have no such setting to miss.
        self.assertEqual(self.read().membership, "Excluded")
        self.port.pvid = self.port.tag = ""     # HP reports neither.
        self.assertEqual(self.read().membership, "Excluded")
        self.switch.warnings.append("show running-config was cut short")
        self.assertEqual(self.read().membership, "Unknown")

    def test_a_complete_configuration_can_show_there_is_no_native_vlan(self):
        self.port.port, self.port.untagged_vlan = "1/2/1", ""
        for pvid, tag in (("N/A", "Yes"), ("None", "Yes"), ("", "")):      # HP reports neither.
            with self.subTest(pvid=pvid):
                self.port.pvid, self.port.tag = pvid, tag
                self.assertEqual(self.read().membership, "Tagged")
                self.assertTrue(self.read().no_native)
        self.port.pvid = "1"                # The switch names one, the configuration does not.
        self.assertFalse(self.read().no_native)
        self.port.pvid = "N/A"
        self.switch.warnings.append("show running-config was cut short")
        self.assertFalse(self.read().no_native)

    def test_bundle_without_its_own_vlans_needs_members_that_agree(self):
        lag = self.bundle()
        lag.interface = lag.link = lag.state = lag.untagged_vlan = lag.tagged_vlans = ""
        lag.members = ["1/2/1", "1/2/2"]
        for entry, name in zip(self.switch.interfaces, lag.members):
            entry.port, entry.tag, entry.pvid, entry.tagged_vlans = name, "Yes", "N/A", "20 (Users), 30 (AV)"
        evidence = self.read()
        self.assertEqual((evidence.membership, evidence.state, evidence.no_native, evidence.warning),
                         ("Tagged", "Forwarding", True, ""))
        self.assertIn("VLANs reported by all members", evidence.detail)
        self.switch.interfaces[1].tagged_vlans = "30 (AV)"
        self.assertEqual(self.read().membership, "Unknown")

    def bundle(self):
        self.port.untagged_vlan = self.port.tagged_vlans = self.port.pvid = ""
        self.switch.interfaces.append(InterfaceEntry("Gi1/0/2", "Up", "Forward", "", "", "", ""))
        lag = LagEntry("3", interface="Po3", members=["Gi1/0/1", "Gi1/0/2"],
                       link="Up", state="Forward", untagged_vlan="1", tagged_vlans="20, 30")
        self.switch.lags.append(lag)
        return lag

    def test_selected_member_keeps_parent_vlan_source_and_own_blocking(self):
        self.bundle()
        self.port.state = "Blocking"
        evidence = self.read(selected="GigabitEthernet1/0/1")
        self.assertEqual((evidence.membership, evidence.native, evidence.state), ("Tagged", "1", "Blocked"))
        self.assertIn("parent Po3", evidence.detail)
        self.assertIn("Blocking", evidence.detail)
        combined = self.read()
        self.assertEqual(combined.state, "Forwarding")
        self.assertIn("Blocked member Gi1/0/1", combined.warning)
        self.assertIn("Gi1/0/2", combined.detail)

    def test_selected_member_without_parent_vlan_data(self):
        lag = self.bundle()
        lag.untagged_vlan, lag.tagged_vlans = "", ""
        self.port.tagged_vlans = "20"
        self.assertEqual(self.read().membership, "Unknown")
        # An allowed list on an IOS trunk does not tell us which VLAN is native.
        uncertain = self.read(selected=self.port.port)
        self.assertEqual(uncertain.membership, "Unknown")
        self.assertIn("native setting unknown", uncertain.detail)
        self.port.untagged_vlan = "1"
        evidence = self.read(selected=self.port.port)
        self.assertEqual(evidence.membership, "Tagged")
        self.assertNotIn("VLAN evidence from parent", evidence.detail)
        lag.state = "Blocking"
        selected = self.read(selected=self.port.port)
        self.assertIn("Parent bundle Po3 · Blocked", selected.warning)

    def test_a_member_need_not_repeat_the_native_vlan_of_its_bundle(self):
        lag = self.bundle()
        self.switch.av.vendor = "Cisco IOS"
        for entry in self.switch.interfaces:
            entry.tag, entry.tagged_vlans = "Yes", "20, 30"
        self.assertEqual((self.read().membership, self.read().native, self.read().warning), ("Tagged", "1", ""))
        self.port.untagged_vlan = "99"
        self.assertEqual(self.read().membership, "Conflict")
        self.port.untagged_vlan = lag.untagged_vlan = ""
        self.assertIn("native setting unknown", self.read().warning)

    def test_missing_member_and_disagreeing_states(self):
        lag = self.bundle()
        lag.members.append("Gi1/0/3")
        self.assertIn("Incomplete bundle", self.read().warning)
        lag.member_states["Gi1/0/1"] = "Down"
        self.assertEqual(self.read(selected="Gi1/0/1").state, "Conflict")
        self.assertIn("bundle reports Down", self.read().detail)
        self.assertEqual(self.read(selected="Gi1/0/3").membership, "Unknown")

    def test_parent_and_member_membership_disagree(self):
        self.bundle()
        self.port.tagged_vlans = "30"
        self.assertEqual(self.read().membership, "Conflict")
        self.port.tagged_vlans = "20"
        self.port.untagged_vlan = "99"
        self.assertEqual(self.read().membership, "Conflict")
        self.assertFalse(self.read().native)
