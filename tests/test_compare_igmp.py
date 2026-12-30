"""Synthetic IGMP evidence, separate from transient group membership."""

import unittest

from pint_live.av.compare_igmp import compare_igmp
from pint_live.av.differences import CONFIG, GAP, OBSERVED
from pint_live.av.models import Evidence, Igmp
from pint_live.models import ParsedSwitchData


def changes(left, right, vlan="20", vendor="Cisco IOS"):
    before = ParsedSwitchData("192.0.2.1", av=Evidence(vendor, {vlan: left}))
    after = ParsedSwitchData("192.0.2.1", av=Evidence(vendor, {vlan: right}))
    return list(compare_igmp(before, after, vlan, left, right))


class IgmpComparisonTests(unittest.TestCase):
    def test_configured_mode_and_address_are_separate_from_the_election(self):
        a = Igmp(querier="Enabled, 192.0.2.1", active="None")
        b = Igmp(querier="192.0.2.1, Enabled", active="192.0.2.3")
        row, = changes(a, b)
        self.assertEqual((row.kind, row.scope, row.field, row.before, row.after),
                         (OBSERVED, "VLAN 20", "Active querier", "None", "192.0.2.3"))
        self.assertIn("election", row.next_check)

    def test_fastiron_partial_querier_setting(self):
        a = Igmp(querier="Passive (192.0.2.1)")
        b = Igmp(querier="Mode unknown (192.0.2.2)")
        rows = changes(a, b, vendor="Ruckus")
        self.assertEqual([(r.kind, r.field, r.after) for r in rows], [
            (GAP, "Querier mode", "Unknown"), (CONFIG, "Querier address", "192.0.2.2")])

    def test_global_and_local_layers_are_not_combined(self):
        a = Igmp(snooping="Enabled", observed="Disabled", interval="125 s", observed_interval="125 s")
        b = Igmp(snooping="Disabled", observed="Enabled", interval="60 s", observed_interval="100 s")
        rows = changes(a, b, "*")
        self.assertEqual({r.scope for r in rows}, {"Global"})
        self.assertEqual([(r.kind, r.field, r.before, r.after) for r in rows], [
            (CONFIG, "IGMP snooping", "Enabled", "Disabled"),
            (OBSERVED, "IGMP snooping", "Disabled", "Enabled"),
            (CONFIG, "Query interval", "125 s", "60 s"),
            (OBSERVED, "Query interval", "125 s", "100 s")])

    def test_unknown_is_neither_disabled_nor_explicit_absence(self):
        a = Igmp(snooping="Disabled", active="None", observed_routers="None", fast_leave="Enabled")
        b = Igmp(observed="Disabled", active="", observed_routers="Unrecognised", fast_leave="Unknown")
        rows = changes(a, b)
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(r.kind == GAP and r.detail and r.next_check for r in rows))
        self.assertFalse(changes(b, b))

    def test_router_ports_and_fast_leave_port_aliases_ignore_order_and_duplicates(self):
        a = Igmp(routers="Gi1/0/1, Po2", observed_routers="Po2, Router",
                 fast_ports=["Gi1/0/2", "Gi1/0/1"], groups=["None"])
        b = Igmp(routers="Port-channel 2, GigabitEthernet1/0/1, Po2", observed_routers="Router, Po2",
                 fast_ports=["Gi1/0/1", "GigabitEthernet1/0/2"], groups=["239.20.0.1 on Gi1/0/1"])
        self.assertFalse(changes(a, b))
        b.routers = "Gi1/0/1, Gi1/0/2"
        b.observed_routers = "None"
        self.assertEqual([(r.kind, r.field) for r in changes(a, b)],
                         [(CONFIG, "Router ports"), (OBSERVED, "Router ports")])

    def test_fastiron_and_procurve_port_lists(self):
        self.assertFalse(changes(Igmp(routers="lg6, 1/1/1"), Igmp(routers="Ethernet 1/1/1, lg6"), vendor="Ruckus"))
        a = Igmp(observed_routers="Trk1, A1-A3", fast_leave="Automatic enabled on A1, A2, Forced",
                 fast_ports=["A4"])
        b = Igmp(observed_routers="A3, TRK1, A1, A2", fast_leave="Automatic enabled on A2, A1, Forced",
                 fast_ports=["A4"])
        self.assertFalse(changes(a, b, vendor="HP/Aruba"))
        b.fast_ports = []
        b.fast_leave = "Automatic enabled on A2, A1"
        row, = changes(a, b, vendor="HP/Aruba")
        self.assertEqual((row.kind, row.field), (GAP, "Fast leave ports"))

    def test_fast_leave_settings_and_live_port_list_are_independent(self):
        a = Igmp(fast_leave="Edge ports only", observed_fast_leave="Enabled",
                 observed_fast_ports=["1/1/1"])
        b = Igmp(fast_leave="Enabled", observed_fast_leave="Disabled",
                 observed_fast_ports=["1/1/2"])
        self.assertEqual([(r.kind, r.field) for r in changes(a, b, vendor="Ruckus")], [
            (CONFIG, "Fast leave"), (OBSERVED, "Fast leave"), (OBSERVED, "Fast leave ports")])

    def test_partial_or_conflicting_readings_are_not_accepted_as_changes(self):
        a = Igmp(routers="Po2", active="192.0.2.3", fast_leave="Automatic enabled on A1")
        b = Igmp(routers="Po2, unknown", active="239.1.2.3",
                 fast_leave="Automatic enabled on A1, Automatic disabled on A1")
        self.assertEqual([r.kind for r in changes(a, b)], [GAP] * 3)
