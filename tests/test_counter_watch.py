"""Offline counter-watch checks. Spawned workers also use simulated SSH sessions."""

import multiprocessing as mp
import threading
import time
import unittest
from functools import partial
from unittest.mock import Mock, call, patch

from pint_live import counter_watch as watch
from pint_live.core.host_keys import HostKeyError
from pint_live.core.session import Credentials, SwitchTarget
from pint_live.counters import CounterSample, counter_command


_IOS = "cisco_ios"
_P1 = "Gi1/0/1"
_P2 = "Gi1/0/2"
_SAMPLE = """GigabitEthernet1/0/1 is up, line protocol is up (connected)
  12 input errors, 8 CRC, 0 frame, 0 overrun, 0 ignored
  0 output errors, 0 collisions, 0 interface resets"""
_TIME = "2026-12-29T09:15:00+00:00"


def _target():
    return SwitchTarget("192.0.2.3", Credentials("operator", "private-login", "private-enable"))


def _offline_child(block, entered, channel, target, device_type):
    def stall(*args, **kwargs):
        entered.set()
        time.sleep(15)
        raise TimeoutError("private-login")

    with patch.object(watch, "open_session") as connect:
        if block == "login":
            connect.side_effect = stall
        elif block == "read":
            connect.return_value.send_command.side_effect = stall
        else:
            connect.return_value.send_command.return_value = _SAMPLE
        watch._worker(channel, target, device_type)


