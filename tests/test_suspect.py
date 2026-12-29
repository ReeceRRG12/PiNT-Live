"""Synthetic assessment checks independent of the UI and switch access."""

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from pint_live.models import InterfaceEntry, LagEntry, ParsedSwitchData, Poll, PortExpectation, UnpolledSwitch
from pint_live.parsers import cisco_ios, hp_aruba, ruckus
from pint_live.saved_poll import load_poll, save_poll
from pint_live.suspect import MAX_MBPS, STATES, assess_ports


def _port(name="Gi1/0/1", speed="a-100", duplex="A-full", link="Up"):
    return InterfaceEntry(name, link, "Connected", duplex, speed, "No", "1")


def _switch(*ports, host="192.0.2.1", name="Core"):
    return ParsedSwitchData(host, name, interfaces=list(ports),
                            polled_at=datetime(2026, 12, 29, 10, tzinfo=timezone.utc))


class SuspectTests(unittest.TestCase):
    def test_local_regression_and_explicit_slow_device_survive_reopen(self):
        current = _switch(_port(), _port("Gi1/0/2"))
        current.expectations.append(PortExpectation("GigabitEthernet1/0/2", 100))
        before = _switch(_port("Gi1/0/2", "1G"), _port("GigabitEthernet1/0/1", "a-1000"))
        with tempfile.TemporaryDirectory() as folder, patch("socket.socket", side_effect=AssertionError):
            baseline = load_poll(save_poll(Poll([before]), Path(folder) / "baseline.json"))
            for poll in (Poll([current]), load_poll(save_poll(Poll([current]), Path(folder) / "current.json"))):
                slower, expected = assess_ports(poll, baseline)
                self.assertEqual((slower.state, expected.state), ("Regression", "Expected"))
                self.assertIs(slower.switch, poll.switches[0])
                self.assertIs(slower.interface, poll.switches[0].interfaces[0])
                self.assertIn("Known-good poll", slower.source)
                self.assertIn(baseline.switches[0].polled_at.isoformat(), slower.source)
                self.assertIn("1000 Mb/s", slower.expected)
                self.assertIn("100 Mb/s", slower.observed)
                self.assertIn("below", slower.evidence)
                self.assertIn("both ends", slower.next_check)
                self.assertEqual((expected.source, expected.expected), ("Port expectation", "100 Mb/s"))

    def test_real_parser_shapes_and_exact_fractional_speed(self):
        for parser, line, port, speed in (
            (cisco_ios, "Gi2/0/8 connected trunk a-full a-1000", "Gi2/0/8", 1000),
            (hp_aruba, "A3 1000T | No Yes Up 2500FDx MDIX off 0", "a3", 2500),
            (ruckus, "1/1/9 Up Forward Full 10G None Yes 1 0 0200.0000.0001", "Eth 1/1/9", 10000),
        ):
            with self.subTest(port=port):
                switch = _switch()
                parser._parse_interfaces(line, switch)
                switch.expectations = [PortExpectation(port, speed, "Full")]
                row, = assess_ports(Poll([switch]))
                self.assertEqual((row.state, row.expected), ("Expected", row.observed))

    def test_half_duplex_does_not_establish_a_peer_fault(self):
        switch = _switch(_port(duplex="A-half"))
        for expected, state in (("", "Half duplex"), ("Full", "Regression"), ("half", "Expected")):
            switch.expectations = [PortExpectation("Gi1/0/1", 100, expected)] if expected else []
            row, = assess_ports(Poll([switch]))
            self.assertEqual(row.state, state)
            self.assertIn("Half duplex", row.observed)
            if state != "Expected":
                self.assertIn("peer setting is unknown", row.evidence)
                self.assertNotIn("mismatch", row.evidence.lower())

    def test_inactive_and_unmeasured_are_never_regressions(self):
        for link, speed, duplex, state in (
            ("Disabled", "100", "Half", "Disabled"), ("ERR-DIS", "100", "Full", "Disabled"),
            ("Down", "100", "Full", "Down"), ("", "100", "Full", "Unknown"),
            ("Unclear", "100", "Full", "Unknown"), ("Up", "Auto", "", "Unmeasured"),
            ("Up", "1000", "Auto", "Unmeasured"), ("Up", "-", "Full", "Unmeasured"),
        ):
            with self.subTest(link=link, speed=speed):
                switch = _switch(_port(link=link, speed=speed, duplex=duplex))
                switch.expectations = [PortExpectation("Gi1/0/1", 1000, "Full")]
                row, = assess_ports(Poll([switch]))
                self.assertEqual(row.state, state)
                self.assertIn(row.state, STATES)
                if link != "Up":
                    self.assertNotIn("Mb/s", row.observed)

    def test_missing_or_ambiguous_baseline_rows_do_not_compare(self):
        switch = _switch(_port())
        cases = (
            Poll([]), Poll([], [UnpolledSwitch(switch.host, "No reply")]),
            Poll([_switch(_port(link="Down"))]), Poll([_switch(_port("Gi1/0/2"))]),
            Poll([_switch(_port(), _port("GigabitEthernet1/0/1"))]),
            Poll([_switch(_port()), _switch(_port(speed="1G"))]),
            Poll([_switch(_port(), name="Other")]),
            Poll([_switch(_port(), host="192.0.2.2"), _switch(_port(), host="192.0.2.3")]),
        )
        for baseline in cases:
            row, = assess_ports(Poll([switch]), baseline)
            self.assertEqual(row.state, "Unknown")
            self.assertTrue(row.evidence)
            self.assertTrue(row.next_check)

    def test_only_unique_uncontested_moves_match(self):
        switch = _switch(_port())
        before = _switch(_port(speed="1G"), host="192.0.2.7", name="CORE.")
        current = Poll([switch])
        baseline = Poll([before])
        self.assertEqual(assess_ports(current, baseline)[0].state, "Regression")
        current.unpolled = [UnpolledSwitch(before.host, "No reply")]
        self.assertEqual(assess_ports(current, baseline)[0].state, "Unknown")
        current.unpolled.clear()
        current.switches.append(_switch(_port(), host="192.0.2.8"))
        self.assertEqual([a.state for a in assess_ports(current, baseline)], ["Unknown", "Unknown"])
        current.switches.pop()
        switch.model, before.model = "ICX7150", "ICX7250"
        self.assertEqual(assess_ports(current, baseline)[0].state, "Unknown")

    def test_reused_address_does_not_claim_a_named_switch_at_another_address(self):
        old = Poll([_switch(_port(), name=""), _switch(_port(), host="192.0.2.7")])
        new = Poll([_switch(_port())])
        self.assertEqual(assess_ports(new, old)[0].state, "Unknown")
        self.assertEqual(assess_ports(old, new)[0].state, "Unknown")

    def test_partial_baselines_can_show_differences_but_cannot_confirm_a_match(self):
        current = Poll([_switch(_port())])
        previous = _switch(_port(speed="Auto"))
        self.assertEqual(assess_ports(current, Poll([previous]))[0].state, "Unknown")
        previous.interfaces[0] = _port(speed="1G", duplex="")
        self.assertEqual(assess_ports(current, Poll([previous]))[0].state, "Regression")
        current.switches[0].expectations = [PortExpectation("Gi1/0/1", 100, "auto")]
        self.assertEqual(assess_ports(current)[0].state, "Unknown")

    def test_normalised_collisions_do_not_select_the_last_row(self):
        switch = _switch(_port(), _port("GigabitEthernet1/0/1"))
        switch.expectations = [PortExpectation("Gi1/0/1", 1000)]
        self.assertEqual([r.state for r in assess_ports(Poll([switch]))], ["Unknown", "Unknown"])
        switch.interfaces.pop()
        switch.expectations.append(PortExpectation("GigabitEthernet1/0/1", 100))
        self.assertEqual(assess_ports(Poll([switch]))[0].state, "Unknown")

    def test_malformed_values_cannot_give_a_match_or_fault(self):
        switch = _switch(_port())
        for speed in (0, -1, True, 100.0, "100", MAX_MBPS + 1):
            switch.expectations = [PortExpectation("Gi1/0/1", speed, "invalid")]
            self.assertEqual(assess_ports(Poll([switch]))[0].state, "Unknown")
        switch.expectations = [PortExpectation("Gi1/0/1", 100)]
        for reported in ("0", "100/1000", "auto-100", "100BaseT", "1e2", "100.5M", "1G error"):
            switch.interfaces[0].speed = reported
            self.assertEqual(assess_ports(Poll([switch]))[0].state, "Unmeasured")

    def test_physical_members_only_and_faster_is_a_change(self):
        switch = _switch(_port(), _port("Gi1/0/2"), _port("Po1"), _port("Port-channel2"))
        switch.lags = [LagEntry("1", interface="Po1", members=["Gi1/0/1"])]
        switch.expectations = [PortExpectation("Gi1/0/1", 10)]
        self.assertEqual([r.state for r in assess_ports(Poll([switch]))], ["Changed", "No baseline"])
        self.assertEqual(assess_ports(Poll([])), [])
