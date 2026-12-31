"""Offline optical collection on a synthetic FastIron session."""

import threading
import unittest
from unittest.mock import Mock, call, patch

from netmiko.exceptions import ReadTimeout

from pint_live.collectors import fibre
from pint_live.core.polling import PollCancelled, Stage, run_poll
from pint_live.core.session import Credentials
from pint_live.models import InterfaceEntry, ParsedSwitchData


OPTIC = """Port Temperature Voltage Tx Power Rx Power Tx Bias Current
1/2/3 -2.52 C 3.23 volts -1.23 dBm -21.45 dBm 7.15 mA
Normal Normal Normal Low-Alarm High-Warn
Private-marker"""
MEDIA = """Port 1/2/30: Type : 40GE-SR4 100m (QSFP+)
Port 1/2/3: Type : 10GE SR 300m (SFP +)
Vendor: SYNTHETIC Version: A
Part# : 000-123 Serial#: Private-marker"""
DENIED = "% Authorization failed Private-marker"
UNSUPPORTED = "Invalid input -> power"


def _session(*replies):
    session = Mock(base_prompt="Lab", enable_warning="")
    session.send_command_timing.side_effect = [
        reply + "\nLab#" if isinstance(reply, str) else reply for reply in replies
    ]
    session.strip_prompt.side_effect = lambda reply: reply.removesuffix("\nLab#")
    session.read_channel.return_value = ""
    return session


def _read(session):
    return fibre.collect_fibre("Ruckus", session, lambda: False)


