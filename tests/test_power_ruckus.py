"""Synthetic FastIron static and dynamic PoE replies."""

import unittest

from pint_live.parsers.power_ruckus import parse
from pint_live.poe import PowerData, headroom, remaining


_CAPACITY = "Power Capacity: Total is 370000 mWatts. Current Free is 90000 mWatts."
_TABLE = """Port    Admin Oper ---Power(mWatts)--- PD Type PD Class Pri Fault/
            State State    Consumed   Allocated                     Error
-------------------------------------------------------------------------"""


def _read(*lines):
    data = PowerData()
    parse(data, "show inline power", "\r\n".join(lines))
    return data


class FastIronPowerTests(unittest.TestCase):
    def test_only_recognised_evidence_in_this_reply_returns_true(self):
        data = PowerData()
        self.assertTrue(parse(data, "show inline power", _CAPACITY))
        self.assertTrue(parse(data, "show inline power", _TABLE + "\n1/1/1 On Denied n/a --"))
        self.assertFalse(parse(data, "show inline power", "Unrecognised output"))
        self.assertFalse(parse(data, "show inline power", _TABLE + "\n1/1/1 invalid"))
        self.assertFalse(parse(data, "show inline power detail", _CAPACITY))

    def test_standalone_pool_and_port_states(self):
        data = _read(_CAPACITY, "Power Allocations: Requests Honored 48 times", _TABLE,
                     "1/1/1 On On 15200 30000 802.3at Class 4 3 n/a",
                     "1/1/2 On Off 0 30000 n/a n/a 2 n/a",
                     "1/1/3 On Non-PD 0 0 n/a n/a 3 n/a", "Total 210000 280000")
        pool, = data.pools
        self.assertEqual((pool.name, pool.unit, pool.budget, pool.draw, pool.allocated, pool.free),
                         ("Switch", "mW", 370000, 210000, 280000, 90000))
        self.assertEqual([(p.name, p.pool, p.status, p.draw, p.allocated) for p in data.ports], [
            ("1/1/1", "Switch", "On", 15200, 30000), ("1/1/2", "Switch", "Off", 0, 30000),
            ("1/1/3", "Switch", "Non-PD", 0, 0),
        ])
        self.assertFalse(any(p.denied for p in data.ports))
        self.assertIsNone(pool.failover)
        self.assertFalse(data.notes)

    def test_denial_is_explicit_and_non_numeric_fields_stay_unknown(self):
        data = _read("Power Capacity: Total is 370 Watts. Current Free is 0 mWatts.", _TABLE,
                     "1/1/1 On Denied n/a -- n/a n/a 3 lack of power",
                     "1/1/2 On Off 0 0 n/a n/a 3 internal h/w fault",
                     "Total n/a 370000")
        pool, = data.pools
        self.assertEqual((pool.budget, pool.free, pool.draw, pool.allocated), (370000, 0, None, 370000))
        self.assertEqual([(p.denied, p.draw, p.allocated) for p in data.ports],
                         [(True, None, None), (False, 0, 0)])

    def test_dynamic_unit_and_reservations_are_distinct(self):
        data = _read("Power Capacity: Total/Reserved/Unconsumed is 370.0/30.0/160.0 Watts.",
                     _TABLE, "1/1/1 On On 20345 30000* 2P-IEEE Class 4 2 n/a", "Total 210000 280000")
        pool, = data.pools
        port, = data.ports
        self.assertEqual((pool.unit, pool.budget, pool.allocated, pool.draw, pool.free),
                         ("W", 370000, 280000, 210000, None))
        self.assertIn("Reserved 30.0 W", pool.note)
        self.assertIn("Unconsumed 160.0 W", pool.note)
        self.assertIn("mW", pool.note)
        self.assertEqual((port.unit, port.allocated), ("mW", 30000))
        self.assertIn("Dynamic", port.note)

    def test_device_grand_total_is_not_another_module(self):
        lines = [_CAPACITY, _TABLE, "1/1/1 On On 12000 15000", "Total 12000 15000",
                 _TABLE, "2/1/1 On On 7300 10000", "Total 7300 10000"]
        pool, = _read(*lines, "Grand Total 19300 25000").pools
        self.assertEqual((pool.draw, pool.allocated, pool.free), (19300, 25000, 90000))
        partial, = _read(*lines).pools
        self.assertIsNone(partial.draw)
        self.assertIsNone(partial.allocated)

    def test_member_capacity_blocks_do_not_share_a_grand_total(self):
        data = _read(_CAPACITY, _TABLE, "1/1/1 On On 12340 15000", "Total 210000 280000",
                     "Power Capacity: Total is 100 W. Current Free is 80.5 W.",
                     _TABLE.replace("mWatts", "Watts"), "2/1/2 On On 13.125 19.5",
                     "Total 13.125 19.5", "Grand Total 223.125 299.5")
        self.assertEqual([(p.name, p.budget, p.draw, p.allocated, p.free) for p in data.pools],
                         [("Member 1", 370000, 210000, 280000, 90000),
                          ("Member 2", 100000, 13125, 19500, 80500)])
        self.assertEqual([(p.name, p.unit, p.pool) for p in data.ports],
                         [("1/1/1", "mW", "Member 1"), ("2/1/2", "W", "Member 2")])

    def test_incomplete_or_unfamiliar_rows_do_not_manufacture_totals(self):
        for header in (_TABLE.replace("mWatts", "amps"), _TABLE.replace("Consumed", "Adjusted"), ""):
            with self.subTest(header=header):
                data = _read(_CAPACITY, header, "1/1/1 On On 12000 15000", "Total 12000 15000")
                self.assertFalse(data.ports)
                pool, = data.pools
                self.assertEqual((pool.budget, pool.draw, pool.allocated), (370000, None, None))
                self.assertTrue(data.notes)
        partial = _read(_TABLE, "1/1/1 On On 12000 15000", "Total 12000")
        self.assertEqual(len(partial.ports), 1)
        self.assertFalse(partial.pools)
        self.assertFalse(_read("Power Allocations: Requests Honored 100 times").pools)

    def test_partial_capacity_and_a_missing_module_total(self):
        first, = _read("Power Capacity: Total is 370 Watts. Current Free is n/a.").pools
        self.assertEqual((first.budget, first.free), (370000, None))
        second, = _read("Power Capacity: Total is n/a.", "Current Free is 50 W.").pools
        self.assertEqual((second.budget, second.free), (None, 50000))
        third, = _read(_CAPACITY, _TABLE, "1/1/1 On On 12000 15000", "Total 12000 15000",
                       _TABLE, "1/2/1 On On 7300 10000").pools
        self.assertEqual((third.budget, third.draw, third.allocated), (370000, None, None))

    def test_duplicate_units_and_ports_are_withheld(self):
        data = _read(_CAPACITY, _TABLE, "1/1/1 On On 12000 15000", "Total 12000 15000",
                     _CAPACITY, _TABLE, "1/1/1 On Denied 0 0 private-marker", "Total 0 0")
        self.assertFalse(data.pools)
        self.assertFalse(data.ports)
        self.assertTrue(data.notes)
        self.assertNotIn("private-marker", repr(data))

    def test_subtotal_needs_one_complete_table_and_identifiable_module(self):
        for rows in [
            [_TABLE, "Total 12000 15000"],
            [_TABLE, "1/1/1 On On 12000 15000", "Total 12000 15000", _TABLE, "Grand Total 210000"],
            [_TABLE, "1/1/1 On On 12000 15000", "Total 12000 15000", _TABLE],
            [_TABLE, _TABLE, "1/1/1 On On 12000 15000", "Total 12000 15000"],
            [_TABLE, "1/1/1 On On 12000 15000", "Total 12000 15000", "Port Admin Oper"],
        ]:
            with self.subTest(rows=rows):
                data = _read(_CAPACITY, *rows)
                pool, = data.pools
                self.assertEqual((pool.budget, pool.free, pool.allocated), (370000, 90000, None))
                self.assertTrue(data.partial)
                self.assertIsNone(headroom(pool)[0])
                self.assertIsNone(remaining(pool, 6, 15000))

    def test_valid_grand_total_resolves_incomplete_module_coverage(self):
        data = _read(_CAPACITY, _TABLE, "1/1/1 On On 12000 15000", "Total 12000 15000",
                     _TABLE, "Grand Total 210000 280000")
        self.assertTrue(data.partial)
        self.assertEqual(headroom(data.pools[0])[0], 90000)
