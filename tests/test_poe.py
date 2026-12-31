"""Offline checks for power evidence, opt-in reads and the exported planner inputs."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from openpyxl import load_workbook

from pint_live.collectors.power import collect_power
from pint_live.core.polling import PollCancelled
from pint_live.core.workspace import Workspace
from pint_live.exporters.excel import export
from pint_live.poe import PowerPool, headroom, mw, remaining, watts
from pint_live.saved_poll import SavedPollError, load_poll, save_poll
from scripts.poe_example import sample


class PowerTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.poll = sample()

    def test_draw_is_never_an_extra_deduction(self):
        core, stage, booth, _ = self.poll.switches
        pool, = core.power.pools
        self.assertEqual(pool.draw, 210000)
        self.assertEqual(headroom(pool), (90000, "Budget less allocation"))
        self.assertEqual(remaining(pool, 6, 15000), 0)
        self.assertEqual(remaining(pool, 7, 15000), -15000)
        self.assertEqual(remaining(pool, 3, 15450), 43650)
        self.assertIsNone(remaining(pool, 1, 15000, loss=True))
        self.assertEqual([remaining(p, 1, 15000) for p in stage.power.pools], [-7000, 175000])
        self.assertEqual(remaining(booth.power.pools[0], 1, 15000, loss=True), -5000)

    def test_exclusive_bases_and_exact_units(self):
        self.assertEqual(mw("1.005", "Watts"), 1005)
        self.assertEqual(mw("1005.0", "mWatts"), 1005)
        self.assertEqual(watts(1005), "1.005 W")
        self.assertEqual(watts(None), "Unknown")
        for reading, unit in (("n/a", "mW"), ("0.4", "mW"), ("3", "V"), ("nan", "W"), ("-6", "W")):
            self.assertIsNone(mw(reading, unit))
        pool = PowerPool("A", "W", budget=370000, draw=210000, used=210000)
        self.assertIsNone(remaining(pool, 1, 15000))
        pool.free = 0
        self.assertEqual(remaining(pool, 1, 15000), -15000)
        pool.free = 90000
        self.assertEqual(headroom(pool), (90000, "Reported free power only"))
        pool.failover = 185000
        self.assertIsNone(headroom(pool, True)[0])
        pool.allocated = 300000
        self.assertEqual(headroom(pool)[0], 70000)

    def test_switch_reads_bounded_optional_and_credentials_excluded(self):
        for response in ("% Authorization failed private", "Access denied", "not supported", "", "unrecognised",
                         "Available:370.0(w) Used:280.0(w) Remaining:90.0(w)\n--More--",
                         TimeoutError("private"), RuntimeError("private")):
            connection = Mock()
            connection.send_command.side_effect = [response]
            data = collect_power("Cisco IOS", connection, lambda: False)
            connection.send_command.assert_called_once_with("show power inline", read_timeout=30)
            self.assertEqual(data.denied, "Unknown")
            self.assertTrue(data.incomplete)
            self.assertFalse(data.pools)
            self.assertNotIn("private", repr(data))
        connection = Mock()
        self.assertTrue(collect_power("Unsupported", connection, lambda: False).incomplete)
        self.assertFalse(connection.mock_calls)
        with self.assertRaises(PollCancelled):
            collect_power("HP/Aruba", connection, lambda: True)
        self.assertFalse(connection.mock_calls)

    def test_unsupported_second_read_retains_first_snapshot(self):
        for second in ("% Invalid input", "unknown layout", TimeoutError("private")):
            session = Mock()
            session.send_command.side_effect = ["Available:370.0(w) Used:280.0(w) Remaining:90.0(w)", second]
            data = collect_power("Cisco IOS", session, lambda: False)
            self.assertEqual([c.args[0] for c in session.send_command.call_args_list],
                             ["show power inline", "show power inline police"])
            self.assertEqual(headroom(data.pools[0])[0], 90000)
            self.assertIsNone(data.pools[0].draw)
            self.assertNotEqual(data.samples[1].outcome, "Read")
            self.assertTrue(data.incomplete)

    def test_fastiron_requires_a_complete_prompt(self):
        session = Mock(base_prompt="Switch")
        reply = "Power Capacity: Total is 370000 mWatts. Current Free is 90000 mWatts."
        session.send_command_timing.side_effect = [reply, reply + "\nSwitch#"]
        session.strip_prompt.return_value = reply
        session.read_channel.return_value = ""
        with patch("pint_live.collectors.ruckus._OPTIONAL_LIMIT", 0):
            data = collect_power("Ruckus", session, lambda: False)
        self.assertFalse(data.pools)
        self.assertEqual(data.samples[0].outcome, "Timed out")
        data = collect_power("Ruckus", session, lambda: False)
        self.assertEqual(data.pools[0].free, 90000)
        self.assertIsNone(data.pools[0].allocated)
        session.send_command_timing.assert_called_with(
            "show inline power", last_read=3.0, read_timeout=30, strip_prompt=False)

    def test_power_retry_only_applies_to_same_target_and_vendor(self):
        space = Workspace()
        switch, = space.add("192.0.2.1", "Cisco IOS")
        self.assertFalse(space.start()[0]["power"])
        job, = space.start(power=True)
        space.finish({job["row_id"]: (None, "No reply")})
        self.assertTrue(space.start(retry=True)[0]["power"])
        switch.host = "192.0.2.9"
        self.assertFalse(space.start(retry=True)[0]["power"])
        switch.host, switch.vendor = "192.0.2.1", "Ruckus"
        self.assertFalse(space.start(retry=True)[0]["power"])

    def test_saved_power_including_missing_readings_and_older_poll(self):
        path = save_poll(self.poll, self.folder / "poll.json")
        opened = load_poll(path)
        self.assertEqual([s.power for s in opened.switches], [s.power for s in self.poll.switches])
        payload = json.loads(path.read_text())
        for invalid in (True, -1, "unknown", 1.5):
            payload["switches"][0]["power"]["pools"][0]["free"] = invalid
            path.write_text(json.dumps(payload))
            with self.assertRaises(SavedPollError):
                load_poll(path)
        payload["app_version"] = "1.3.0"
        for switch in payload["switches"]:
            del switch["power"]
        path.write_text(json.dumps(payload))
        old = load_poll(path)
        self.assertFalse(any(s.power.requested for s in old.switches))
        old_book = load_workbook(export(old, self.folder / "old.xlsx"))
        self.assertNotIn("PoE", old_book.sheetnames)
        self.assertNotIn("PoE status", [c.value for c in old_book["Core"][4]])

    def test_excel_numeric_watts_partial_readings_and_port_details(self):
        self.poll.switches[0].hostname = "PoE"
        self.poll.switches[-1].hostname = "=2+2"
        path = save_poll(self.poll, self.folder / "roundtrip.json")
        book = load_workbook(export(load_poll(path), self.folder / "result.xlsx"))
        sheet = book["PoE"]
        self.assertEqual(book["Summary"]["M2"].hyperlink.target, "#'PoE'!A1")
        self.assertEqual([c.value for c in sheet[3]][3:10],
                         [370, 210, 280, 90, 90, "Budget less allocation", "1/1/23"])
        self.assertEqual(sheet["M3"].value, "mW")
        self.assertIn(self.poll.switches[0].power.samples[0].time, sheet["N3"].value)
        self.assertEqual((sheet["H4"].value, sheet["H5"].value), (8, 190))
        self.assertIsNone(sheet["E4"].value)
        self.assertEqual(sheet["K6"].value, 300)
        self.assertEqual(sheet["A7"].data_type, "s")
        self.assertIsNone(sheet["H7"].value)
        self.assertIn("Refused", sheet["N7"].value)
        self.assertEqual([c.value for c in book["PoE (2)"][5]][-7:-1],
                         ["On", "Switch", 12.25, 15, None, "mW"])
        self.assertEqual([c.value for c in book["PoE (2)"][8]][-7], "Power denied")
        self.assertIsNone(list(book["Booth"][5])[-4].value)

    def test_ambiguous_and_long_interface_names(self):
        stage = self.poll.switches[1]
        stage.interfaces[3].port = "GigabitEthernet1/0/4"
        self.assertEqual(stage.power_ports["GigabitEthernet1/0/4"].draw, 8600)
        stage = sample().switches[1]
        stage.interfaces[2].port = "GigabitEthernet1/0/4"
        self.assertNotIn("Gi1/0/4", stage.power_ports)

    def test_malformed_scope_cannot_merge_pools_or_inflate_failover(self):
        from pint_live.parsers import power_hp
        from pint_live.poe import PowerData
        data = PowerData()
        power_hp.parse(data, "show power-over-ethernet", """
            Member 1 Power
            Total Available Power : 370 W
            Member 2 Power (standby)
            Total Power Reserved : 280 W
        """)
        self.assertIsNone(data.pools[0].allocated)
        self.assertTrue(data.partial)
        self.assertIsNone(headroom(PowerPool("A", "W", budget=370000, allocated=280000, failover=500000), True)[0])

    def test_denial_observed_on_second_read_is_not_lost(self):
        from tests.test_power_cisco import MODULES, PORTS, POLICE
        device = Mock()
        device.send_command.side_effect = [
            MODULES + "1 370.0 280.0 90.0\n" + PORTS + "Gi1/0/1 auto on 15.4 Panel 3 30.0",
            POLICE + "Gi1/0/1 auto power-deny none n/a n/a n/a",
        ]
        data = collect_power("Cisco IOS", device, lambda: False)
        self.assertEqual(data.denied, "Gi1/0/1")
        self.assertIn("Second read power-deny", data.ports[0].note)
        self.assertTrue(data.incomplete)

    def test_unproven_fastiron_subtotal_cannot_drive_reopened_or_exported_headroom(self):
        from tests.test_power_ruckus import _CAPACITY, _TABLE, _read

        core = self.poll.switches[0]
        reading = _read(_CAPACITY, _TABLE, "1/1/1 On On 12000 15000", "Total 12000 15000", _TABLE)
        reading.samples = core.power.samples
        core.power = reading
        path = save_poll(self.poll, self.folder / "partial.json")
        opened = load_poll(path)
        self.assertIsNone(headroom(opened.switches[0].power.pools[0])[0])
        sheet = load_workbook(export(opened, self.folder / "partial.xlsx"))["PoE"]
        self.assertEqual((sheet["D3"].value, sheet["G3"].value, sheet["H3"].value), (370, 90, None))

        # An older file could contain the subtotal with no trace of the second heading.
        payload = json.loads(path.read_text())
        power = payload["switches"][0]["power"]
        pool = power["pools"][0]
        del pool["planning_blocked"]
        pool["allocated"] = 15000
        power.update(notes=[], partial=False)
        path.write_text(json.dumps(payload))
        old = load_poll(path).switches[0].power
        self.assertTrue(old.partial)
        self.assertIsNone(headroom(old.pools[0])[0])

    def test_reopened_procurve_brief_source_and_cisco_transition_export(self):
        from tests.test_power_cisco import PORTS, POLICE
        from pint_live.poe import PowerSample

        stage, booth = self.poll.switches[1:3]
        device = Mock()
        device.send_command.side_effect = [PORTS + "Gi1/0/4 auto power-deny 0 n/a n/a 30",
                                           POLICE + "gi1/0/4 auto on none n/a n/a 7.5"]
        stage.power = collect_power("Cisco IOS", device, lambda: False)
        device.send_command.side_effect = ["Total Available Power : 370 W\nTotal Power Drawn : 210 W",
                                           "Available: 370 W Used: 280 W Remaining: 90 W"]
        booth.power = collect_power("HP/Aruba", device, lambda: False)
        stamp = "2026-12-29T11:45:23+00:00"
        brief = "show power-over-ethernet brief"
        booth.power.samples[1] = PowerSample(brief, stamp, "Read")
        opened = load_poll(save_poll(self.poll, self.folder / "second.json"))
        book = load_workbook(export(opened, self.folder / "second.xlsx"))
        row, = [row for row in book["Stage"].iter_rows(min_row=5) if row[0].value == "Gi1/0/4"]
        self.assertEqual(row[-7].value, "State changed")
        self.assertIn("First read power-deny", row[-1].value)
        sheet = book["PoE"]
        self.assertEqual([sheet[f"{col}5"].value for col in "EFGHL"], [210, None, 90, 90, 280])
        self.assertIn(brief + " · Read · " + stamp, sheet["N5"].value)
        self.assertIn("Free from " + brief, sheet["O5"].value)