class FibreCollectionTests(unittest.TestCase):
    def test_two_fixed_reads_keep_separate_sources_and_no_raw_reply(self):
        session = _session(OPTIC, MEDIA)
        times = [f"2026-12-29T12:00:0{i}+00:00" for i in range(3)]
        with patch.object(fibre, "_now", lambda: times[session.send_command_timing.call_count]):
            data = _read(session)
        self.assertEqual(session.send_command_timing.call_args_list, [
            call("show optic", last_read=3, read_timeout=30, strip_prompt=False),
            call("show media", last_read=3, read_timeout=30, strip_prompt=False)])
        self.assertFalse(data.incomplete)
        self.assertNotIn("Private-marker", repr(data))
        optic, = data.optics
        self.assertEqual((optic.port, optic.command, optic.timestamp), ("1/2/3", "show optic", times[1]))
        self.assertEqual((optic.model, optic.model_command, optic.model_time),
                         ("10GE SR 300m (SFP +)", "show media", times[2]))
        self.assertEqual([s.timestamp for s in data.samples], times[1:])

    def test_no_extra_read_for_known_model_or_empty_copper_sockets(self):
        for reply in ("10GBASE-SR\n" + OPTIC, "Optic is not present on port 1/1/1\n"
                      "Port 1/1/2 is copper and not capable of optical monitoring"):
            session = _session(reply)
            self.assertFalse(_read(session).incomplete)
            session.send_command_timing.assert_called_once()

    def test_inline_model_bound_to_primary_read(self):
        from pint_live.fibre import FibreData
        data = _read(_session("10GBASE-SR\n" + OPTIC))
        restored = FibreData(data.optics, data.samples)
        self.assertTrue(restored.optics[0].inline_model)
        self.assertEqual(restored.optics[0].model, "10GBASE-SR")

    def test_failed_or_unmatched_media_read_preserves_measurements(self):
        for reply, outcome in ((ReadTimeout(), "Timed out"), (DENIED, "Access refused"),
                               (MEDIA.splitlines()[0], "No matching model"),
                               (MEDIA + "\n--More--", "Incomplete reply")):
            with self.subTest(outcome=outcome):
                data = _read(_session(OPTIC, reply))
                self.assertEqual([s.outcome for s in data.samples], ["Read", outcome])
                self.assertTrue(data.incomplete)
                optic, = data.optics
                self.assertEqual(optic.readings["rx"].value, -21.45)
                self.assertEqual((optic.model, optic.model_command, optic.model_time), ("", "", ""))
                self.assertNotIn("Private-marker", repr(data))

    def test_model_collision_and_malformed_values_remain_unresolved(self):
        with patch.object(fibre.fibre_ruckus, "models", return_value={"1/2/3": "one", "Eth 1/2/3": "two"}):
            data = _read(_session(OPTIC, MEDIA))
        self.assertEqual(data.optics[0].model, "")
        self.assertTrue(data.incomplete)
        data = _read(_session(OPTIC.replace("3.23 volts", ""), MEDIA))
        self.assertEqual(data.optics[0].status, "unknown")
        self.assertTrue(data.incomplete)

    def test_unsupported_platform_and_cancellation_make_no_further_reads(self):
        session = _session(OPTIC, MEDIA)
        self.assertEqual(fibre.collect_fibre("Unknown", session, lambda: False).samples[0].outcome, "Unsupported")
        self.assertFalse(session.mock_calls)
        for signals in ([True], [False, True]):
            with self.assertRaises(PollCancelled):
                fibre.collect_fibre("Ruckus", session, Mock(side_effect=signals))
            self.assertEqual(session.send_command_timing.call_count, len(signals) - 1)

    def test_failed_primary_read_never_launches_media_lookup(self):
        for reply, outcome in ((DENIED, "Access refused"), ("Invalid command", "Unsupported"),
                               ("", "Empty reply"), ("Private-marker", "Unrecognised reply"),
                               (RuntimeError("Private-marker"), "Read failed"), (TimeoutError(), "Timed out"),
                               (OPTIC + "\n--More--", "Incomplete reply"),
                               ("x" * 4097, "Read limit exceeded"),
                               (("x" * 1000 + "\n") * 1000, "Read limit exceeded")):
            with self.subTest(outcome=outcome):
                session = _session(reply)
                data = _read(session)
                self.assertEqual([s.outcome for s in data.samples], [outcome])
                self.assertTrue(data.incomplete)
                self.assertFalse(data.optics)
                self.assertNotIn("Private-marker", repr(data))
                session.send_command_timing.assert_called_once()

    def test_a_pause_part_way_through_the_table_is_waited_for(self):
        session = _session()
        first, rest = OPTIC[:20], OPTIC[20:]
        session.send_command_timing.side_effect = [first, MEDIA + "\nLab#"]
        session.read_channel.side_effect = ["", rest, "", "\nLab#"]
        data = _read(session)
        self.assertEqual([s.outcome for s in data.samples], ["Read", "Read"])
        self.assertEqual(data.optics[0].port, "1/2/3")

    def test_wrong_prompt_parser_failure_and_row_limit(self):
        session = _session()
        session.send_command_timing.side_effect = [OPTIC + "\nOther#"]
        with patch("pint_live.collectors.ruckus._OPTIONAL_LIMIT", 0):
            self.assertEqual(_read(session).samples[0].outcome, "Timed out")
        with patch.object(fibre.fibre_ruckus, "parse", side_effect=ValueError("Private-marker")):
            data = _read(_session(OPTIC))
        self.assertEqual(data.samples[0].outcome, "Read failed")
        self.assertNotIn("Private-marker", repr(data))
        with patch.object(fibre.fibre_ruckus, "parse", return_value=[None] * 4097):
            data = _read(_session(OPTIC))
        self.assertEqual(data.samples[0].outcome, "Read limit exceeded")
        self.assertFalse(data.optics)


