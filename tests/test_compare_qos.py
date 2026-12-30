"""QoS comparisons keep direct readings apart from inherited and unverified settings."""

from copy import deepcopy
import unittest

from pint_live.av.compare_qos import compare_qos
from pint_live.av.differences import CONFIG, GAP, OBSERVED
from pint_live.av.models import Evidence, Qos
from pint_live.models import InterfaceEntry, LagEntry, ParsedSwitchData
from scripts.av_example import sample


def switch(qos):
    return ParsedSwitchData(
        "192.0.2.1", "Stage", av=Evidence("Cisco IOS", qos=qos),
        interfaces=[InterfaceEntry(port, "Up", "", "", "", "", "") for port in ("Gi1", "Gi2")],
        lags=[LagEntry("7", interface="Po7", members=["Gi1", "Gi2"])],
    )


class QosComparisonTests(unittest.TestCase):
    def test_real_parser_example_keeps_member_policy_and_handling_evidence(self):
        earlier, later = sample(), sample(healthy=True)
        rows = list(compare_qos(earlier.switches[0], later.switches[0]))
        self.assertEqual([(row.kind, row.scope, row.field) for row in rows], [
            (CONFIG, f"Port Gi1/0/{number}", field)
            for number in (1, 2) for field in ("QoS policy", "DSCP handling")
        ])
        self.assertIn("AUDIO-IN", rows[0].before)
        self.assertIn("Member of Po2", rows[0].detail)
        self.assertIn("best effort", rows[1].detail)
        self.assertIn("preserves DSCP", rows[1].detail)
        self.assertTrue(all(row.next_check for row in rows))

    def test_global_and_bundle_changes_once_with_member_context(self):
        old = switch({"*": Qos(mapping="46 to Q5"), "Po7": Qos(policy="input AV"),
                      "Gi1": Qos(policy="output Local")})
        new = switch({"*": Qos(mapping="46 to Q6"), "Port-channel7": Qos(policy="input Voice"),
                      "GigabitEthernet1": Qos(policy="output New")})
        rows = list(compare_qos(old, new))
        self.assertEqual([(r.scope, r.field) for r in rows],
                         [("Global", "QoS mapping"), ("Port Gi1", "QoS policy"), ("Bundle Po7", "QoS policy")])
        self.assertIn("Member of Po7 · input AV", rows[1].detail)
        self.assertIn("Member of Po7 · input Voice", rows[1].detail)
        self.assertIn("inherited", rows[2].detail)

    def test_observed_policy_trust_and_mapping_are_independent(self):
        old = switch({"Gi1": Qos(trust="DSCP", observed="COS", observed_policy="input A", observed_mapping="1")})
        new = switch({"Gi1": Qos(trust="DSCP", observed="DSCP", observed_policy="input B", observed_mapping="2")})
        rows = list(compare_qos(old, new))
        self.assertEqual([r.kind for r in rows], [OBSERVED] * 3)
        self.assertEqual([r.field for r in rows], ["QoS trust", "QoS policy", "QoS mapping"])

    def test_direct_and_inherited_readings_never_replace_each_other(self):
        old = switch({"*": Qos(trust="DSCP"), "Gi1": Qos(trust="COS")})
        new = switch({"*": Qos(trust="DSCP"), "Po7": Qos(trust="COS")})
        rows = list(compare_qos(old, new))
        self.assertEqual([r.kind for r in rows], [GAP, GAP])
        self.assertEqual((rows[0].before, rows[0].after), ("COS", "Unknown"))
        self.assertIn("Global · DSCP", rows[0].detail)
        self.assertIn("Member of Po7 · COS", rows[0].detail)

    def test_reordering_records_and_policies_changes_nothing(self):
        old = switch({"*": Qos(mapping="46 to Q6, 56 to Q7"), "Gi1": Qos(policy="input AV, output VOICE")})
        new = switch({"Gi1": Qos(policy="output VOICE, input AV"), "*": Qos(mapping="56 to Q7, 46 to Q6")})
        new.interfaces.reverse()
        new.lags[0].members.reverse()
        self.assertEqual(list(compare_qos(old, new)), [])

    def test_direction_changes_still_count_when_actions_are_reordered(self):
        old = switch({"Gi1": Qos(policy="input A, DSCP 46 → DSCP 0, output B")})
        new = switch({"Gi1": Qos(policy="input A, output B, DSCP 46 → DSCP 0")})
        row, = compare_qos(old, new)
        self.assertEqual((row.kind, row.field), (CONFIG, "QoS policy"))

    def test_ambiguous_alias_or_changed_scope_is_a_gap(self):
        old = switch({"Gi1": Qos(policy="A")})
        for mode in ("duplicate", "alias", "missing", "bundle"):
            with self.subTest(mode=mode):
                new = switch({"Gi1": Qos(policy="B")})
                if mode == "duplicate":
                    new.interfaces.append(deepcopy(new.interfaces[0]))
                elif mode == "alias":
                    new.av.qos["GigabitEthernet1"] = Qos(policy="C")
                else:
                    new.interfaces.pop(0)
                    if mode == "bundle":
                        new.lags = [LagEntry("1", interface="Gi1")]
                row, = compare_qos(old, new)
                self.assertEqual((row.kind, row.field), (GAP, "QoS scope"))

    def test_unknown_handling_and_default_never_prove_a_change(self):
        old = switch({"*": Qos(trust="DSCP", handling="preserve", platform_default=True),
                      "Gi1": Qos(handling="unknown", reason="Overlapping rules")})
        new = switch({"*": Qos(trust="COS", handling="reset"), "Gi1": Qos(handling="preserve")})
        rows = list(compare_qos(old, new))
        self.assertEqual([r.kind for r in rows], [GAP] * 3)
        self.assertIn("inferred default", rows[0].before)
        self.assertIn("Overlapping rules", rows[-1].detail)
        self.assertEqual(list(compare_qos(old, deepcopy(old))), [])

    def test_partial_mapping_does_not_hide_a_separate_trust_change(self):
        old = switch({"*": Qos(observed_mapping="46 to Q6"), "Gi1": Qos(observed="COS")})
        new = switch({"*": Qos(observed_mapping="46 to Q6, 56 to Q7"), "Gi1": Qos(observed="DSCP")})
        old.av.gaps = ["show mls qos maps dscp-output-q incomplete or no recognised entries"]
        rows = list(compare_qos(old, new))
        self.assertEqual([r.kind for r in rows], [GAP, OBSERVED])
        self.assertIn("incomplete", rows[0].detail)

    def test_member_move_flags_inheritance_without_inventing_a_policy_change(self):
        old = switch({"Po7": Qos(policy="input AV"), "Po8": Qos(policy="input Voice")})
        old.lags.append(LagEntry("8", interface="Po8"))
        new = deepcopy(old)
        new.lags[0].members.remove("Gi2")
        new.lags[1].members.append("Gi2")
        row, = compare_qos(old, new)
        self.assertEqual((row.kind, row.scope, row.field), (GAP, "Port Gi2", "QoS inheritance"))
        self.assertIn("Po7 · input AV", row.before)
        self.assertIn("Po8 · input Voice", row.after)
