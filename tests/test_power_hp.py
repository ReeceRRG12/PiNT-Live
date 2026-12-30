"""Synthetic AOS-Switch PoE tables. No switch sessions."""

import unittest

from pint_live.parsers.power_hp import parse
from pint_live.poe import PowerData

SHOW = "show power-over-ethernet"
BRIEF = SHOW + " brief"
LEGACY = """PoE | Power Power Alloc Alloc Actual Configured Detection Power
            Port | Enable Priority By Power Power Type Status Class"""
BT = """PoE Pwr Pwr Pre-std Alloc Alloc PSE Pwr PD Pwr PoE Port PLC PLC
        Port Enab Priority Detect Cfg Actual Rsrvd Draw Status Cls Type"""


class ProCurvePowerTests(unittest.TestCase):
    def setUp(self):
        self.data = PowerData()

    def test_chassis_totals_keep_draw_reservations_and_reported_free_separate(self):
        parse(self.data, SHOW, """
        Chassis power-over-ethernet:
          Total Available Power  : 370 W
          Total Failover Pwr Avl : 185 W
          Total Redundancy Power : 35 W
          Total Power Drawn      : 210 W +/- 6W
          Total Power Reserved   : 280 W
          Total Remaining Power  : 90 W
        """)
        parse(self.data, BRIEF, "Available: 370 W Used: 284 W Remaining: 86 W")
        pool, = self.data.pools
        self.assertEqual((pool.name, pool.unit, pool.budget, pool.free), ("Chassis", "W", 370000, 90000))
        self.assertEqual((pool.draw, pool.allocated, pool.failover), (210000, 280000, 185000))
        self.assertIn("±6 W", pool.note)
        self.assertIsNone(pool.used)

    def test_legacy_maxima_and_module_power_are_not_chassis_reservations(self):
        parse(self.data, SHOW, """
          Total Available Power : 600 W
          Total Failover Power : 300 W
          Total Used Power : 150 W +/- 4 W
          Total Remaining Power : 450 W
        """)
        parse(self.data, BRIEF, f"""
         Available: 600 W Used: 150 W Remaining: 450 W
         Module A Power
         Available: 350 W Used: 112 W Remaining: 238 W
          {LEGACY}
          A7 | Yes high usage 33 W 12.6 W Camera Delivering 3
          A8 | Yes low usage 17 W 0 W Searching 0
         Module B Power
         Available: 350 W Used: 38 W Remaining: 312 W
          {LEGACY}
          B5 | Yes critical value 10 W 4 W Other Fault 2
        """)
        chassis, a, b = self.data.pools
        self.assertEqual((chassis.used, chassis.failover), (150000, 300000))
        self.assertIsNone(chassis.draw)
        self.assertIsNone(chassis.allocated)
        self.assertEqual((a.name, a.free, b.name, b.free), ("Module A", 238000, "Module B", 312000))
        self.assertTrue(any("overlap" in note for note in self.data.notes))
        camera, empty, fault = self.data.ports
        self.assertEqual((camera.limit, camera.draw, camera.pool), (33000, 12600, "Module A"))
        self.assertEqual((empty.limit, empty.draw), (17000, 0))
        self.assertIsNone(empty.allocated)
        self.assertEqual((fault.pool, fault.status, fault.denied), ("Module B", "Other Fault", False))

    def test_denial_needs_enabled_and_disabled_detection_in_the_legacy_layout(self):
        parse(self.data, BRIEF, f"""
        {LEGACY}
        1 | Yes high usage 17 W 0 W Disabled 0
        2 | No high usage 17 W 0 W Disabled 0
        3 | Yes low class 17 W 0 W Fault 0
        4 | Yes high usage 17 W 5 W Denied Delivering 2
        Power Denied Cnt : 10
        """)
        self.assertEqual([p.denied for p in self.data.ports], [True, False, False, False])
        self.assertIn("insufficient", self.data.ports[0].note)

    def test_reserved_and_drawn_in_bt_layout_and_separate_member_budgets(self):
        parse(self.data, BRIEF, f"""
        Member 1 Power
        Available: 320000 mW Used: 54000 mW Remaining: 266000 mW
        {BT}
        #1/2 Yes low off usage lldp 16100 mW 14.3 W Delivering 4 3
        Member 2 Power
        Available: 150 W Used: 8 W Remaining: 142 W
        {BT}
        2/2 Yes high on usage usage 8.0 W 7.2 W Delivering 3^ 2
        2/3 Yes low off usage usage N/A - Searching 0 -
        """)
        a, b = self.data.pools
        self.assertEqual((a.name, a.unit, a.free), ("Member 1", "mW", 266000))
        self.assertEqual((b.name, b.free), ("Member 2", 142000))
        first, second, third = self.data.ports
        self.assertEqual((first.name, first.allocated, first.draw), ("1/2", 16100, 14300))
        self.assertIsNone(first.limit)
        self.assertIn("demoted", second.note)
        self.assertFalse(second.denied)
        self.assertIsNone(third.draw)
        self.assertIsNone(third.allocated)

    def test_unknown_column_order_stays_unknown(self):
        wrong = BT.replace("Rsrvd Draw", "Draw Rsrvd")
        self.assertFalse(parse(self.data, BRIEF, f"{wrong}\n1 Yes low off usage usage 5 W 15 W Delivering 3 2"))
        self.assertFalse(self.data.ports)
        self.assertTrue(self.data.notes)

    def test_each_command_needs_its_own_evidence(self):
        self.assertTrue(parse(self.data, SHOW, "Total Available Power : 240 W"))
        self.assertFalse(parse(self.data, BRIEF, "No information"))
        self.assertFalse(parse(self.data, "other", "Available: 240 W"))
        self.assertTrue(parse(self.data, BRIEF, "Available: 240 W"))
        self.assertEqual(len(self.data.pools), 1)

    def test_missing_and_unreliable_failover_stay_unknown(self):
        for reading in ("", "0 W", "500 W", "100 V", "220 W extra"):
            with self.subTest(reading):
                data = PowerData()
                parse(data, SHOW, f"""
                Total Available Power : 350 W
                Total Redundancy Power : 250 W
                Total Failover Power : {reading}
                Total Remaining Power : unknown
                Total Used Power : -10 W
                """)
                pool, = data.pools
                self.assertIsNone(pool.failover)
                self.assertIsNone(pool.free)
                self.assertIsNone(pool.used)

    def test_damaged_duplicate_and_conflicting_rows(self):
        parse(self.data, BRIEF, f"""
        Available: 150 W Used: 7 W Remaining: 143 W
        Available: 370 W Used: 7 W Remaining: 363 W
        {LEGACY}
        A1 | Yes low usage 17 W 0 W Searching 0
        A1 | Yes low usage 17 W 0 W Searching 0
        A2 | Yes low usage 17 W 0 W Searching 0
        A2 | Yes low usage 17 W 4 W Delivering 1
        A3 | Yes low usage 17 W 4 W
        A4 | Yes low usage 17 W 4 V Delivering 1
        """)
        self.assertFalse(self.data.pools)
        self.assertEqual([p.name for p in self.data.ports], ["A1"])
        self.assertTrue(self.data.notes)

    def test_shared_port_table_matches_qualified_members_only(self):
        headers = """Member 1 Power
                     Available: 150 W Used: 100 W Remaining: 50 W
                     Member 2 Power
                     Available: 300 W Used: 150 W Remaining: 150 W"""
        rows = [f"{i}/2 Yes high on usage usage 8 W 7 W Delivering 3 2" for i in (1, 2, 3)]
        parse(self.data, BRIEF, "\n".join([headers, BT, *rows]))
        self.assertEqual([port.pool for port in self.data.ports], ["Member 1", "Member 2", ""])
        self.assertTrue(self.data.partial)

    def test_matching_brief_supplies_missing_used_and_free_only(self):
        parse(self.data, SHOW, "Total Available Power : 370 W\nTotal Power Drawn : 210 W")
        parse(self.data, BRIEF, "Available: 370 W Used: 280 W Remaining: 90 W")
        pool, = self.data.pools
        self.assertEqual((pool.draw, pool.used, pool.allocated, pool.free), (210000, 280000, None, 90000))
        self.assertIn("Free from " + BRIEF, pool.note)
        self.assertIn("Used from " + BRIEF, pool.note)
