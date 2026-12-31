"""Synthetic IOS and IOS XE PoE summaries. No switch access."""

import unittest

from pint_live.parsers.power_cisco import parse
from pint_live.poe import PowerData, PowerPool


MODULES = """Module    Available   Used   Remaining
           (Watts)   (Watts)   (Watts)
------    ---------   ----   ---------
"""
PORTS = """Interface Admin  Oper        Power   Device              Class Max
                             (Watts)
--------- ------ ----------- ------- ------------------- ----- ----
"""
POLICE = """Interface Admin  Oper       Admin      Oper       Cutoff Oper
          State  State      Police     Police     Power  Power
--------- ------ ---------- ---------- ---------- ------ -----
"""
STACK_POLICE = """          Admin  Oper       Admin      Oper       Cutoff Oper
Interface State  State      Police     Police     Power  Power
--------- ------ ---------- ---------- ---------- ------ -----
"""


def _read(inline="", police=""):
    data = PowerData()
    if inline:
        parse(data, "show power inline", inline)
    if police:
        parse(data, "show power inline police", police)
    return data


class CiscoPowerTests(unittest.TestCase):
    def test_stack_preserves_unknown_members_and_reservations(self):
        summary = MODULES + "1 n/a n/a n/a\n2 370.0 355.4 14.6\n4 720.0 30.0 690.0\n"
        data = _read(summary + PORTS + """Gi2/0/1 static off 15.4 n/a n/a 15.4
Gi2/0/2 auto power-deny 4.0 n/a n/a 15.4
Gi4/0/3 auto on 30.0 Meeting room AP 4 60.0
Gi5/0/1 auto faulty 0.0 n/a n/a 30.0""")
        self.assertEqual(data.pools, [
            PowerPool("Member 1", "W"),
            PowerPool("Member 2", "W", budget=370000, allocated=355400, free=14600),
            PowerPool("Member 4", "W", budget=720000, allocated=30000, free=690000),
        ])
        idle, denied, ap, faulty = data.ports
        self.assertEqual((idle.status, idle.allocated, idle.pool), ("off", 15400, "Member 2"))
        self.assertTrue(denied.denied)
        self.assertIsNone(denied.allocated)
        self.assertEqual((ap.pool, ap.allocated, ap.limit, ap.draw), ("Member 4", 30000, 60000, None))
        self.assertFalse(faulty.denied)
        self.assertEqual(faulty.pool, "")
        self.assertNotIn("Meeting room", repr(data))

    def test_four_part_port_names_on_a_stacked_chassis(self):
        # Chassis, slot, subslot and port. The first number is the member.
        rows = "Te1/1/0/1 auto on 30.0 Camera 4 60.0\nHu2/6/0/15 auto off 0.0 n/a n/a 60.0\n"
        data = _read(MODULES + "1 720.0 30.0 690.0\n2 720.0 0.0 720.0\n" + PORTS + rows)
        self.assertEqual([(p.name, p.pool, p.status) for p in data.ports],
                         [("Te1/1/0/1", "Member 1", "on"), ("Hu2/6/0/15", "Member 2", "off")])
        self.assertFalse(data.partial)
        self.assertTrue(_read(PORTS + "Te1/1/0/1 auto on\n").partial)      # A cut row is still noted.

    def test_legacy_switch_and_rounding(self):
        data = _read("Available:370.0(w) Used:166.2(w) Remaining:203.9(w)\n" + PORTS +
                     "Fa0/6 static power-deny 10.0 n/a n/a 10.0")
        self.assertEqual(data.pools, [PowerPool("Switch", "W", budget=370000, allocated=166200, free=203900)])
        self.assertEqual((data.ports[0].pool, data.ports[0].denied), ("Switch", True))

    def test_only_explicit_police_total_is_measured_pool_draw(self):
        summary = MODULES + "3 370.0 280.0 90.0\n"
        inline = summary + PORTS + "Te3/0/1 auto on 60.0 Example 6 90.0\n"
        police = summary + POLICE + "Te3/0/1 auto on none n/a n/a 8.2\n"
        data = _read(inline, police)
        self.assertIsNone(data.pools[0].draw)
        self.assertEqual((data.ports[0].allocated, data.ports[0].draw), (60000, 8200))
        data = _read(inline, police + "Totals:      210.0\n")
        self.assertEqual(data.pools, [
            PowerPool("Member 3", "W", budget=370000, allocated=280000, draw=210000, free=90000)
        ])

    def test_a_port_over_its_police_limit_keeps_its_draw(self):
        summary = "Available:8850.0(w) Used:30.8(w) Remaining:8819.2(w)\n"
        data = _read(summary + PORTS + "Te7/0/27 auto on 15.4 Example 4 30.0\nTe7/0/28 auto on 15.4 Example 4 30.0\n",
                     summary + POLICE + "Te7/0/27 auto on log ok 15.4 8.1\nTe7/0/28 auto on log overdrawn 15.4 16.2\nTotals: 24.3")
        self.assertEqual([(p.name, p.allocated, p.draw) for p in data.ports],
                         [("Te7/0/27", 15400, 8100), ("Te7/0/28", 15400, 16200)])
        self.assertEqual((data.pools[0].draw, data.partial), (24300, False))

    def test_police_repeated_headings_cutoff_zero_and_unknown(self):
        summary = MODULES + "2 370.0 10.0 360.0\n3 370.0 20.0 350.0\n"
        police = summary + STACK_POLICE + "Gi2/0/1 auto on log ok 10.0 5.7\n"
        police += STACK_POLICE + """Gi3/0/4 auto off none n/a n/a n/a
Gi3/0/6 auto errdisable errdisable n/a 5.0 0.0
Totals: 5.7"""
        data = _read(police=police)
        self.assertEqual([p.draw for p in data.ports], [5700, None, 0])
        self.assertFalse(any(p.denied for p in data.ports))
        self.assertTrue(all(p.draw is None for p in data.pools))

    def test_conflicts_and_changed_status_do_not_merge_draw(self):
        summary = MODULES + "2 370.0 15.4 354.6\n"
        data = _read(summary + PORTS + "Gi2/0/1 auto on 15.4 Phone 3 30.0\n",
                     summary + POLICE + """Gi2/0/1 auto off none n/a n/a 0.0
Gi2/0/2 auto on none n/a n/a 4.8
Gi2/0/2 auto on none n/a n/a 4.9
Totals: 4.9""")
        self.assertEqual([p.name for p in data.ports], ["Gi2/0/1"])
        self.assertIsNone(data.ports[0].draw)
        self.assertIsNone(data.pools[0].draw)
        self.assertTrue(data.notes)

    def test_shift_in_budget_prevents_association_with_earlier_pool(self):
        data = _read(MODULES + "1 370.0 280.0 90.0\n",
                     MODULES + "1 370.0 285.0 85.0\n" + POLICE +
                     "Gi1/0/1 auto on none n/a n/a 8.2\nTotals: 210.0")
        self.assertEqual((data.pools[0].free, data.pools[0].draw), (90000, None))
        self.assertTrue(data.notes)

    def test_unknown_columns_and_unrelated_tables(self):
        summary = MODULES.replace("Watts", "kW") + "2 370 280 90\n"
        data = _read(summary + "Gi2/0/1 auto on 30 AP 4 30\n",
                     PORTS + "Gi2/0/1 auto on 30 AP 4 30\nTotals: 30")
        self.assertEqual(data, PowerData())
        data = _read(MODULES + "2 370 n/a n/a\n" + PORTS + "Gi2/0/1 auto on n/a AP 4 n/a")
        self.assertEqual(data.pools, [PowerPool("Member 2", "W", budget=370000)])
        self.assertIsNone(data.ports[0].allocated)
        self.assertIsNone(data.ports[0].limit)

    def test_result_reports_this_reply_only(self):
        data = PowerData()
        self.assertTrue(parse(data, "show power inline", PORTS + "Gi1/0/1 auto power-deny 0.0"))
        self.assertTrue(data.ports[0].denied)
        self.assertFalse(parse(data, "show power inline police", "Unrecognised response"))
        self.assertFalse(parse(data, "show power inline consumption", MODULES + "1 370 280 90"))
        self.assertTrue(parse(data, "show power inline police", POLICE + "Gi1/0/2 auto on none n/a n/a 3.2"))

    def test_partial_module_row_cannot_assign_combined_draw(self):
        police = MODULES + "1 370 280 90\n2 370\n" + POLICE + "Gi1/0/1 auto on none n/a n/a 8.2\n"
        data = _read(police=police + "Totals: 210.0")
        self.assertEqual(len(data.pools), 1)
        self.assertIsNone(data.pools[0].draw)
        self.assertEqual(data.ports[0].draw, 8200)
        self.assertTrue(data.notes)

    def test_case_only_changes_preserve_one_port_and_state_transition(self):
        data = _read(PORTS + "Gi1/0/1 auto on 15 Phone 3 30\nGi1/0/2 auto power-deny 0 n/a n/a 30",
                     POLICE + "gi1/0/1 auto on none n/a n/a 8.2\ngi1/0/2 auto on none n/a n/a 7")
        first, second = data.ports
        self.assertEqual((first.name, first.allocated, first.draw), ("Gi1/0/1", 15000, 8200))
        self.assertEqual(second.display_status, "State changed")
        self.assertIn("First read power-deny. Second read on.", second.note)
        self.assertIn("Gi1/0/2", data.denied)
        self.assertTrue(data.partial)

    def test_conflicting_case_variants_in_one_table_stay_unresolved(self):
        data = _read(PORTS + "Gi1/0/1 auto on 15 Phone 3 30\ngi1/0/1 auto off 0 n/a n/a 30")
        self.assertFalse(data.ports)
        self.assertTrue(data.partial)
