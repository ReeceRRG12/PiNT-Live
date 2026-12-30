"""Multicast membership is scoped to a poll row, a VLAN and a group."""

import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from pint_live.av import cisco_ios, multicast
from pint_live.av.collect import collect_av
from pint_live.av.models import Evidence, Igmp
from pint_live.av.multicast import MulticastIndex, Scope
from pint_live.models import Poll, UnpolledSwitch
from pint_live.saved_poll import load_poll, save_poll
from pint_live.switch_map import build_map
from pint_live.ui import app, theme
from pint_live.ui.multicast import MulticastGroups
from scripts.multicast_example import GROUP, sample, write
from tests.qt import WindowCase, parsed, qt, text_of


def index(poll):
    return MulticastIndex(build_map(poll), poll.av_vlans)


def entries(result, vlan="20", address=GROUP):
    return [(row.node.short, row.role, row.reported, row.target) for row in result.rows(Scope(vlan, address))]


class MulticastTests(unittest.TestCase):
    def test_one_uplink_two_downstream_ports_and_separate_router_evidence(self):
        result = index(sample())
        self.assertEqual(result.scopes, [Scope("20", GROUP), Scope("30", GROUP), Scope("20"), Scope("30")])
        self.assertEqual(entries(result), [
            ("Core", "Member", "Po7", "Po7"),
            ("Hall", "Member", "Gi1/0/8", "Gi1/0/8"),
            ("Hall", "Member", "Gi1/0/9", "Gi1/0/9"),
            ("Core", "Router", "Gi1/0/1", "Gi1/0/1"),
            ("Hall", "Router", "Po7", "Po7"),
            ("Stage", "Coverage", "Read unavailable", ""),
        ])
        self.assertEqual(entries(result, "30"), [
            ("Hall", "Member", "Gi1/0/10", "Gi1/0/10"),
            ("Stage", "Coverage", "Read unavailable", ""),
            ("Core", "Coverage", "Explicitly empty", ""),
        ])
        self.assertEqual(result.rows(Scope("30", GROUP))[0].sources, ("192.0.2.7",))

    def test_aliases_sources_router_and_individual_lag_member(self):
        poll = sample()
        core = poll.switches[1]
        core.av.igmp["20"].groups += [
            f"(*, {GROUP}) on Port-channel7",
            f"(192.0.2.3, {GROUP}) on Po7",
            f"(192.0.2.3, {GROUP}) on Port-channel7",
            f"(192.0.2.4, {GROUP}) on Gi1/0/23",
        ]
        core.av.igmp["20"].observed_routers = "Po7, Po7, Router"
        rows = [r for r in index(poll).rows(Scope("20", GROUP)) if r.node.record is core]
        self.assertEqual([(r.role, r.target) for r in rows],
                         [("Member", "Po7"), ("Member", "Gi1/0/23"), ("Router", "Po7"), ("Router", "")])
        self.assertEqual(rows[0].sources, ("", "*", "192.0.2.3"))
        self.assertEqual((rows[1].sources, rows[1].bundle), (("192.0.2.4",), "Po7"))

    def test_duplicate_names_unknown_and_ambiguous_ports_never_guess(self):
        first = parsed(ports=("Gi1", "GigabitEthernet1"), av=Evidence("Cisco IOS", {
            "20": Igmp(groups=[f"{GROUP} on Gi1, Gi2"]),
        }))
        second = parsed("192.0.2.2", ports=("Gi1",), av=Evidence("Cisco IOS", {
            "20": Igmp(groups=[f"{GROUP} on Gi1"]),
        }))
        rows = index(Poll([first, second])).rows(Scope("20", GROUP))
        self.assertEqual([r.issue for r in rows], ["Ambiguous port", "Unknown port", ""])
        self.assertEqual([r.target for r in rows], ["", "", "Gi1"])
        self.assertNotEqual(rows[0].node.label, rows[2].node.label)
        self.assertIs(rows[2].node.record, second)

    def test_legacy_unknown_members_and_missing_scope(self):
        result = index(sample("legacy"))
        self.assertEqual(entries(result), [
            ("Stage", "Group", "Ports unknown", ""),
            ("Stage", "Unclassified", "unresolved entry on Gi1/0/1", ""),
        ])
        self.assertEqual(entries(result, "30", ""), [("Stage", "Coverage", "VLAN not covered", "")])
        self.assertFalse(index(sample("ordinary")).scopes)

    def test_unsupported_unpolled_and_configuration_only(self):
        first = parsed(av=Evidence("HP/Aruba", {
            "*": Igmp(active="192.0.2.55", groups=[GROUP]),
            "20": Igmp(querier="Enabled", routers="Trk1", snooping="Enabled"),
        }))
        second = parsed("192.0.2.2", "Other", av=Evidence("Unknown", gaps=["Unsupported platform. IGMP and QoS unknown."]))
        poll = Poll([first, second], [UnpolledSwitch("Booth", "Timed out")], av_vlans=["20"])
        result = index(poll)
        self.assertFalse(result.groups)
        rows = result.rows(Scope("20"))
        self.assertEqual([r.reported for r in rows], ["Group data unknown", "Unsupported platform", "Switch not read"])
        self.assertFalse(rows[0].reading.igmp.active)
        self.assertFalse(any(r.target for r in rows))
        self.assertEqual(result.rows(Scope(""))[0].role, "Unclassified")

    def test_conflicting_and_out_of_scope_evidence(self):
        record = parsed(av=Evidence("Ruckus", {
            "20": Igmp(groups=["None", f"{GROUP} on e1/1/1"]),
            "30": Igmp(groups=[f"{GROUP} on 1/1/1"]),
            "030": Igmp(groups=["None"]),
            "40": Igmp(groups=[f"{GROUP} on 1/1/1"]),
        }))
        result = index(Poll([record], av_vlans=["20"]))
        self.assertEqual(result.rows(Scope("20"))[0].reported, "Conflicting evidence")
        self.assertEqual(result.rows(Scope("30"))[0].reported, "Ambiguous VLAN")
        self.assertNotIn(Scope("30", GROUP), result.groups)
        self.assertEqual(result.rows(Scope("40", GROUP))[0].target, "1/1/1")
        self.assertEqual(len(result.rows(Scope(""))), 2)

    def test_range_budget_is_visible_and_cannot_create_a_partial_list(self):
        record = parsed(ports=("A1", "A2"), av=Evidence("HP/Aruba", {
            "20": Igmp(groups=[f"{GROUP} on A1-A3"], observed_routers="Trk1-Trk2"),
        }))
        with patch.object(multicast, "MAX_OBSERVATIONS", 2):
            result = index(Poll([record]))
        self.assertTrue(result.limited)
        self.assertFalse(result.groups)
        self.assertEqual(result.rows(Scope("20"))[0].reported, "Index limit reached")

    def test_collector_rejects_refused_output_and_preserves_wrapped_group(self):
        class Session:
            def __init__(self, reply):
                self.commands = []
                self.reply = reply

            def send_command(self, command, read_timeout):
                self.commands.append((command, read_timeout))
                return self.reply if command == "show ip igmp snooping groups" else ""

        a, b = parsed(ports=("Gi1", "Gi2")), parsed("192.0.2.2", "Second")
        for switch, reply in [(a, f"20 {GROUP} igmp v2 Gi1,\n    Gi2, Gi1"),
                              (b, f"% Permission denied\n20 {GROUP} igmp v2 Gi1")]:
            session = Session(reply)
            collect_av(switch, "Cisco IOS", session, lambda: False)
            self.assertEqual(session.commands, [(command, 60) for command in cisco_ios.COMMANDS])
        rows = index(Poll([a, b], av_vlans=["20"])).rows(Scope("20", GROUP))
        self.assertEqual([r.reported for r in rows], ["Gi1", "Gi2", "Read unavailable"])
        self.assertNotIn("Permission denied", repr(b.av))