class CounterWatchTests(unittest.TestCase):
    def test_invalid_requests_and_telnet_stop_before_spawn(self):
        with patch.object(watch.mp, "get_context") as spawn:
            for driver, ports in [
                ("cisco_ios_telnet", [_P1]), ("other", [_P1]), (_IOS, []),
                (_IOS, [_P1, _P1]), (_IOS, [_P1, _P1.lower()]),
                (_IOS, [_P1, "GigabitEthernet1/0/1"]), ("hp_procurve", ["A1", "a1"]),
                (_IOS, [f"Gi1/0/{n}" for n in range(1, 6)]),
                (_IOS, [_P1, "Po2"]), (_IOS, [_P1 + "\nshow version"]),
            ]:
                with self.subTest(driver=driver, ports=ports):
                    result = watch.CounterWatch(_target(), driver, ports).run(self.fail)
                    self.assertTrue(result)
            pending = watch.CounterWatch(_target(), _IOS, [_P1])
            pending.cancel()
            self.assertIn("stopped", pending.run(self.fail))
            spawn.assert_not_called()

    def test_one_approved_session_and_no_more_reads_on_refusal_or_timeout(self):
        for reply, status in [
            ("% Authorization failed", "refused"),
            (_SAMPLE.replace("1/0/1", "1/0/2") + "\nCommand not permitted", "refused"),
            ("--More--", "unavailable"),
            ("Invalid command", "unsupported"),
            (TimeoutError("private-login"), "error"),
        ]:
            with self.subTest(status=status), patch.object(watch, "open_session") as connect:
                channel = Mock()
                channel.recv.side_effect = [_P1, _P2, _P1]
                target = _target()
                connection = connect.return_value
                connection.send_command.side_effect = [_SAMPLE, reply]
                watch._worker(channel, target, _IOS)
                connect.assert_called_once_with(target, device_type=_IOS)
                self.assertEqual(connection.send_command.call_args_list, [
                    call("show interfaces Gi1/0/1", read_timeout=5),
                    call("show interfaces Gi1/0/2", read_timeout=5)])
                self.assertEqual(channel.recv.call_count, 2)
                self.assertEqual(channel.send.call_args_list[1].args[0].crc, 8)
                self.assertEqual(channel.send.call_args_list[2].args[0].status, status)
                self.assertNotIn("private-login", repr(channel.send.call_args_list))
                connection.disconnect.assert_called_once()

    def test_ruckus_is_read_to_its_prompt_without_waiting_for_a_learned_one(self):
        """FastIron can leave a late prompt from logging in, and can pause within a reply."""
        port = _SAMPLE.replace("GigabitEthernet1/0/1", "GigabitEthernet1/1/1").replace(" (connected)", "")
        command = "show interfaces ethernet 1/1/1"
        for first, later in (
            (f"{command}\n{port}\nSSH@EDGE#", []),
            (f"Disable page display mode\nSSH@EDGE#{command}\n{port}\nSSH@EDGE#", []),
            ("Disable page display mode\nSSH@EDGE#", [f"{command}\r\n", f"{port[:70]}", f"{port[70:]}\r\nSSH@EDGE#"]),
        ):
            with self.subTest(first=first), patch.object(watch, "open_session") as connect, \
                    patch("pint_live.collectors.ruckus.time.sleep"):
                connection = connect.return_value
                connection.send_command_timing.return_value = first
                connection.read_channel.side_effect = later
                channel = Mock()
                channel.recv.side_effect = ["1/1/1", EOFError()]
                watch._worker(channel, _target(), "ruckus_fastiron")
                sample = channel.send.call_args.args[0]
                self.assertEqual((sample.status, sample.crc), ("ok", 8))
                connection.send_command.assert_not_called()

    def test_a_ruckus_reply_that_never_ends_is_a_failed_read(self):
        with patch.object(watch, "open_session") as connect, patch("pint_live.collectors.ruckus.time") as clock:
            clock.monotonic.side_effect = [0, 1, 6]
            connect.return_value.send_command_timing.return_value = f"show interfaces ethernet 1/1/1\n{_SAMPLE}"
            connect.return_value.read_channel.return_value = ""
            channel = Mock()
            channel.recv.side_effect = ["1/1/1", EOFError()]
            watch._worker(channel, _target(), "ruckus_fastiron")
        self.assertEqual(channel.send.call_args.args[0].status, "error")

    def test_untrusted_key_and_login_fail_closed_once(self):
        for exc, label in [(HostKeyError("private-login"), "host key"),
                           (watch.EnableError("private-enable"), "enable"),
                           (TimeoutError("private-login"), "login")]:
            with self.subTest(label=label), patch.object(watch, "open_session", side_effect=exc) as connect:
                channel = Mock()
                watch._worker(channel, _target(), _IOS)
                connect.assert_called_once()
                channel.recv.assert_not_called()
                channel.send.assert_called_once()
                message = channel.send.call_args.args[0]
                self.assertIn(label, message)
                self.assertNotIn("private", message)

    def test_three_snapshots_with_no_catch_up_after_slow_port(self):
        job = watch.CounterWatch(_target(), _IOS, [_P1, _P2])
        reads, samples = [], []
        channel = Mock()
        now = 0.0

        def advance(seconds):
            nonlocal now
            now += seconds

        def request(port):
            reads.append((port, now))
            if len(reads) == 1:
                advance(4)
            channel.recv.return_value = CounterSample(port, _TIME, counter_command(_IOS, port), crc=1)

        channel.recv.return_value = "ready"
        channel.send.side_effect = request
        with patch.object(watch, "monotonic", lambda: now), patch.object(job._stop, "wait", advance):
            self.assertIn("complete", job._collect(channel, 30, samples.append))
        self.assertEqual(reads, [(_P1, 0), (_P2, 4), (_P1, 10), (_P2, 14), (_P1, 20), (_P2, 24)])
        self.assertEqual(len(samples), 6)

    def test_deadline_stops_an_unresponsive_worker(self):
        job = watch.CounterWatch(_target(), _IOS, [_P1])
        channel = Mock()
        with patch.object(watch, "monotonic", side_effect=[0, 29.99, 30]):
            channel.poll.return_value = False
            with self.assertRaisesRegex(watch._Stopped, "limit"):
                job._collect(channel, 30, self.fail)
        channel.send.assert_not_called()
        self.assertLess(channel.poll.call_args.args[0], .05)

    def test_stop_between_rounds_requests_no_more_reads(self):
        job = watch.CounterWatch(_target(), _IOS, [_P1])
        samples = []
        channel = Mock()
        channel.recv.side_effect = ["ready", CounterSample(_P1, _TIME, counter_command(_IOS, _P1), crc=0)]
        with patch.object(job._stop, "wait", lambda seconds: job.cancel()):
            with self.assertRaisesRegex(watch._Stopped, "stopped"):
                job._collect(channel, time.monotonic() + 30, samples.append)
        self.assertEqual(len(samples), 1)
        channel.send.assert_called_once_with(_P1)

    def test_worker_start_failure_has_no_sensitive_text_or_retry(self):
        job = watch.CounterWatch(_target(), _IOS, [_P1])
        with patch.object(watch.mp, "get_context") as context:
            context.return_value.Pipe.side_effect = OSError("private-login")
            result = job.run(self.fail)
        context.assert_called_once_with("spawn")
        self.assertIn("failed", result)
        self.assertNotIn("private", result)

    def test_unexpected_message_cannot_leak_text_or_another_port(self):
        for message in ["private-login", CounterSample(_P2, _TIME, "private-enable")]:
            job = watch.CounterWatch(_target(), _IOS, [_P1])
            channel = Mock()
            channel.recv.side_effect = ["ready", message]
            result = job._collect(channel, time.monotonic() + 30, self.fail)
            self.assertIn("failed", result)
            self.assertNotIn("private", result)
            channel.send.assert_called_once_with(_P1)

    def test_spawned_once_and_cancellation_from_first_sample(self):
        for once in [True, False]:
            prior = set(mp.active_children())
            samples = []
            job = watch.CounterWatch(_target(), _IOS, [_P1] if once else [_P1, _P2], once=once)

            def emit(sample):
                samples.append(sample)
                if not once:
                    job.cancel()

            with patch.object(watch, "_worker", partial(_offline_child, "", None)):
                result = job.run(emit)
                self.assertIn("complete" if once else "stopped", result)
                self.assertEqual([s.crc for s in samples], [8])
                self.assertIn("new counter check", job.run(self.fail))
            self.assertFalse(set(mp.active_children()) - prior)

    def test_cancellation_reaps_a_real_spawn_blocked_on_login_or_read(self):
        for stage in ["login", "read"]:
            with self.subTest(stage=stage):
                prior = set(mp.active_children())
                entered = mp.get_context("spawn").Event()
                job = watch.CounterWatch(_target(), _IOS, [_P1])
                results, samples = [], []
                with patch.object(watch, "_worker", partial(_offline_child, stage, entered)):
                    thread = threading.Thread(target=lambda: results.append(job.run(samples.append)))
                    thread.start()
                    try:
                        self.assertTrue(entered.wait(10), "Simulated SSH did not start")
                    finally:
                        job.cancel()
                        thread.join(3)
                self.assertFalse(thread.is_alive())
                self.assertFalse(set(mp.active_children()) - prior)
                self.assertEqual(samples, [])
                self.assertIn("stopped", results[0])
