"""Offline evidence, saved polls, old layouts and workbook navigation."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from openpyxl import load_workbook

from pint_live.core.workspace import Workspace
from pint_live.counters import CounterSample, parse_counters
from pint_live.exporters.excel import export
from pint_live.models import ParsedSwitchData
from pint_live.port_history import CounterRun, MAX_RUNS, compare_sample, readings, trend
from pint_live.saved_poll import SavedPollError, load_poll, save_poll
from scripts.suspect_example import sample


def reading(seconds, port="Gi1/0/1", command="show interfaces Gi1/0/1", **counts):
    stamp = datetime(2026, 12, 29, 10, tzinfo=timezone.utc) + timedelta(seconds=seconds)
    return CounterSample(port, stamp.isoformat(), command, **counts)


class CounterEvidence(unittest.TestCase):
    def test_absolute_count_increase_and_rate_are_distinct(self):
        points = list(readings(CounterRun([
            reading(0, crc=91, input_errors=93), reading(10, crc=91), reading(20, crc=95, input_errors=100),
        ])))
        self.assertEqual([p.change for p in points], ["Totals only", "No increase", "Increasing"])
        self.assertIsNone(points[0].rate("crc"))
        self.assertEqual(points[1].rate("crc"), 0)
        self.assertEqual(points[2].deltas, {"crc": 4})
        self.assertEqual(points[2].rate("crc"), 0.4)
        self.assertIsNone(points[2].rate("input_errors"))

    def test_one_decrease_suppresses_every_rate_then_comparison_resumes(self):
        _, reset, after = readings(CounterRun([
            reading(0, crc=33, output_errors=10), reading(10, crc=1, output_errors=30), reading(20, crc=2),
        ]))
        self.assertEqual(reset.change, "Reset or wrap")
        self.assertIsNone(reset.rate("output_errors"))
        self.assertEqual(reset.deltas, {})
        self.assertEqual(after.rate("crc"), 0.1)

    def test_fall_across_a_missing_counter_invalidates_both_intervals_only_on_that_port(self):
        other = reading(1, port="Gi1/0/2", command="show interfaces Gi1/0/2", crc=9)
        points = list(readings(CounterRun([
            reading(0, crc=40, output_errors=5), other,
            reading(10, output_errors=6), reading(20, crc=1, output_errors=20),
        ])))
        self.assertEqual(points[1].change, "Totals only")
        for point in points[2:]:
            self.assertTrue(point.reset_across_gap)
            self.assertEqual(point.change, "Reset or wrap")
            self.assertFalse(point.deltas)
            self.assertIsNone(point.seconds)
            self.assertIsNone(point.rate("output_errors"))
            self.assertIn("gap", point.comparison("output_errors"))
        self.assertEqual(points[3].sample.output_errors, 20)
        self.assertEqual(points[2].comparison("crc"), "Unavailable")

    def test_clear_age_does_not_invalidate_a_later_comparable_pair(self):
        _, reset, after = readings(CounterRun([
            reading(0, crc=0), reading(10, crc=2, clear_age_seconds=1),
            reading(20, crc=5, clear_age_seconds=11),
        ]))
        self.assertEqual(reset.change, "Reset or wrap")
        self.assertEqual(after.deltas, {"crc": 3})
        self.assertFalse(after.reset_across_gap)

    def test_only_comparable_adjacent_readings_in_one_run(self):
        first = reading(0, crc=1)
        for next_sample in (reading(-1, crc=2), reading(0, crc=2), reading(31, crc=2),
                            reading(10, status="refused"), reading(10, port="Gi1/0/3", crc=2),
                            reading(10, command="other", crc=2), reading(10, output_errors=1)):
            point = compare_sample(first, next_sample)
            self.assertFalse(point.deltas)
            self.assertIsNone(point.rate("crc"))
        steps = list(readings(CounterRun([
            first, reading(1, port="Gi1/0/2", command="show interfaces Gi1/0/2", crc=8), reading(10, status="unavailable"),
            reading(20, crc=6),
        ])))
        self.assertFalse(any(p.deltas for p in steps))
        self.assertFalse(next(readings(CounterRun([reading(10, crc=6)]))).deltas)

    def test_summary_keeps_findings_until_a_new_run_and_labels_each_metric(self):
        for first, expected in ((1, "Increasing"), (10, "Reset or wrap")):
            history = list(readings(CounterRun([reading(0, crc=first, output_errors=4),
                                                reading(10, crc=7, output_errors=4), reading(20, crc=7)])))
            self.assertEqual(trend(history), expected)
            self.assertEqual(history[1].comparison("transitions"), "Unavailable")
            if first == 1:
                self.assertEqual(history[1].comparison("output_errors"), "No increase")
            history.extend(readings(CounterRun([reading(30, crc=8)]), 2))
            self.assertEqual(trend(history), "Totals only")

    def test_history_is_bounded(self):
        for samples in ([reading(n) for n in range(4)], [reading(0, port=str(n)) for n in range(5)]):
            with self.assertRaises(ValueError):
                CounterRun(samples)


class Storage(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(TemporaryDirectory()))
        self.current, self.good = sample()
        self.path = save_poll(self.current, self.dir / "suspect.json")

    def test_explicit_clear_preserves_higher_totals_but_no_rates_after_reopen(self):
        samples = []
        for sec, age, crc, errors in ((0, "never", 1, 2), (10, "00:00:02", 20, 20)):
            reply = ('GigabitEthernet1/0/1 is up, line protocol is up (connected)\n'
                     f'Last clearing of "show interface" counters {age}\n'
                     f'{crc} input errors, {crc} CRC\n{errors} output errors')
            samples.append(parse_counters("cisco_ios", "Gi1/0/1", reply, reading(sec).timestamp))
        self.current.switches[0].counter_runs = [CounterRun(samples)]
        restored = load_poll(save_poll(self.current, self.path))
        first, second = readings(restored.switches[0].counter_runs[0])
        self.assertEqual((first.sample.clear_age_seconds, second.sample.clear_age_seconds), ("never", 2))
        self.assertEqual(second.change, "Reset or wrap")
        self.assertFalse(second.deltas)
        sheet = load_workbook(export(restored, self.dir / "cleared.xlsx"))["Port counters"]
        rows = [r for r in list(sheet.values)[2:] if r[4] == second.sample.timestamp and r[10] is not None]
        self.assertEqual(len(rows), 3)
        for row in rows:
            self.assertEqual(row[7], "Reset or wrap")
            self.assertEqual(row[10:14], (20, None, None, None))

    def test_round_trip_and_old_poll(self):
        self.assertEqual(load_poll(self.path), self.current)
        data = json.loads(self.path.read_text())
        saved = data["switches"][0]
        self.assertIsNone(saved["counter_runs"][0]["samples"][0]["transitions"])
        self.assertNotIn("raw_outputs", saved)
        for field in ("counter_runs", "expectations"):
            del saved[field]
        self.path.write_text(json.dumps(data))
        older = load_poll(self.path)
        self.assertEqual(older.switches[0].counter_runs, [])
        self.assertEqual(older.switches[0].expectations, [])
        book = load_workbook(export(older, self.dir / "ordinary.xlsx"))
        self.assertEqual(book.sheetnames, ["Summary", "Stage"])

    def test_refuse_damaged_samples_without_converting_them_to_zero(self):
        for field, value in (("crc", True), ("input_errors", -1), ("unit", "bytes"),
                             ("command", "show interfaces Gi1/0/2"),
                             ("status", "refused"), ("timestamp", "2026-12-29")):
            data = json.loads(self.path.read_text())
            data["switches"][0]["counter_runs"][0]["samples"][0][field] = value
            self.path.write_text(json.dumps(data))
            with self.assertRaises(SavedPollError):
                load_poll(self.path)
        data["switches"][0]["counter_runs"] = [{"samples": []}] * (MAX_RUNS + 1)
        self.path.write_text(json.dumps(data))
        with self.assertRaises(SavedPollError):
            load_poll(self.path)

    def test_export_preserves_unavailable_values_precision_and_evidence(self):
        switch = self.current.switches[0]
        switch.hostname = self.good.switches[0].hostname = "=Sample"
        switch.counter_runs[0].samples[0].output_errors = 12345678901234567
        book = load_workbook(export(self.current, self.dir / "ports.xlsx", port_baseline=self.good))
        self.assertEqual(book["Summary"]["M2"].hyperlink.target, "#'Suspect ports'!A1")
        self.assertEqual(book["Summary"]["N2"].hyperlink.target, "#'Port counters'!A1")
        self.assertEqual(book["Suspect ports"]["E3"].value, "Regression")
        self.assertIn("Known-good", book["Suspect ports"]["F3"].value)
        self.assertEqual(book["Suspect ports"]["E4"].value, "Expected")
        ws = book["Port counters"]
        self.assertEqual(ws["A3"].data_type, "s")
        self.assertEqual(ws["H8"].value, "Unavailable")
        self.assertEqual(ws["K5"].value, "12345678901234567")
        rows = [r for r in list(ws.values)[2:] if r[8] == "CRC / FCS"]
        self.assertEqual(rows[0][4], switch.counter_runs[0].samples[0].timestamp)
        self.assertEqual(rows[0][9:14], ("events", 14, None, None, None))
        self.assertEqual(rows[6][10:14], (18, 4, 10, 0.4))
        self.assertEqual(rows[7][10:14], (78, 0, 10, 0))
        self.assertEqual(rows[8][10:14], (2, None, None, None))
        self.assertEqual(rows[9][6], "refused")
        self.assertEqual(rows[9][10:14], (None, None, None, None))


class CounterTargets(unittest.TestCase):
    def setUp(self):
        self.space = Workspace()
        self.row, = self.space.add("192.0.2.18", "Cisco IOS")
        self.space.username, self.space.password = "operator", "synthetic"
        self.result = ParsedSwitchData(self.row.host)
        self.space.start()
        self.space.finish({self.row.row_id: (self.result, None)})

    def test_only_same_live_ssh_row_and_identity(self):
        target, driver = self.space.counter_target(self.result)
        self.assertEqual((target.host, driver), ("192.0.2.18", "cisco_ios"))
        for item, attribute, changed in [
            (self.row, "vendor", "Ruckus"), (self.row, "username", "new"),
            (self.row, "host", "192.0.2.19"), (self.space, "protocol", "Telnet"),
        ]:
            before = getattr(item, attribute)
            setattr(item, attribute, changed)
            self.assertIsNone(self.space.counter_target(self.result))
            setattr(item, attribute, before)
        self.space.remove([self.row])
        self.space.add(self.row.host, self.row.vendor)
        self.assertIsNone(self.space.counter_target(self.result))

    def _repoll(self):
        self.space.start()
        self.space.finish({self.row.row_id: (self.result, None)})
        self.assertIsNotNone(self.space.counter_target(self.result))

    def test_secret_edits_and_reversions_need_a_fresh_ssh_poll(self):
        for source in (self.space, self.row):
            for key in ("password", "enable_password"):
                original = getattr(source, key)
                setattr(source, key, "edited-secret")
                self.assertIsNone(self.space.counter_target(self.result))
                setattr(source, key, original)
                self.assertIsNone(self.space.counter_target(self.result))
                self._repoll()
        self.assertNotIn("synthetic", repr(self.space._ssh_rows))
        self.assertNotIn("edited-secret", repr(self.space._ssh_rows))

    def test_only_rows_using_the_edited_shared_field_lose_eligibility(self):
        self.row.password = "own"
        self._repoll()
        self.space.password = "changed"
        self.row.password = "own"
        self.assertIsNotNone(self.space.counter_target(self.result))
        self.space.enable_password = "new"
        self.assertIsNone(self.space.counter_target(self.result))
        self._repoll()
        self.row.password = ""
        self.assertIsNone(self.space.counter_target(self.result))

    def test_password_edit_during_poll_cannot_enable_the_new_login(self):
        self.space.start()
        self.space.password = "changed"
        self.space.finish({self.row.row_id: (self.result, None)})
        self.assertIsNone(self.space.counter_target(self.result))

    def test_file_and_telnet_cannot_enable_ssh_even_after_settings_change(self):
        self.space.protocol = "Telnet"
        self.space.start()
        self.space.finish({self.row.row_id: (self.result, None)})
        self.space.protocol = "SSH"
        self.assertIsNone(self.space.counter_target(self.result))
        current, baseline = sample()
        self.space.port_baseline = baseline
        self.space.open(current)
        self.assertIsNone(self.space.port_baseline)
        self.assertIsNone(self.space.counter_target(current.switches[0]))