class FibrePollingTests(unittest.TestCase):
    def _poll(self, *replies, **options):
        session = _session(*replies)
        connect, stage = Mock(return_value=session), Mock()
        host = "192.0.2.35"
        port = InterfaceEntry("1/2/3", "Up", "Forward", "Full", "10G", "No", "1")
        parser = Mock()
        parser.parse.return_value = ParsedSwitchData(host, interfaces=[port], raw_outputs={"show version": "lab"})
        job = dict(host=host, vendor="Ruckus", device_type="ruckus_fastiron", collector=Mock(),
                   parser=parser, credentials=Credentials("user", "synthetic"), **options)
        switches, errors, stopped, _ = run_poll([job], threading.Event(), 1, connect, stage, Mock())
        self.assertEqual((errors, stopped), ([], False))
        connect.assert_called_once()
        session.disconnect.assert_called_once_with()
        switch, = switches
        self.assertEqual(switch.interfaces, [port])
        self.assertEqual(switch.raw_outputs, {"show version": "lab"})
        self.assertNotIn("Private-marker", repr((switch, stage.call_args_list)))
        commands = [entry.args[0] for entry in session.send_command_timing.call_args_list]
        return switch, stage.call_args.args[1], commands

    def test_stop_preserves_inventory_and_completed_optional_reads(self):
        for stage in ("inventory", "av", "power", "optic", "media"):
            with self.subTest(stage=stage):
                stop = threading.Event()
                session = _session()
                host = "192.0.2.35"
                port = InterfaceEntry("1/2/3", "Up", "Forward", "Full", "10G", "No", "1")
                record = ParsedSwitchData(host, interfaces=[port], raw_outputs={"show version": "lab"})

                def parse(raw):
                    if stage in ("inventory", "av"):
                        stop.set()
                    return record

                def reply(command, **kwargs):
                    if command == "show " + stage or stage == "power":
                        stop.set()
                    return OPTIC + "\nLab#"

                session.send_command_timing.side_effect = reply
                job = dict(host=host, vendor="Ruckus", device_type="ruckus_fastiron", collector=Mock(),
                           parser=Mock(parse=parse), credentials=Credentials("user", "synthetic"),
                           fibre=True, av=stage == "av", power=stage == "power")
                results, errors, stopped, outcomes = run_poll(
                    [job], stop, 1, Mock(return_value=session), Mock(), Mock())
                self.assertTrue(stopped)
                self.assertEqual((results, errors, outcomes[0]), ([record], [], (record, None)))
                self.assertTrue(record.fibre.incomplete)
                self.assertEqual(record.fibre.samples[-1].outcome, "Cancelled")
                self.assertEqual(bool(record.fibre.optics), stage == "media")
                self.assertEqual(bool(record.raw_outputs), stage != "av")
                self.assertEqual(session.send_command_timing.call_count,
                                 {"power": 1, "media": 2, "optic": 1}.get(stage, 0))
                session.disconnect.assert_called_once()

    def test_inventory_requires_explicit_opt_in(self):
        for options in ({}, {"fibre": False}):
            switch, stage, commands = self._poll(**options)
            self.assertFalse(switch.fibre.requested)
            self.assertEqual((stage, commands), (Stage.COLLECTED, []))
        switch, stage, commands = self._poll(OPTIC, MEDIA, fibre=True)
        self.assertTrue(switch.fibre.requested)
        self.assertEqual((stage, commands), (Stage.COLLECTED, ["show optic", "show media"]))

    def test_optical_failure_preserves_inventory_without_reconnecting(self):
        for failure in (ReadTimeout("Private-marker"), DENIED):
            switch, stage, commands = self._poll(failure, fibre=True)
            self.assertEqual((stage, commands), (Stage.INCOMPLETE, ["show optic"]))
            self.assertTrue(switch.fibre.incomplete)

    def test_optics_are_skipped_only_when_the_poe_read_did_not_finish(self):
        switch, _, commands = self._poll(UNSUPPORTED, OPTIC, MEDIA, power=True, fibre=True)
        self.assertEqual(commands, ["show inline power", "show optic", "show media"])
        self.assertFalse(switch.fibre.incomplete)
        mixed = "Power Capacity: Total is 370000 mW.\nCommand not permitted"
        for reply in (DENIED, mixed, UNSUPPORTED + "\n--More--", UNSUPPORTED + "\n" + DENIED, "", "No PoE here"):
            with self.subTest(reply=reply):
                switch, stage, commands = self._poll(reply, OPTIC, MEDIA, power=True, fibre=True)
                self.assertEqual((stage, commands),
                                 (Stage.INCOMPLETE, ["show inline power", "show optic", "show media"]))
                self.assertFalse(switch.fibre.incomplete)
        for failure in (ReadTimeout(), RuntimeError("Private-marker")):
            switch, stage, commands = self._poll(failure, power=True, fibre=True)
            self.assertEqual((stage, commands), (Stage.INCOMPLETE, ["show inline power"]))
            self.assertTrue(switch.fibre.incomplete)
            self.assertIn("Skipped", switch.fibre.samples[0].outcome)
