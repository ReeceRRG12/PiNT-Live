"""The AV view only compares evidence that belongs to the same scope."""

from copy import deepcopy
from datetime import timedelta
from unittest import TestCase
from unittest.mock import patch

from pint_live.av.comparison import compare_av
from pint_live.av.differences import CONFIG, GAP, MEMBERS, OBSERVED
from pint_live.av.models import Igmp
from pint_live.compare import UNKNOWN, compare_polls
from pint_live.models import UnpolledSwitch
from scripts.av_compare_example import samples
from scripts.multicast_example import GROUP, sample


def review(before, after):
    return compare_av(compare_polls(before, after))


def changes(report):
    return [r for r in report.rows if r.delta.kind != GAP]


def pair():
    a = sample()
    b = deepcopy(a)
    for record in b.switches:
        record.polled_at += timedelta(minutes=10)
    return a, b


class AVReviewTests(TestCase):
    def test_parser_examples_in_reverse_order_keep_layers_times_and_source(self):
        data = samples()
        a, b = data["before"], data["after"]
        report = review(b, a)
        self.assertIs(report.before, a)
        self.assertIs(report.after, b)
        for kind in (CONFIG, OBSERVED):
            snooping, = [r for r in report.category(kind) if r.delta.field == "IGMP snooping"]
            self.assertEqual((snooping.name, snooping.delta.scope, snooping.delta.before, snooping.delta.after),
                             ("CORE", "VLAN 20", "Disabled", "Enabled"))
        self.assertEqual([(r.name, r.delta.before, r.delta.after) for r in report.category(OBSERVED)
                          if r.delta.field == "Active querier"],
                         [("STAGE", "None", "192.0.2.2"), ("BOOTH", "None", "192.0.2.2")])
        policy = next(r for r in report.rows if r.delta.field == "QoS policy")
        self.assertIs(policy.earlier, a.switches[0])
        self.assertIs(policy.later, b.switches[0])
        self.assertIn("Po2", policy.delta.detail)
        self.assertTrue(all(r.delta.next_check for r in report.rows))
        self.assertTrue(any("refused" in r.delta.before for r in report.category(GAP)))

    def test_identical_and_reordered_readings_are_quiet_even_with_gaps(self):
        a, b = pair()
        self.assertFalse(changes(review(a, a)))
        b.av_vlans.reverse()
        b.switches.reverse()
        b.switches[0].av.igmp["20"].groups = [f"{GROUP} on Gi1/0/9", f"{GROUP} on GigabitEthernet1/0/8"]
        b.switches[1].av.igmp["20"].groups = [f"{GROUP} on Port-channel7"]
        self.assertFalse(changes(review(a, b)))
        self.assertTrue(review(a, b).category(GAP))

    def test_shared_member_disappearance_is_transient_and_vlan_specific(self):
        data = samples()
        report = review(data["members-before"], data["members-after"])
        row, = changes(report)
        self.assertEqual((row.delta.kind, row.name, row.delta.scope, row.delta.field),
                         (MEMBERS, "Hall", "VLAN 20", GROUP))
        self.assertEqual((row.delta.before, row.delta.after), ("Gi1/0/8\nGi1/0/9", "Gi1/0/8"))
        self.assertIn("Only before · Gi1/0/9", row.delta.detail)

    def test_refused_partial_conflicting_or_unclassified_reads_do_not_remove_members(self):
        for item in ("", "None", "unclassified", f"{GROUP} on Gi9", f"{GROUP} (ports unknown)"):
            with self.subTest(item=item):
                a, b = pair()
                av = b.switches[-1].av
                if item == "None":
                    av.igmp["20"].groups.append(item)
                else:
                    av.igmp["20"].groups = [item] if item else []
                self.assertFalse(changes(review(a, b)))
        a, b = pair()
        hall = b.switches[-1]
        hall.av.gaps.append("show ip igmp snooping groups refused, unsupported or incomplete")
        hall.av.igmp["20"].groups = ["None"]
        hall.av.igmp["20"].active = "192.0.2.1"
        only, = changes(review(a, b))
        self.assertEqual(only.delta.field, "Active querier")
        hall.av.gaps.append("show ip igmp snooping querier detail incomplete")
        self.assertFalse(changes(review(a, b)))

    def test_unavailable_source_cannot_prove_a_membership_change(self):
        a, b = pair()
        v = b.switches[-1].av.igmp["30"]
        v.groups = [f"{GROUP} (Gi1/0/10)"]
        self.assertFalse(changes(review(a, b)))
        v.groups = [f"(*, {GROUP}) on Gi1/0/10"]
        row, = changes(review(a, b))
        self.assertEqual(row.delta.kind, MEMBERS)
        self.assertIn("192.0.2.7", row.delta.before)
        self.assertIn("*", row.delta.after)

    def test_no_cross_vlan_or_global_to_vlan_fallback(self):
        a, b = pair()
        b.av_vlans = ["30", "40"]
        b.switches[-1].av.igmp["20"].snooping = "Disabled"
        a.switches[-1].av.igmp["*"] = Igmp(snooping="Enabled")
        b.switches[-1].av.igmp["30"].snooping = ""
        report = review(a, b)
        self.assertFalse(changes(report))
        scope = report.category(GAP)[0].delta
        self.assertEqual((scope.before, scope.after), ("VLANs 20, 30", "VLANs 30, 40"))
        self.assertTrue(any(r.delta.scope == "Global" for r in report.category(GAP)))

    def test_moved_switch_keeps_unique_identity_and_missing_switch_stays_unknown(self):
        a, b = pair()
        b.switches[-1].host = "192.0.2.254"
        b.switches[-1].av.igmp["30"].active = "None"
        missing = b.switches.pop(1)
        b.unpolled.append(UnpolledSwitch(missing.host, "Timed out"))
        inventory = compare_polls(b, a)
        report = compare_av(inventory)
        row, = changes(report)
        self.assertEqual((row.name, row.delta.field), ("Hall", "Active querier"))
        self.assertTrue(any(s.status == UNKNOWN for s in inventory.switches))
        self.assertTrue(any(r.name == "Core" and "Timed out" in r.delta.after for r in report.category(GAP)))
        b.unpolled.clear()
        self.assertTrue(any(r.name == "Core" and r.delta.after == "Not in poll" for r in review(a, b).category(GAP)))

    def test_legacy_cisco_platform_mismatch_and_duplicate_vlan_cannot_create_changes(self):
        for case in ("legacy", "platform", "duplicate", "ambiguous"):
            with self.subTest(case=case):
                a, b = pair()
                hall = b.switches[-1]
                hall.av.igmp["20"].groups = [f"{GROUP} (Gi1/0/8)"]
                if case == "legacy":
                    b.app_version = "1.1.0"
                elif case == "platform":
                    hall.av.vendor = "Ruckus"
                elif case == "duplicate":
                    hall.av.igmp["020"] = Igmp(groups=["None"])
                else:
                    hall.interfaces.append(deepcopy(next(i for i in hall.interfaces if i.port == "Gi1/0/8")))
                self.assertFalse(changes(review(a, b)))

    def test_ordinary_poll_has_no_av_changes(self):
        ordinary = sample("ordinary")
        self.assertFalse(review(ordinary, ordinary).rows)
        row, = review(ordinary, sample()).rows
        self.assertEqual((row.delta.kind, row.delta.before), (GAP, "Ordinary poll"))

    def test_unscoped_legacy_group_does_not_remove_the_last_member(self):
        a, b = pair()
        av = b.switches[-1].av
        av.igmp["*"] = Igmp(groups=av.igmp["20"].groups)
        av.igmp["20"].groups = ["None"]
        report = review(a, b)
        self.assertFalse(changes(report))
        self.assertTrue(any("unique VLAN" in r.delta.after for r in report.category(GAP)))

    def test_small_limit_is_explicit(self):
        a, b = pair()
        with patch("pint_live.av.comparison.MAX_ROWS", 2):
            report = review(a, b)
        self.assertEqual(len(report.rows), 3)
        self.assertEqual(report.rows[-1].delta.field, "Comparison limit")
