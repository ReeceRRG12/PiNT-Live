"""Compare inventory when optional AV commands have different coverage."""
import unittest

from pint_live.compare import compare_polls
from scripts.av_example import STAGE, BOOTH, stage, booth, sample


def change(host, command, output):
    replies = stage(True) if host == STAGE else booth(True)
    before = sample(replies={host: replies}, selected=[host])
    replies[command] = output(replies[command])
    after = sample(replies={host: replies}, selected=[host])
    return compare_polls(before, after).switches[0]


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