class MulticastFlow(WindowCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.assertEqual, self.logins, [])
        self.addCleanup(theme.apply, theme.MIDNIGHT)
        self.page = self.window.map_page
        write(self.folder)

    def opened(self, name):
        self.choose_file(self.folder / f"{name}.json")
        self.window.open_poll()
        self.window.go(app.MAP)
        qt.processEvents()
        self.assertIsNone(self.page._group_scope)

    def test_reopen_and_jump_from_each_role_to_map_and_results(self):
        self.assertFalse(self.page.groups_button.isEnabled())
        self.opened("shared")
        for i, expected in enumerate(entries(index(sample()))):
            def choose(form, focus):
                form.table.select(form.table.items[i])
                form.jump.click()
                return form._result

            self.page._filter("no current matches")
            with patch.object(MulticastGroups, "run", choose):
                self.page._groups()
            qt.processEvents()
            node = self.page._shown[self.page.main.currentRow()]
            self.assertEqual(node.short, expected[0])
            if not expected[3]:
                self.assertFalse(self.page.results_button.isEnabled())
                continue
            self.assertEqual(self.page.details.currentItem().port.entry.port, expected[3])
            self.page.results_button.click()
            result, = self.window.results.table.selection()
            self.assertEqual((result.switch.hostname, result.entry.port), (expected[0], expected[3]))
            self.window.go(app.MAP)

    def test_keyboard_source_search_sample_time_and_no_stale_navigation(self):
        self.opened("shared")
        self.window.resize(1000, 560)
        for mode in (theme.DAYLIGHT, theme.MIDNIGHT):
            theme.apply(mode)
            form = MulticastGroups(self.window, self.page.graph, self.page._av_vlans)
            self.addCleanup(form.close)
            form.show()
            qt.processEvents()
            self.assertTrue(form.rect().contains(form.panel.geometry()))
            self.assertEqual(form.scope, Scope("20", GROUP))
            form.search.setFocus()
            QTest.keyClicks(form.search, "192.0.2.7")
            QTest.keyClick(form.search, Qt.Key_Return)
            self.assertTrue(form.groups.hasFocus())
            self.assertEqual(form.scope, Scope("30", GROUP))
            self.assertIn("192.0.2.30", form.detail.text())
            self.assertIn(form.current.node.record.polled_at.isoformat(sep=" "), form.detail.text())
            form.search.setText("no match")
            self.assertFalse(form.jump.isEnabled())
            self.assertFalse(form.table.items)
            form.search.clear()
            form.groups.select(form.groups.items[1])
            form.table.setFocus()
            QTest.keyClick(form.table, Qt.Key_Return)
            self.assertEqual(form._result.target, "Gi1/0/10")
            form.close()

    def test_legacy_and_ordinary_explanations_after_open(self):
        self.opened("legacy")
        legacy = MulticastGroups(self.window, self.page.graph, self.page._av_vlans)
        self.addCleanup(legacy.close)
        legacy.table.select(legacy.table.items[1])
        self.assertEqual(legacy.jump.text(), "Show switch")
        self.assertIn("unresolved entry on Gi1/0/1", legacy.detail.text())
        poll = load_poll(self.folder / "legacy.json")
        save_poll(poll, self.folder / "saved.json")
        self.assertEqual(poll, load_poll(self.folder / "saved.json"))
        self.opened("ordinary")
        ordinary = MulticastGroups(self.window, self.page.graph, self.page._av_vlans)
        self.addCleanup(ordinary.close)
        self.assertTrue(ordinary.index.ordinary)
        self.assertIsNone(ordinary.current)
        self.assertIn("no AV evidence", " ".join(text_of(ordinary)))
