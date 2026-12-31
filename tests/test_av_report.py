"""End-to-end replays, with deliberately partial or conflicting evidence."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from pint_live.av.collect import DRIVERS, collect_av
from pint_live.av.models import Evidence, Igmp, Qos
from pint_live.av.report import analyse, FAULT, OBS, UNKNOWN, vlan_ids
from pint_live.av.topology import topology
from pint_live.core.polling import PollCancelled
from pint_live.core.workspace import Workspace
from pint_live.exporters.excel import export
from pint_live.models import InterfaceEntry, MacEntry, NeighborEntry, ParsedSwitchData, Poll, VlanEntry
from pint_live.saved_poll import SavedPollError, load_poll, save_poll
from scripts.av_example import BOOTH, CORE, STAGE, Replay, booth, core, sample, stage


def _faults(poll):
    return [finding for finding in analyse(poll).findings if finding.level == FAULT]


def _trunk(tags="20", native="", name="TEST", host=STAGE):
    return ParsedSwitchData(
        host, name, interfaces=[InterfaceEntry("Gi1", "Up", "Connected", "", "", "Yes", "",
                                              untagged_vlan=native, tagged_vlans=tags)],
        av=Evidence("Cisco IOS", qos={"Gi1": Qos(handling="reset", reason="DSCP 46 to 0")}),
    )


class FindingsTests(unittest.TestCase):
    def test_three_vendor_network_and_two_ends_of_one_aggregate(self):
        poll = sample()
        self.assertFalse(poll.unpolled)
        self.assertEqual(len(poll.switches), 3)
        findings = _faults(poll)
        self.assertEqual([(f.check, f.vlan) for f in findings], [
            ("Possible DSCP break", "20"), ("Fast leave on a shared port", "20"),
            ("Inconsistent snooping", "20"), ("No active querier seen", "30"),
        ])
        link = findings[0]
        for word in ("STAGE", "CORE", "Po2", "lg6"):
            self.assertIn(word, link.where)
        for word in ("LLDP", "LAG", "Gi1/0/1", "Gi1/0/2", "AUDIO-IN", "34/46/56", "DSCP 0", "best effort"):
            self.assertIn(word, link.evidence)
        self.assertTrue(all(all(f.values) for f in analyse(poll).findings))

    def test_healthy_inherited_trust_and_equivalent_policy(self):
        poll = sample(healthy=True)
        self.assertFalse(_faults(poll))
        report = analyse(poll)
        links = [f for f in report.findings if f.check == "Uplink DSCP"]
        self.assertEqual([(f.sheet, f.level) for f in report.findings if f.check == "Coverage"],
                         [("QoS", UNKNOWN)])
        self.assertEqual([f.level for f in links], [OBS] * 3)
        self.assertIn("preserves DSCP", links[0].evidence)
        self.assertIn("default", links[1].evidence)
        self.assertIn("Diff-services", links[1].evidence)
        self.assertNotIn("Gi1/0/3", poll.switches[0].av.qos)
        self.assertIn("lg6", next(row for row in report.qos if row[2] == "1/1/21")[9])

    def test_missing_trust_and_absent_peer_are_not_faults(self):
        switch = _trunk()
        switch.av.qos.clear()
        report = analyse(Poll([switch], av_vlans=["20"]))
        self.assertTrue(all(f.level == UNKNOWN for f in report.findings))
        self.assertIn("Peer not resolved", report.findings[0].evidence)

    def test_vlan_names_exclusions_and_pruned_native_vlan_do_not_imply_carriage(self):
        for tags in ("All except 20 (Audio)", "10 (FOH, 20, Lighting)", "None", ""):
            switch = _trunk(tags, "20 (Audio)")
            switch.vlans = [VlanEntry("20", "Audio")]
            self.assertFalse(_faults(Poll([switch], av_vlans=["20"])), tags)
        switch = _trunk("All (1-4094)")
        switch.vlans = [VlanEntry("50", "Management")]
        self.assertFalse(_faults(Poll([switch], av_vlans=["20"])))
        self.assertEqual(len(_faults(Poll([switch], av_vlans=["50"]))), 1)

    def test_hidden_cisco_allowed_list_does_not_establish_port_channel_carriage(self):
        ios = stage(False)
        ios["show privilege"] = "% Authorization failed"
        ios["show running-config"] = ios["show running-config"].replace(
            " switchport trunk allowed vlan 20\n", " switchport trunk native vlan 20\n",
        )
        poll = sample(replies={STAGE: ios}, selected=[STAGE])
        switch, = poll.switches
        self.assertTrue(any(note.startswith("show running-config") for note in switch.warnings))
        self.assertNotIn("*", switch.av.qos)
        self.assertFalse(switch.raw_outputs)
        report = analyse(poll)
        bundle = next(row for row in report.qos if row[2] == "Po2")
        self.assertEqual(bundle[5:9], ("20 (Audio)", "", None, "Not established"))
        self.assertFalse(_faults(poll))
        self.assertTrue(any(f.check == "Active querier" and f.level == UNKNOWN for f in report.findings))

    def test_down_members_and_contradictory_bundle_settings(self):
        poll = sample(True)
        switch = poll.switches[0]
        switch.av.qos["Po2"] = Qos(handling="preserve")
        switch.av.qos["Gi1/0/1"] = Qos(handling="reset")
        self.assertFalse(_faults(poll))
        self.assertIn("differ", next(f for f in analyse(poll).findings if "Po2" in f.where).evidence)
        del switch.av.qos["Po2"]
        for port in switch.interfaces[:2]:
            port.link = "Down"
        self.assertFalse(_faults(poll))

    def test_peers_must_be_identifiable_without_guessing_an_address_or_domain(self):
        first = _trunk()
        second = _trunk(name="edge.example.org", host=CORE)
        for device, address, paired in (
            ("edge", "", True), ("edge.other.org", "", False), ("edge", BOOTH, False),
            ("192.0.2.99", "", False), ("", CORE, True), ("edge", STAGE, False),
        ):
            first.neighbors = [NeighborEntry("LLDP", "Gi1", device, address, "GigabitEthernet1")]
            self.assertEqual(bool(topology([first, second])[0].peers), paired, (device, address))
        first.neighbors = [NeighborEntry("LLDP", "Gi1", "edge", "", "Gi1")]
        self.assertFalse(topology([first, second, _trunk(name="edge.other.org", host=BOOTH)])[0].peers)

    def test_no_snooping_comparison_between_different_layers(self):
        a, b = _trunk(), _trunk(name="B", host=BOOTH)
        a.av.igmp["20"] = Igmp(snooping="Enabled")
        b.av.igmp["20"] = Igmp(observed="Disabled")
        poll = Poll([a, b], av_vlans=["20"])
        self.assertFalse([f for f in _faults(poll) if f.sheet == "IGMP"])
        b.av.igmp["20"].snooping = "Disabled"
        self.assertIn("Configured", next(f.evidence for f in _faults(poll) if f.sheet == "IGMP"))

    def test_fast_leave_requires_a_shared_path_and_the_correct_vlan(self):
        switch = _trunk()
        switch.av.qos.clear()
        switch.av.igmp["20"] = Igmp(observed="Enabled", fast_leave="Enabled")
        poll = Poll([switch], av_vlans=["20"])
        self.assertFalse(_faults(poll))
        switch.mac_table = [MacEntry(f"0200.0000.000{i}", "Gi1", vlan, "Dynamic")
                            for i, vlan in enumerate(("20", "30"))]
        self.assertFalse(_faults(poll))
        switch.mac_table[1].vlan = "20"
        self.assertIn("2 learned MACs", _faults(poll)[0].evidence)
        switch.av.igmp["20"].observed_fast_leave = "Disabled"
        self.assertFalse(_faults(poll))

    def test_expectation_and_coverage_gate_querier_absence(self):
        poll = sample()
        poll.expect_querier = ["20"]
        self.assertFalse(any(f.vlan == "30" for f in _faults(poll)))
        poll.expect_querier = ["30"]
        switch = poll.switches[-1]
        switch.av.igmp["30"].active = ""
        self.assertFalse(any(f.vlan == "30" for f in _faults(poll)))
        switch.av = Evidence("HP/Aruba", gaps=["show running-config was refused"])
        switch.vlans.clear()
        switch.interfaces.clear()
        self.assertFalse(any(f.vlan == "30" for f in _faults(poll)))

    def test_two_queriers_on_one_vlan_are_a_suspected_fault(self):
        poll = sample(healthy=True)
        for first, second, expected in (
            ("192.0.2.1", "192.0.2.1", (OBS, "Active querier seen")),
            ("192.0.2.1", "192.0.2.9", (FAULT, "Different active queriers")),
            ("This switch", "This switch", (FAULT, "Different active queriers")),
            ("This switch", "192.0.2.1", (OBS, "Active querier seen")),     # It may be the same one.
            ("192.0.2.1", "", (OBS, "Active querier seen")),
        ):
            with self.subTest(first=first, second=second):
                for switch, active in zip((poll.switches[0], poll.switches[-1]), (first, second)):
                    switch.av.igmp["20"].active = active
                finding, = [f for f in analyse(poll).findings if f.vlan == "20" and "querier" in f.check]
                self.assertEqual((finding.level, finding.check), expected)
                self.assertEqual("share a broadcast domain" in finding.next_check, expected[0] == FAULT)

    def test_timeout_keeps_the_poll_and_never_exposes_driver_text(self):
        ios, hp, icx = stage(True), booth(True), core(True)
        ios["show ip igmp snooping querier detail"] = TimeoutError("private-marker")
        hp["show ip igmp"] = "% Authorization failed private-marker"
        icx["show running-config"] = RuntimeError("private-marker")
        poll = sample(replies={STAGE: ios, CORE: icx, BOOTH: hp})
        self.assertEqual([s.host for s in poll.switches], [STAGE, BOOTH])
        self.assertEqual([s.host for s in poll.unpolled], [CORE])
        self.assertNotIn("private-marker", repr(poll))
        self.assertFalse(_faults(poll))
        report = analyse(poll)
        self.assertIn("timed out", str(report.findings))
        self.assertIn("show policy-map interface not read", str(report.findings))
        self.assertIn("refused", str(report.findings))
        self.assertTrue(any(f.check == "Active querier" and f.level == UNKNOWN for f in report.findings))

    def test_selected_only_static_show_commands_and_stop(self):
        poll = sample(selected=[STAGE])
        self.assertEqual([s.host for s in poll.switches], [STAGE])
        self.assertFalse(poll.unpolled)
        space = Workspace()
        space.add(STAGE)
        self.assertEqual(space.start(av_vlans=("20",)), [])
        for driver in DRIVERS.values():
            self.assertTrue(all(cmd.startswith("show ") and cmd.isprintable() for cmd in driver.COMMANDS))
        session = Replay(stage(True))
        with self.assertRaises(PollCancelled):
            collect_av(_trunk(), "Cisco IOS", session, lambda: bool(session.commands))
        self.assertEqual(len(session.commands), 1)
        switch = _trunk()
        collect_av(switch, "unsupported", session, lambda: False)
        self.assertEqual(len(session.commands), 1)
        self.assertIn("Unsupported", str(switch.av.gaps))

    def test_vlan_selection_is_validated_and_deduplicated(self):
        self.assertEqual(vlan_ids("30, 020 20,1 4094"), ("1", "20", "30", "4094"))
        for invalid in ("", "0", "4095", "-1", "1-2", "1; show version", "0.1"):
            with self.assertRaises(ValueError):
                vlan_ids(invalid)


class AvWorkbookTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def test_report_round_trip_links_columns_and_privacy(self):
        poll = sample()
        self.assertFalse(any(s.raw_outputs for s in poll.switches))
        path = save_poll(poll, self.folder / "poll.json")
        loaded = load_poll(path)
        self.assertEqual(analyse(loaded), analyse(poll))
        with self.assertRaises(ValueError):
            export(loaded, self.folder / "raw.xlsx", include_raw_outputs=True)
        book = load_workbook(export(loaded, self.folder / "report.xlsx"))
        self.addCleanup(book.close)
        self.assertEqual(book.sheetnames, ["Summary", "IGMP", "QoS", "STAGE", "STAGE LAGs",
                                           "CORE", "CORE LAGs", "BOOTH"])
        self.assertEqual(book["Summary"]["M2"].hyperlink.target, "#'IGMP'!A1")
        self.assertEqual(book["Summary"]["N2"].hyperlink.target, "#'QoS'!A1")
        self.assertEqual(book["STAGE LAGs"]["E3"].value, "Po2")
        self.assertIn("DSCP 0", book["QoS"]["E3"].value)
        for title, count in (("IGMP", 5), ("QoS", 9)):
            sheet = book[title]
            start = int(sheet.auto_filter.ref.split(":")[0][1:])
            self.assertEqual(sheet.max_row - start, count)
            self.assertEqual(sheet["B1"].hyperlink.target, f"#'{title}'!A{start}")
            self.assertEqual(sheet["A1"].hyperlink.target, "#'Summary'!A1")
            if title == "IGMP":
                self.assertEqual(sheet.cell(start + 1, 8).value, "192.0.2.1")
                self.assertIn("239.69.1.1", sheet.cell(start + 1, 15).value)
            else:
                self.assertIn("DSCP 46 to 802.1p 6 to Q4", sheet.cell(sheet.max_row, 14).value)
        values = [str(c.value) for sheet in book for row in sheet for c in row]
        for marker in ("synthetic-config-marker", "enable secret", "raw_outputs", "class-map match-any"):
            self.assertNotIn(marker, path.read_text() + str(values))

    def test_multiline_memberships_continue_with_their_switch_and_vlan(self):
        poll = sample()
        groups = [f"239.69.1.{i} on Po2" for i in range(1, 35)]
        poll.switches[0].av.igmp["20"].groups = groups
        book = load_workbook(export(poll, self.folder / "groups.xlsx"))
        self.addCleanup(book.close)
        sheet = book["IGMP"]
        start = int(sheet.auto_filter.ref.split(":")[0][1:])
        records = [r for r in sheet.iter_rows(min_row=start+1, values_only=True)
                   if r[0].startswith("STAGE") and r[2] == "20"]
        self.assertEqual(len(records), 3)
        self.assertEqual([item for r in records for item in r[14].splitlines()], groups)
        self.assertFalse(any("show mls" in str(cell.value) for row in sheet for cell in row))
        self.assertIn("AV evidence incomplete", book["Summary"]["L2"].value)

    def test_a_long_port_list_is_never_cut_inside_a_number(self):
        """Gi1/0/39 cut to Gi1/0/3 would name another port."""
        for prefix in ("", "Po2, ", "Te1/1/1, "):
            with self.subTest(prefix=prefix):
                poll = sample()
                ports = prefix + ", ".join(f"Gi1/0/{n}" for n in range(1, 49))
                group = f"239.69.1.1 ({ports})"
                poll.switches[0].av.igmp["20"].groups = [group]
                book = load_workbook(export(poll, self.folder / "cut.xlsx"))
                self.addCleanup(book.close)
                pieces = [row[14] for row in book["IGMP"].iter_rows(values_only=True)
                          if str(row[0]).startswith("STAGE") and row[2] == "20" and "Gi1/0/" in str(row[14])]
                self.assertEqual(len(pieces), 2)
                self.assertTrue(pieces[0].endswith(","))
                self.assertEqual(" ".join(pieces), group)

    def test_invalid_scope_in_a_saved_poll_is_rejected(self):
        poll = sample(True)
        poll.expect_querier = ["40"]
        with self.assertRaises(SavedPollError):
            load_poll(save_poll(poll, self.folder / "invalid.json"))

    def test_name_collisions_and_literal_findings(self):
        poll = sample()
        poll.switches[0].hostname = "igmp"
        poll.switches[1].hostname = "QoS"
        poll.switches[2].hostname = "=2+2"
        book = load_workbook(export(poll, self.folder / "collision.xlsx"))
        self.addCleanup(book.close)
        self.assertIn("igmp (2)", book.sheetnames)
        self.assertIn("QoS (2)", book.sheetnames)
        self.assertFalse(any(c.data_type == "f" for s in book for r in s for c in r))
