"""Synthetic LLDP detail from FastIron and IOS patterns. No switch access."""

import unittest

from pint_live.parsers.lldp_med import parse_med


_FASTIRON = """Local port: 1/1/4
  Neighbor: 0200.0000.0004, TTL 90 seconds
    + System capabilities : bridge, telephone
    + MED capabilities: capabilities, networkPolicy, extendedPD
      MED device type : Endpoint Class III
    + MED Network Policy
      Application Type : Voice
      Policy Flags : Known Policy, Tagged
      VLAN ID : 24
      L2 Priority : 5
      DSCP Value : 46
    + MED Extended Power via MDI
      Power Type : PD device
      Power Source : Unknown Power Source
      Power Priority : High (2)
      Power Value : 5.3 watts (PSE equivalent: 5800 mWatts)
    + MED Serial number : "DO-NOT-COPY"
    + MED Location ID
      CA Value : "Private"
"""

_CISCO = """Local Intf: Gi1/0/6
Port id: 020000000006:P1
Vlan ID: 99
MED Information:
   MED Codes:
   Serial number: DO-NOT-COPY
   Capabilities: NP, PD, IN
   Device type: Endpoint Class II
   Network Policy(Voice): VLAN 45, tagged, Layer-2 priority: 5, DSCP: 46
   Network Policy(Voice Signal): VLAN 45, untagged, Layer-2 priority: 2, DSCP: 24
   PD device, Power source: Unknown, Power Priority: High, Wattage: 7.8
   Location - not advertised
"""


class MedTests(unittest.TestCase):
    def test_fastiron_uses_only_advertised_fields(self):
        self.assertEqual(parse_med(iter(_FASTIRON.splitlines())), {
            "med_device": "Endpoint Class III", "med_policy": "Voice VLAN 24 tagged, L2 5, DSCP 46",
            "med_power": "PD 5.3 W",
        })

    def test_cisco_keeps_voice_and_signalling_separate(self):
        self.assertEqual(parse_med(_CISCO.splitlines(), cisco=True), {
            "med_device": "Endpoint Class II", "med_power": "PD 7.8 W",
            "med_policy": "Voice VLAN 45 tagged, L2 5, DSCP 46 · Voice Signal VLAN 45 untagged, L2 2, DSCP 24",
        })

    def test_no_med_no_fallback_to_port_vlan_or_standard_power(self):
        self.assertEqual(parse_med(_CISCO.replace("MED Information:", "").splitlines(), cisco=True), {})
        self.assertEqual(parse_med(["+ Port VLAN ID: 40", "+ Power via MDI", "Power Type: PD device",
                                    "Power Value: 8.3 watts", "MED device type: Endpoint Class I"]), {})
        self.assertEqual(parse_med(["MED Information:", "Location:", "Device type: Endpoint Class I"],
                                   cisco=True), {})

    def test_unknown_policy_does_not_inherit_a_vlan(self):
        lines = ["MED Information:", "Network Policy(Voice): Unknown", "Vlan ID: 10"]
        self.assertEqual(parse_med(lines, cisco=True), {"med_policy": "Voice Unknown"})
        for old, new in (("Known Policy", "Unknown Policy"), ("ID : 24", "ID : 0"), ("ID : 24", "ID : 4095"),
                         ("Priority : 5", "Priority : 8"), ("Value : 46", "Value : 64")):
            with self.subTest(new=new):
                self.assertEqual(parse_med(_FASTIRON.replace(old, new).splitlines())["med_policy"], "Voice Unknown")

    def test_different_sections_cannot_complete_each_other(self):
        lines = ["+ MED Network Policy", "Application Type: Voice", "Policy Flags: Known Policy, Tagged",
                 "+ MED Network Policy", "Application Type: Video", "VLAN ID: 12", "L2 Priority: 5",
                 "DSCP Value: 46", "+ MED Extended Power via MDI", "Power Type: PSE device",
                 "+ MED Location ID", "Power Value: 9.7 watts"]
        self.assertEqual(parse_med(lines), {"med_policy": "Voice Unknown", "med_power": "Unknown"})

    def test_identical_repeats_and_disagreement(self):
        lines = ["MED Information:", "Device type: Endpoint Class I",
                 "Network Policy(Voice): VLAN 21, tagged, Layer-2 priority: 4, DSCP: 23"]
        self.assertEqual(parse_med(lines * 2, cisco=True), parse_med(lines, cisco=True))
        self.assertEqual(parse_med(lines + ["Device type: Network Connectivity", "Network Policy(Voice): Unknown"],
                                   cisco=True), {"med_device": "Conflicting", "med_policy": "Voice Conflicting"})
        repeated = _FASTIRON.replace("ID : 24", "ID : 24\n      VLAN ID : 29")
        self.assertEqual(parse_med(repeated.splitlines())["med_policy"], "Voice Conflicting")

    def test_power_requires_an_explicit_role_and_units(self):
        lines = ["+ MED capabilities: extendedPSE", "MED device type: Network Connectivity",
                 "+ MED Extended Power via MDI", "Power Type: PSE device"]
        self.assertEqual(parse_med(lines + ["Power Value: 8.0 watts"]),
                         {"med_device": "Network Connectivity", "med_power": "PSE 8 W"})
        for value in ("-5 watts", "8000 mWatts", "6", "6.5 watts or 9 watts"):
            with self.subTest(value=value):
                self.assertEqual(parse_med(lines + ["Power Value: " + value])["med_power"], "Unknown")
        self.assertEqual(parse_med(lines + ["Power Value: 5 watts", "Power Type: PD device"])["med_power"],
                         "Conflicting")

    def test_unreadable_device_and_damaged_cisco_power(self):
        lines = ["MED Information:", "Device type: arbitrary text",
                 "PD device, Power source: Unknown, Power Priority: High, Wattage: 12.4 mW"]
        self.assertEqual(parse_med(lines, cisco=True), {"med_device": "Unknown", "med_power": "Unknown"})
