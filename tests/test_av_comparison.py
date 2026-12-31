"""Compare inventory when optional AV commands have different coverage."""
import unittest

from pint_live.av.compare_igmp import compare_igmp
from pint_live.av.compare_qos import compare_qos
from pint_live.av.models import Igmp, Qos
from pint_live.compare import compare_polls
from pint_live.models import InterfaceEntry, ParsedSwitchData
from scripts.av_example import STAGE, BOOTH, stage, booth, sample


def change(host, command, output):
    replies = stage(True) if host == STAGE else booth(True)
    before = sample(replies={host: replies}, selected=[host])
    replies[command] = output(replies[command])
    after = sample(replies={host: replies}, selected=[host])
    return compare_polls(before, after).switches[0]


class RemovedSettingTests(unittest.TestCase):
    def setUp(self):
        self.pair = [ParsedSwitchData("192.0.2.14", interfaces=[
            InterfaceEntry("Gi1/0/1", "Up", "Connected", "Full", "1G", "No", "20")]) for _ in range(2)]
        for switch in self.pair:
            switch.av.vendor = "Cisco IOS"

    def qos(self):
        return [(d.kind, d.field, d.before, d.after) for d in compare_qos(*self.pair)]

    def test_removed_trust_and_policy_are_changes_when_both_reads_were_complete(self):
        before, after = self.pair
        for record, field, value in ((Qos(trust="DSCP"), "QoS trust", "DSCP"),
                                     (Qos(policy="input AV-IN"), "QoS policy", "input AV-IN")):
            with self.subTest(field=field):
                before.av.qos, after.av.qos = {"Gi1/0/1": record}, {}
                self.assertEqual(self.qos(), [("Configuration", field, value, "Not configured")])
                before.av.qos, after.av.qos = {}, {"Gi1/0/1": record}
                self.assertEqual(self.qos(), [("Configuration", field, "Not configured", value)])
        after.warnings = ["show running-config may hide settings (privilege level 1)"]
        self.assertEqual({row[0] for row in self.qos()}, {"Coverage"})

    def test_a_blank_observation_stays_unknown(self):
        self.pair[0].av.qos = {"Gi1/0/1": Qos(observed="DSCP")}
        self.assertEqual(self.qos(), [("Coverage", "Observed QoS trust", "DSCP", "Unknown")])

    def test_removed_querier_is_a_change_unless_an_address_remains(self):
        def rows(old, new):
            return [(d.kind, d.field, d.before, d.after) for d in compare_igmp(
                *self.pair, "20", Igmp(querier=old), Igmp(querier=new)) if d.field == "Querier mode"]
        self.assertEqual(rows("Enabled", ""), [("Configuration", "Querier mode", "Enabled", "Not configured")])
        self.assertEqual(rows("Enabled", "192.0.2.14"), [("Coverage", "Querier mode", "Enabled", "Unknown")])
        self.pair[1].warnings = ["show running-config was refused"]
        self.assertEqual(rows("Enabled", ""), [("Coverage", "Querier mode", "Enabled", "Unknown")])

    def test_a_switch_that_lost_the_election_is_a_change(self):
        for old, new, kind in (("This switch", "192.0.2.1", "Observed"), ("None", "This switch", "Observed"),
                               ("", "This switch", "Coverage")):
            with self.subTest(old=old, new=new):
                row, = compare_igmp(*self.pair, "20", Igmp(active=old), Igmp(active=new))
                self.assertEqual((row.kind, row.field), (kind, "Active querier"))

    def test_an_address_the_switch_could_not_name_as_its_own_is_not_a_change(self):
        """Without its configuration, "This switch" may be the address the other poll found."""
        own, named = Igmp(active="This switch"), Igmp(active="192.0.2.20")
        for unread, left, right, kind in ((0, own, named, "Coverage"), (1, named, own, "Coverage"),
                                          (1, own, named, "Observed"), (0, own, Igmp(active="None"), "Observed")):
            with self.subTest(unread=unread, left=left.active, right=right.active):
                self.pair[unread].warnings = ["show running-config was refused by the switch"]
                self.pair[1 - unread].warnings = []
                row, = compare_igmp(*self.pair, "20", left, right)
                self.assertEqual((row.kind, row.field), (kind, "Active querier"))


class EvidenceTests(unittest.TestCase):
    def test_refusing_an_av_command_does_not_remove_members_or_neighbours(self):
        for host, command in ((STAGE, "show etherchannel summary"),
                              (STAGE, "show lldp neighbors detail"),
                              (BOOTH, "show lldp info remote-device")):
            with self.subTest(command=command):
                result = change(host, command, lambda _: "% Authorization failed")
                self.assertEqual(result.changed, [])
                self.assertIn(command, " ".join(result.notes))
                if host == STAGE:
                    self.assertEqual(result.port_count, 3)

    def test_visible_port_channel_vlan_change_is_reported_once(self):
        result = change(STAGE, "show running-config", lambda s: s.replace(
            " switchport trunk allowed vlan 20\n", " switchport trunk allowed vlan 30\n"))
        self.assertEqual([p.port for p in result.changed], ["Po2"])
        self.assertTrue(result.changed[0].is_lag)
        self.assertEqual(result.changed[0].changes[0].kind, "Tagged VLANs")
        self.assertEqual(result.port_count, 3)
