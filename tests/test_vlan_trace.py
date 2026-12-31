"""Trace only the loaded poll, keeping route uncertainty and individual port evidence."""

import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from pint_live.models import InterfaceEntry, NeighborEntry
from pint_live.saved_poll import load_poll
from pint_live.switch_map import build_map
from pint_live.ui import app, theme
from pint_live.ui.vlan_trace import PortPicker, VlanTrace
from pint_live.vlan_trace import Point, choices, trace
from scripts.vlan_example import CASES, sample, write
from tests.qt import WindowCase, qt


def endpoints(graph):
    start = Point(graph.switches[0], "Gi1/0/1")
    finish = Point(next(n for n in graph.switches if n.short == "Hall"), "Gi1/0/8")
    return start, finish


def inspect(poll):
    graph = build_map(poll)
    return trace(graph, *endpoints(graph), "20")


class TraceTests(unittest.TestCase):
    def test_consistent_and_reversed(self):
        graph = build_map(sample())
        start, finish = endpoints(graph)
        for a, b in ((start, finish), (finish, start)):
            result = trace(graph, a, b, "0020")
            path, = result.paths
            self.assertTrue(path.reached)
            self.assertFalse(result.limited or result.cycle or path.first_issue)
            self.assertEqual(path.steps[0].incoming, a)
            self.assertEqual(path.steps[-1].outgoing, b)
            self.assertEqual(path.last_verified.label, "Hop 2")
            self.assertIn("cannot prove packet delivery", result.summary)
            self.assertTrue(all(not s.gap for s in path.steps))
            self.assertEqual(path.steps[1].incoming.node, path.steps[2].outgoing.node)

    def test_missing_tag_and_native_mismatch_are_located_at_both_ends(self):
        for case, fault in (("missing-tag", "Missing tag"), ("native-mismatch", "Native VLAN mismatch")):
            path, = inspect(sample(case)).paths
            self.assertIs(path.last_verified, path.steps[1])
            issue = path.first_issue
            self.assertEqual((issue.label, issue.fault), ("Hop 2", fault))
            self.assertEqual((issue.outgoing.label, issue.incoming.label), ("Core / Po7", "Hall / Po7"))
            self.assertIn("Parent bundle Po7", issue.far.detail)
            self.assertIn("Last verified hop 1", path.summary)

    def test_a_missing_vlan_is_named_before_a_native_mismatch(self):
        poll = sample("native-mismatch")
        poll.switches[2].lags[0].tagged_vlans = "30 (Control)"
        path, = inspect(poll).paths
        self.assertEqual(path.first_issue.fault, "Missing tag · Native VLAN mismatch")

    def test_first_issue_and_unverified_prefix(self):
        poll = sample("missing-tag")
        poll.switches[0].interfaces[1].state = "Blocking"
        path, = inspect(poll).paths
        self.assertEqual(path.first_issue.fault, "Blocked link")
        self.assertEqual(path.steps[2].fault, "Missing tag")
        self.assertIsNone(path.last_verified)
        poll.switches[0].interfaces[1].state = "Learning"
        path, = inspect(poll).paths
        self.assertEqual(path.steps[1].gap, "Forwarding unknown")
        self.assertEqual(path.first_issue.label, "Hop 2")
        self.assertIsNone(path.last_verified)

    def test_connected_ports_pass_and_say_forwarding_was_not_read(self):
        poll = sample()
        for switch in poll.switches:        # What a Cisco or HP/Aruba poll can say.
            for entry in switch.interfaces:
                entry.state = "Connected"
            for lag in switch.lags:
                lag.state = ""
        path, = inspect(poll).paths
        self.assertEqual(path.last_verified.label, "Hop 2")
        self.assertEqual({s.status for s in path.steps}, {"Evidence agrees · forwarding not read"})
        self.assertIn("Forwarding was not read on every port", path.summary)
        self.assertNotIn("not read", inspect(sample()).paths[0].summary)

    def test_uplinks_with_only_tagged_vlans_are_verified(self):
        poll = sample()
        stage, core, _ = poll.switches
        for entry in (stage.interfaces[1], core.interfaces[0]):
            entry.untagged_vlan, entry.pvid = "", "N/A"
        path, = inspect(poll).paths
        self.assertEqual((path.last_verified.label, path.steps[1].status), ("Hop 2", "Evidence agrees"))
        core.warnings.append("show running-config was cut short")
        path, = inspect(poll).paths
        self.assertEqual(path.steps[1].gap, "Native VLAN unknown")

    def test_phones_do_not_hide_the_switch_that_did_not_answer(self):
        poll = sample("unreadable")
        stage = poll.switches[0]
        for number in range(2, 16):
            port = f"Gi1/0/{number}"
            stage.interfaces.append(InterfaceEntry(port, "Up", "Forward", "Full", "1G", "No", "20"))
            stage.neighbors.insert(0, NeighborEntry("LLDP", port, f"phone-{number}", med_device="Endpoint Class III"))
        result = inspect(poll)
        self.assertEqual([p.steps[-1].gap for p in result.paths], ["192.0.2.2 did not answer"])
        self.assertFalse(result.limited)

    def test_blocked_member_keeps_parent_and_other_state(self):
        path, = inspect(sample("blocked-member")).paths
        self.assertIsNone(path.first_issue)
        self.assertIn("Blocked member Gi1/0/24", path.steps[2].gap)
        self.assertIn("Gi1/0/23 Up/Forward", path.steps[2].far.detail)
        self.assertEqual(path.last_verified.label, "Hop 1")

    def test_unanswered_switch_cannot_join_the_two_reports(self):
        result = inspect(sample("unreadable"))
        path, = result.paths
        self.assertFalse(path.reached)
        self.assertIsNone(path.last_verified)
        self.assertIsNone(path.first_issue)
        self.assertEqual(path.steps[-1].outgoing.port, "Gi1/0/24")
        self.assertIsNone(path.steps[-1].incoming)
        self.assertIn("192.0.2.2 did not answer", path.steps[-1].gap)
        self.assertIn("Timed out", path.steps[-1].source)

    def test_unresolved_neighbours_are_kept_separate_from_failed_switch(self):
        poll = sample("unreadable")
        poll.switches[0].neighbors.append(NeighborEntry("LLDP", "Gi1/0/1", "Unknown"))
        result = inspect(poll)
        self.assertEqual(len(result.paths), 2)
        self.assertFalse(any(path.reached for path in result.paths))
        self.assertEqual({p.steps[-1].gap for p in result.paths},
                         {"Missing peer", "192.0.2.2 did not answer"})
        with patch("pint_live.vlan_trace.MAX_PATHS", 1):
            result = inspect(poll)
            self.assertTrue(result.limited)
            self.assertEqual(len(result.paths), 1)

    def test_active_and_blocked_routes_retain_separate_findings(self):
        poll = sample("loop")
        poll.switches[0].interfaces[-1].state = "Blocking"
        direct, longer = inspect(poll).paths
        self.assertEqual(direct.first_issue.fault, "Blocked link")
        self.assertIsNone(direct.last_verified)
        self.assertIsNone(longer.first_issue)
        self.assertEqual(longer.last_verified.label, "Hop 2")

    def test_no_reciprocal_confirmation_no_fault(self):
        poll = sample("native-mismatch")
        poll.switches[2].neighbors.clear()
        path, = inspect(poll).paths
        self.assertIsNone(path.first_issue)
        self.assertIn("One-sided", path.steps[2].gap)
        self.assertEqual(path.last_verified.label, "Hop 1")

    def test_loop_and_limits_report_uncertainty(self):
        poll = sample("loop")
        result = inspect(poll)
        self.assertTrue(result.cycle)
        self.assertIn("actual path uncertain", result.summary)
        self.assertEqual([len(p.steps) for p in result.paths], [3, 4])
        self.assertEqual([p.last_verified.incoming.port for p in result.paths], ["Gi1/0/22", "Po7"])
        for bound in ("MAX_HOPS", "MAX_PATHS", "MAX_STEPS", "MAX_VISITS"):
            with self.subTest(limit=bound), patch("pint_live.vlan_trace." + bound, 1):
                result = inspect(poll)
                self.assertTrue(result.limited)
                self.assertIn("limit", result.summary)
                self.assertLessEqual(len(result.paths), 1)

    def test_conflicting_identity_and_broken_reports(self):
        poll = sample()
        stage, core, hall = poll.switches
        stage.neighbors[0].issue = "Port description only"
        core.neighbors[0].issue = "No reliable port"
        path, = inspect(poll).paths
        self.assertFalse(path.reached)
        self.assertIsNone(path.first_issue)
        self.assertIn("Port description", path.steps[-1].gap)
        stage.neighbors.clear()
        path, = inspect(poll).paths
        self.assertIn("No onward", path.steps[-1].gap)

    def test_same_switch_unknown_endpoints_and_bad_vlan_input(self):
        graph = build_map(sample())
        a, b = endpoints(graph)
        for text in ("", "0", "4095", "-1", "20,30", "0x14", "２０"):
            with self.assertRaises(ValueError):
                trace(graph, a, b, text)
        for dest in (a, Point(a.node, "absent"), endpoints(build_map(sample()))[1]):
            with self.assertRaises(ValueError):
                trace(graph, a, dest, "20")
        near = Point(a.node, "Gi1/0/24")
        path, = trace(graph, a, near, "20").paths
        self.assertEqual(len(path.steps), 2)
        self.assertTrue(path.reached)
        self.assertIsNone(path.last_verified)

    def test_ambiguous_alias_cannot_select_a_port(self):
        from dataclasses import replace
        data = sample()
        first = data.switches[0]
        first.interfaces.append(replace(first.interfaces[0], port="GigabitEthernet1/0/1"))
        graph = build_map(data)
        self.assertNotIn(endpoints(graph)[0], choices(graph))
        with self.assertRaises(ValueError):
            trace(graph, *endpoints(graph), "20")


