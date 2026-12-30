"""Offline checks of the saved evidence, physical pairs, workbook and job scope."""

import json
import tempfile
import unittest
from copy import deepcopy
from datetime import timedelta
from pathlib import Path

from openpyxl import load_workbook

from pint_live.core.workspace import Workspace
from pint_live.exporters.excel import export
from pint_live.fibre import FibreData, Metric
from pint_live.fibre_report import fibre_rows
from pint_live.models import LagEntry, NeighborEntry, UnpolledSwitch
from pint_live.saved_poll import SavedPollError, load_poll, save_poll
from scripts.fibre_example import sample


class OpticalEvidence(unittest.TestCase):
    def setUp(self):
        self.poll = sample()
        self.a, self.b, self.c = self.poll.switches
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_opt_in_only_for_selected_target_and_retries(self):
        space = Workspace()
        switch, = space.add("192.0.2.1", "Cisco IOS")
        self.assertFalse(space.start()[0]["fibre"])
        selected = {switch.row_id}
        job, = space.start(fibre=True, av_vlans=("20",), selected=selected)
        self.assertTrue(job["fibre"] and job["av"])
        self.assertFalse(job["power"])
        space.finish({job["row_id"]: (None, "No reply")})
        self.assertTrue(space.start(retry=True, selected=selected)[0]["fibre"])
        switch.host = "192.0.2.9"
        self.assertFalse(space.start(retry=True, selected=selected)[0]["fibre"])
        switch.host, switch.vendor = "192.0.2.1", "Ruckus"
        self.assertFalse(space.start(retry=True, selected=selected)[0]["fibre"])
        space.open(self.poll)
        self.assertFalse(space.start(retry=True))

    def test_thresholds_keep_signs_both_sides_boundaries_and_zero(self):
        for value, expected in [(-14, "Alarm"), (-13, "Warning"), (-10, "Warning"),
                                (-5, "Within limits"), (0, "Within limits"), (1, "Warning"), (2, "Alarm")]:
            self.assertEqual(Metric(value, "dBm", -14, -10, 1, 2).assessment, expected)

    def test_missing_limits_and_placeholders_cannot_assure_a_pass(self):
        self.assertEqual(Metric(None, "dBm").assessment, "Unknown")
        for metric in (Metric(-40, "dBm", indicator="normal"), Metric(-3, "dBm", -9, -8),
                       Metric(-3, "dBm", -40, -40, -40, -40), Metric(-3, "dBm", -6, -8, 1, 2),
                       Metric(-3, "dBm", -10, -7, 1, 2, comparable=False)):
            self.assertEqual(metric.assessment, "Measured")
        self.assertEqual(Metric(-19, "dBm", low_alarm=-16).assessment, "Alarm")
        self.assertEqual(Metric(None, "dBm", indicator="alarm").assessment, "Alarm")
        self.assertEqual(Metric(3.4, "V", indicator="warning").assessment, "Warning")

    def test_saved_signed_limits_sources_states_and_pairing(self):
        self.a.raw_outputs["test"] = "private"
        path = save_poll(self.poll, self.folder / "poll.json")
        self.assertNotIn("private", path.read_text())
        opened = load_poll(path)
        self.assertEqual([s.fibre for s in opened.switches], [s.fibre for s in self.poll.switches])
        rows = fibre_rows(opened)
        good, low, missing = rows[:3]
        self.assertIs(good.peer.peer, good)
        self.assertEqual((good.state, good.peer.state), ("Within limits", "Within limits"))
        self.assertEqual(low.peer.state, "Alarm")
        self.assertEqual(low.direction(), "Tx -2.1 dBm  →  Rx -19.25 dBm")
        self.assertEqual(low.direction(True), "Tx -1.65 dBm  →  Rx -4.5 dBm")
        self.assertEqual(low.peer.optic.readings["rx"].limits, (-16, -13, 0, 1))
        self.assertEqual(low.peer.optic.model_command, "show inventory")
        self.assertIsNone(missing.peer)
        self.assertEqual(missing.state, "Measured")
        self.assertEqual([r.optic.lane for r in rows[3:7]], ["1", "2", "3", "4"])
        self.assertEqual([r.state for r in rows[-5:]],
                         ["Unsupported", "Non-optical", "No module", "Stale", "Access refused"])

    def test_malformed_units_values_and_times_rejected(self):
        path = save_poll(self.poll, self.folder / "poll.json")
        saved = json.loads(path.read_text())
        for key, value in (("value", True), ("high_alarm", float("inf")), ("value", float("nan")),
                           ("unit", "mW"), ("indicator", "maybe"), ("comparable", "yes"),
                           ("timestamp", "2026-12-28T09:00:00"), ("command", "")):
            data = deepcopy(saved)
            optic = data["switches"][0]["fibre"]["optics"][0]
            target = optic if key in ("command", "timestamp") else optic["readings"]["rx"]
            target[key] = value
            path.write_text(json.dumps(data))
            with self.assertRaises(SavedPollError, msg=key):
                load_poll(path)

    def test_missing_or_substituted_sources_cannot_validate_saved_measurements(self):
        path = save_poll(self.poll, self.folder / "sources.json")
        saved = json.loads(path.read_text())
        for field, value in (("command", "show media"), ("model_command", "show interfaces transceiver detail")):
            data = deepcopy(saved)
            data["switches"][0]["fibre"]["optics"][0][field] = value
            path.write_text(json.dumps(data))
            with self.assertRaises(SavedPollError):
                load_poll(path)
        saved["switches"][0]["fibre"]["samples"][0]["outcome"] = "Access refused"
        path.write_text(json.dumps(saved))
        with self.assertRaises(SavedPollError):
            load_poll(path)

    def test_commands_and_times_bind_saved_measurements_and_models(self):
        path = save_poll(self.poll, self.folder / "samples.json")
        original = json.loads(path.read_text())
        for index, key, bad in ((0, "timestamp", "2026-12-29T08:15:00+00:00"),
                                (1, "timestamp", "2026-12-29T08:15:00+00:00"),
                                (1, "command", "show interfaces transceiver detail"),
                                (1, "outcome", "Access refused")):
            data = deepcopy(original)
            data["switches"][0]["fibre"]["samples"][index][key] = bad
            path.write_text(json.dumps(data))
            with self.assertRaises(SavedPollError):
                load_poll(path)
        data = deepcopy(original)
        data["switches"][2]["fibre"]["samples"][0]["outcome"] = "Within limits"
        path.write_text(json.dumps(data))
        with self.assertRaises(SavedPollError):
            load_poll(path)
        for o in self.a.fibre.optics:
            o.model_time = o.model_command = ""
        self.a.fibre.samples[1].outcome = "Access refused"
        restored = load_poll(save_poll(self.poll, path)).switches[0]
        self.assertFalse(restored.fibre.optics[0].model)
        self.assertTrue(restored.fibre.optics[0].partial)

    def test_truncated_cisco_lane_cannot_validate_a_pair_or_healthy_row(self):
        from pint_live.parsers.fibre_cisco import COMMAND, parse
        from tests.test_fibre_cisco import TX, RX, TEMP
        base = TX + "Te1/1/1 -2 2 1 -8 -10\n" + RX + "Te1/1/1 -4.5 1 0 -13 -16\n"
        lane = RX.replace("Port ", "Port Lane ")
        for tail, alarm in ((TEMP + "Te1/1/1 95 ++ 90 80 10", True),
                            (lane + "Te1/1/1 2 -21 -- 2 1 -12", True),
                            (lane + "Te1/1/1 2 -21 2 1 -12", False),
                            (lane + "Te1/1/1 ? -21 2 1 -12", False)):
            self.a.fibre.optics = parse(COMMAND, base + tail, self.a.polled_at.isoformat())
            opened = load_poll(save_poll(self.poll, self.folder / "truncated.json"))
            rows = [r for r in fibre_rows(opened) if r.switch is opened.switches[0]]
            self.assertTrue(all(row.optic.partial and row.state != "Within limits" for row in rows))
            self.assertEqual(any(row.state == "Alarm" for row in rows), alarm)
            if tail.startswith(lane):
                self.assertTrue(all(row.peer is None for row in rows))

    def test_one_sided_and_competing_reports_are_never_paired(self):
        self.b.neighbors.pop(0)
        self.assertIsNone(fibre_rows(self.poll)[0].peer)
        self.assertIsNotNone(fibre_rows(self.poll)[1].peer)
        self.a.neighbors.append(NeighborEntry("CDP", "Te1/1/2", "Stage", self.b.host, "Te1/1/1"))
        self.assertFalse(any(row.peer for row in fibre_rows(self.poll)))

    def test_unresolved_and_failed_sightings_block_otherwise_reciprocal_pair(self):
        self.poll.unpolled.append(UnpolledSwitch("192.0.2.99", "Connection failed"))
        self.a.neighbors.append(NeighborEntry("CDP", "Te1/1/1", "Other", "192.0.2.99", "A1"))
        self.assertIsNone(fibre_rows(self.poll)[0].peer)
        self.b.neighbors.append(NeighborEntry("LLDP", "Te1/1/2", "Unknown"))
        self.assertIsNone(fibre_rows(self.poll)[1].peer)

    def test_aggregate_only_or_opposite_members_are_insufficient(self):
        for device, other in ((self.a, self.b), (self.b, self.a)):
            device.lags.append(LagEntry("7", interface="Po7", members=["Te1/1/1", "Te1/1/2"]))
            device.neighbors = [NeighborEntry("LLDP", "Po7", other.hostname, other.host, "Po7")]
        self.assertFalse(any(row.peer for row in fibre_rows(self.poll)))
        self.a.neighbors.append(NeighborEntry("CDP", "Te1/1/1", "Stage", self.b.host, "Te1/1/1"))
        self.b.neighbors.append(NeighborEntry("CDP", "Te1/1/2", "Core", self.a.host, "Te1/1/2"))
        self.assertFalse(any(row.peer for row in fibre_rows(self.poll)))
        self.b.neighbors.append(NeighborEntry("LLDP", "Te1/1/1", "Core", self.a.host, "TenGigabitEthernet1/1/1"))
        rows = fibre_rows(self.poll)
        self.assertIsNotNone(rows[0].peer)
        self.assertIsNone(rows[1].peer)

    def test_physical_port_formats_and_repeated_hostnames(self):
        self.a.hostname = self.b.hostname = "Lab"
        for device, local, remote in ((self.a, "1/A1", "Fif5/0/2"), (self.b, "Fif5/0/2", "1/A1")):
            device.interfaces[0].port = device.fibre.optics[0].port = local
            report = device.neighbors[0]
            report.local_port, report.remote_port, report.device_id = local, remote, "Lab"
        row = fibre_rows(self.poll)[0]
        self.assertEqual(row.peer.port, "Fif5/0/2")
        self.assertIn(self.a.host, row.label)
        self.assertIn(self.b.host, row.peer.label)

    def test_no_direction_or_partial_evidence(self):
        optic = self.a.fibre.optics[0]
        optic.partial = True
        self.assertEqual(fibre_rows(self.poll)[0].state, "Measured")
        optic.readings.pop("rx")
        self.assertIn("Rx Unknown", fibre_rows(self.poll)[0].direction(True))
        optic.readings.pop("tx")
        self.assertFalse(fibre_rows(self.poll)[0].peer)

    def test_no_duplicate_or_lane_alignment(self):
        self.b.interfaces.append(deepcopy(self.b.interfaces[0]))
        extra = deepcopy(self.a.fibre.optics[1])
        extra.lane = "1"
        self.a.fibre.optics.append(extra)
        self.assertFalse(any(row.peer for row in fibre_rows(self.poll)))
        self.assertFalse(next(r for r in fibre_rows(self.poll) if r.label == "Stage Te1/1/1").port)

    def test_freshness_relative_to_poll_and_peer(self):
        self.a.fibre.optics[0].timestamp = (self.a.polled_at - timedelta(seconds=301)).isoformat()
        self.a.fibre.optics[1].timestamp = (self.a.polled_at - timedelta(seconds=299)).isoformat()
        first, second = fibre_rows(self.poll)[:2]
        self.assertEqual(first.state, "Stale")
        self.assertEqual(second.state, "Within limits")
        self.assertIn("five minutes", second.pairing)
        self.assertFalse(first.peer or second.peer)

    def test_unknown_or_unavailable_far_end(self):
        self.b.fibre.optics[0].status = "unsupported"
        self.b.fibre.optics.pop(1)
        first, second = fibre_rows(self.poll)[:2]
        self.assertFalse(first.peer or second.peer)
        self.assertIn("unavailable", first.pairing)
        self.assertIn("far end", second.pairing)

    def test_workbook_signed_numeric_limits_literal_text_and_navigation(self):
        self.a.hostname = "=1+1"
        self.a.fibre.optics[0].model = "=Other"
        self.a.fibre.optics[0].note = "=Unknown"
        self.b.neighbors[0].device_id = self.b.neighbors[1].device_id = self.a.hostname
        saved = save_poll(self.poll, self.folder / "stage.json")
        book = load_workbook(export(load_poll(saved), self.folder / "evidence.xlsx"))
        ws = book["Fibre health"]
        self.assertEqual(book["Summary"]["M2"].hyperlink.target, "#'Fibre health'!A1")
        self.assertTrue(ws["A1"].hyperlink)
        self.assertTrue(all(cell.data_type != "f" for row in ws for cell in row))
        rows = list(ws.values)[2:]
        alarm = next(r for r in rows if r[4] == "Alarm" and r[8] == "Rx")
        self.assertEqual(alarm[9:16], (-19.25, "dBm", -16, -13, 0, 1, "alarm"))
        self.assertEqual(alarm[19:21], (self.a.host, "Te1/1/2"))
        self.assertIn("-19.25 dBm", alarm[23])
        self.assertEqual(alarm[25], "show inventory")
        self.assertEqual(alarm[6], self.b.polled_at.isoformat())
        self.assertEqual([r[9] for r in rows if r[3] and r[8] == "Rx"], [-3.1, -3.3, -4.2, -5.7])
        self.assertEqual(rows[-1][4], "Access refused")
        self.assertIsNone(rows[-1][9])

    def test_no_extra_sheet_or_saved_fields_without_opt_in(self):
        for device in self.poll.switches:
            device.fibre = FibreData()
        path = save_poll(self.poll, self.folder / "older.json")
        self.assertNotIn('"fibre"', path.read_text())
        self.assertFalse(fibre_rows(load_poll(path)))
        self.assertNotIn("Fibre health", load_workbook(export(self.poll, self.folder / "old.xlsx")).sheetnames)
