import unittest

from pint_live.av import cisco_ios as av
from pint_live.av.models import Evidence
from pint_live.models import ParsedSwitchData


class CiscoAVTests(unittest.TestCase):
    def test_querier_scope(self):
        ev = Evidence()
        text = ("Global IGMP switch querier status\nadmin state : Disabled\n"
                "Vlan 42: IGMP switch querier status\nelected querier is 192.0.2.7 (this switch querier)\n"
                "admin state : Enabled (state inherited)\nsource IP address : 192.0.2.7")
        av._igmp(ev, av._QUERIER, text)
        self.assertEqual(ev.igmp["*"].querier, "Disabled")
        self.assertEqual(ev.igmp["42"].active, "192.0.2.7")
        self.assertEqual(ev.igmp["42"].querier, "Enabled, 192.0.2.7")

    def test_damaged_heading_stops_the_previous_vlan(self):
        ev = Evidence()
        av._igmp(ev, av._QUERIER,
                 "Vlan 20: IGMP switch querier status\nelected querier is 192.0.2.20\n"
                 "Vlan 30: IGMP switch querier stat\nelected querier is 192.0.2.30 (this switch querier)\n"
                 "Vlan 40:\nelected querier is 192.0.2.40")
        self.assertTrue(ev.gaps)
        self.assertEqual(ev.igmp["20"].active, "192.0.2.20")
        self.assertNotIn("30", ev.igmp)
        self.assertEqual(ev.igmp["40"].active, "192.0.2.40")

    def test_snooping_state(self):
        ev = Evidence()
        av._igmp(ev, av._IGMP, "Vlan 42:\nIGMP snooping Admin State : Enabled\nIGMP snooping Oper State : Disabled")
        self.assertEqual(ev.igmp["42"].observed, "Disabled")

    def test_short_groups(self):
        ev = Evidence()
        av._igmp(ev, av._GROUPS, "42 239.7.7.9 I v2 Po6\n42 239.7.7.8 S Po6")
        self.assertEqual(ev.igmp["42"].groups, ["239.7.7.9 (Po6)", "239.7.7.8 (Po6)"])

    def test_router_port(self):
        ev = Evidence()
        av._igmp(ev, av._ROUTER, "42 Po6(dynamic), Router\n55 Router")
        self.assertEqual(ev.igmp["42"].observed_routers, "Po6, Router")
        self.assertEqual(ev.igmp["55"].observed_routers, "Router")

    def test_bundled(self):
        data = ParsedSwitchData("lab")
        av._bundles(data, "6 Po6(SU) LACP Gi8(bndl) Gi9(hot-sby) Gi10(bndl-sby)", "", set())
        self.assertEqual(data.lags[0].members, ["Gi8"])

    def test_a_lost_member_stays_in_the_bundle_and_a_separate_port_does_not(self):
        data = ParsedSwitchData("lab")
        av._bundles(data, "6 Po6(SU) LACP Gi1(Pd) Gi2(D) Gi3(s) Gi4(susp)\n   Gi5(w) Gi6(I) Gi7(H) Gi8(hot-sby)", "", set())
        lag, = data.lags
        self.assertEqual(lag.members, ["Gi1", "Gi2", "Gi3", "Gi4", "Gi5"])
        self.assertEqual(lag.outside, ["Gi6", "Gi7", "Gi8"])
        self.assertEqual(list(lag.member_states.values()), [
            "Up", "Down", "Suspended", "Suspended", "Waiting", "Standalone", "Hot standby", "Hot standby"])

    def test_cdp_fields(self):
        data = ParsedSwitchData("lab")
        text = ("Device ID: meeting-3(A19)\nPlatform: lab, Capabilities: Router Source-Route-Bridge\n"
                "Interface: Serial0/1:2, Port ID (outgoing port): Port 7")
        av._neighbours(data, text, True)
        peer, = data.neighbors
        self.assertEqual((peer.device_id, peer.remote_port, peer.capabilities),
                         ("meeting-3(A19)", "Port 7", "Router Source-Route-Bridge"))

    def test_crlf_does_not_drop_the_local_port(self):
        data = ParsedSwitchData("lab")
        av._neighbours(data, "Device ID: Lab\r\nInterface: Gi2/1, Port ID (outgoing port): Port 1\r\n", True)
        self.assertEqual([(p.local_port, p.remote_port) for p in data.neighbors], [("Gi2/1", "Port 1")])

    def test_lldp_spaces(self):
        data = ParsedSwitchData("lab")
        av._neighbours(data, "Local Intf: Gi9\nSystem Name: Lobby IP Phone\nPort id: Gi2", False)
        self.assertEqual(data.neighbors[0].device_id, "Lobby IP Phone")

    def test_policy_number(self):
        ev = Evidence()
        av._qos(ev, av._POLICY, "Ethernet2/4\n  Service-policy output: AV-Local (932)")
        self.assertEqual(ev.qos["Ethernet2/4"].observed_policy, "output AV-Local (932)")

    def test_channelised_and_unrecognised_interfaces_stop_the_previous_policy(self):
        ev = Evidence()
        av._qos(ev, av._POLICY, "Gi1\n Service-policy input: FIRST\n"
                "Serial0/1:2\n Service-policy output: SECOND (932)\n"
                "Serial0/1:?\n Service-policy output: THIRD (123)")
        self.assertEqual(ev.qos["Gi1"].observed_policy, "input FIRST")
        self.assertEqual(ev.qos["Serial0/1:2"].observed_policy, "output SECOND (932)")

    def test_capabilities(self):
        data = ParsedSwitchData("lab")
        text = ("Device ID: meeting-3\nPlatform: lab, Capabilities: Router Switch_11\n"
                "Interface: Gi1, Port ID (outgoing port): Gi2")
        av._neighbours(data, text, True)
        self.assertEqual(data.neighbors[0].capabilities, "Router Switch_11")

    def test_cdp_platform(self):
        data = ParsedSwitchData("lab")
        text = ("Device ID: lab\nPlatform: Office Switch-8, Capabilities: Switch\n"
                "Interface: Gi2/1, Port ID (outgoing port): Gi3/1")
        av._neighbours(data, text, True)
        self.assertEqual(data.neighbors[0].platform, "Office Switch-8")

    def test_cdp_no_capability(self):
        data = ParsedSwitchData("lab")
        text = ("Device ID: lab\nPlatform: Camera 12\n"
                "Interface: Gi2/1, Port ID (outgoing port): Port 1")
        av._neighbours(data, text, True)
        self.assertEqual(data.neighbors[0].platform, "Camera 12")