class TraceFlow(WindowCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.assertEqual, self.logins, [])
        self.addCleanup(theme.apply, theme.MIDNIGHT)
        self.page = self.window.map_page

    def opened(self, case):
        self.choose_file(self.folder / (case + ".json"))
        self.window.open_poll()
        self.window.go(app.MAP)
        qt.processEvents()

    def test_reopen_all_six_and_exact_navigation(self):
        write(self.folder)
        for case in CASES:
            self.opened(case)
            self.assertTrue(self.page.trace_button.isEnabled())
            self.assertIsNone(self.page._trace_request)
            self.assertEqual(inspect(load_poll(self.folder / (case + ".json"))).summary,
                             inspect(sample(case)).summary)
        self.opened("missing-tag")
        self.page._filter("Stage")
        for name, expected in (("near", "Core"), ("far", "Hall")):
            def choose(form, focus):
                if form.request is None:
                    form.points = list(endpoints(form.graph))
                    form.vlan.setText("20")
                    form.go.click()
                self.assertEqual(form.current.fault, "Missing tag")
                getattr(form, name).click()
                return form._result

            with patch.object(VlanTrace, "run", choose):
                self.page._trace()
            qt.processEvents()
            current = self.page.details.currentItem().port
            self.assertEqual((current.switch.hostname, current.entry.port), (expected, "Po7"))
        self.page.results_button.click()
        port, = self.window.results.table.selection()
        self.assertEqual((port.switch.hostname, port.entry.port), ("Hall", "Po7"))
        self.opened("loop")
        self.assertIsNone(self.page._trace_request)

    def test_a_retry_behind_an_open_trace_keeps_the_ports_that_are_still_there(self):
        poll = sample("native-mismatch")
        poll.switches[2].lags[0].tagged_vlans = "30 (Control)"
        self.page.set_poll(poll)

        def first(form, focus):
            form.points = list(endpoints(form.graph))
            form.vlan.setText("20")
            form.go.click()
            self.assertTrue(form.source.text().endswith("Missing tag · Native VLAN mismatch · 1 vs 99"))
            self.page.set_poll(poll)            # The retry finishes.

        def again(form, focus):
            self.assertEqual(tuple(form.points), endpoints(form.graph))
            self.assertTrue(form.result.paths[0].reached)
            poll.switches[0].interfaces.pop(0)
            self.page.set_poll(poll)

        def without(form, focus):
            self.assertEqual((form.points[0], form.points[1].label), (None, "Hall / Gi1/0/8"))
            self.assertIn("Choose both ports", form.summary.text())

        for step in (first, again, without):
            with patch.object(VlanTrace, "run", step):
                self.page._trace()

    def test_searchable_ports_keyboard_and_compact_both_themes(self):
        self.polled(*sample("loop").switches)
        self.window.go(app.MAP)
        graph = self.page.graph
        self.window.resize(1000, 560)
        for mode in (theme.DAYLIGHT, theme.MIDNIGHT):
            theme.apply(mode)
            form = VlanTrace(self.window, graph)
            self.addCleanup(form.close)
            form.show()
            qt.processEvents()
            for i, text in enumerate(("Stage Gi1/0/1", "Hall Gi1/0/8")):
                def pick(picker, focus):
                    picker.search.setText(text)
                    picker.accept()
                    return picker._result
                with patch.object(PortPicker, "run", pick):
                    form.pick[i].click()
            self.assertEqual(tuple(form.points), endpoints(graph))
            form.vlan.setText("20")
            form.vlan.setFocus()
            QTest.keyClick(form.vlan, Qt.Key_Return)
            qt.processEvents()
            self.assertIsNone(form._result)
            self.assertEqual(form.count.text(), "1 of 2")
            form.next.click()
            self.assertEqual(form.current.incoming.port, "Po7")
            self.assertIn("Core", form.details[0].text())
            self.assertIn("Hall", form.details[1].text())
            self.assertEqual(form.size(), self.window.size())
            self.assertLessEqual(form.panel.width(), self.window.width())
            self.assertLessEqual(form.panel.height(), self.window.height())
            form.back.click()
            self.assertEqual(form.current.incoming.port, "Gi1/0/22")
            form.vlan.setText("20-30")
            self.assertFalse(form.table.items or form.near.isEnabled() or form.far.isEnabled())
            form.go.click()
            self.assertIn("4094", form.summary.text())
            form.close()
