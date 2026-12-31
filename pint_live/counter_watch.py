"""Single-use SSH counter checks with an interruptible, bounded session."""

import multiprocessing as mp
import threading
from collections.abc import Callable
from copy import deepcopy
from datetime import datetime
from time import monotonic

from pint_live.collectors.ruckus import read_short
from pint_live.core.enable import EnableError
from pint_live.core.host_keys import HostKeyError
from pint_live.core.session import SwitchTarget, open_session
from pint_live.counters import CounterSample, counter_command, counter_identity, parse_counters

MAX_PORTS = 4
WATCH_SECONDS = 30
INTERVAL_SECONDS = 10
_ROUNDS = 3
_DRIVERS = {"cisco_ios", "cisco_xe", "hp_procurve", "ruckus_fastiron"}
_STOPPED = "Counter check stopped."
_LIMIT = "Counter check reached the 30-second limit."
_FAILED = "Counter check failed. Check the connection and try again."
_ENABLE = "Could not enter enable mode. Check the login in Switches."
_LOGIN = "SSH connection or login failed. Check the switch and login details."
_KEY = "Check the SSH host key in Switches before reading counters."
_ERRORS = {
    "refused": "The switch refused a counter read. Check the login’s permissions.",
    "unavailable": "Counters unavailable. Check the port and the switch’s reply.",
    "unsupported": "The switch does not support this counter command.",
    "error": "Counter read failed or timed out. Check the switch connection.",
}


def _worker(channel, target: SwitchTarget, device_type: str) -> None:
    """Own the only session. Wait for the controller before each command."""
    connection = None
    try:
        try:
            connection = open_session(target, device_type=device_type)
        except HostKeyError:
            channel.send(_KEY)
            return
        except EnableError:
            channel.send(_ENABLE)
            return
        except Exception:
            channel.send(_LOGIN)
            return

        channel.send("ready")
        for _ in range(MAX_PORTS * _ROUNDS):
            try:
                port = channel.recv()
            except EOFError:
                return
            command = counter_command(device_type, port)
            if not command:
                return
            try:
                # FastIron 09.x can confuse the prompt that send_command waits for.
                reply = (read_short(connection, command, 5) if device_type == "ruckus_fastiron"
                         else connection.send_command(command, read_timeout=5))
                timestamp = datetime.now().astimezone().isoformat(timespec="milliseconds")
                sample = parse_counters(device_type, port, reply, timestamp)
            except Exception:
                # Driver errors can contain credentials or a complete CLI reply.
                timestamp = datetime.now().astimezone().isoformat(timespec="milliseconds")
                sample = CounterSample(port, timestamp, command, status="error")
            channel.send(sample)
            if sample.status != "ok":
                return
    finally:
        channel.close()
        if connection is not None:
            try:
                connection.disconnect()
            except Exception:
                pass


class _Stopped(Exception):
    """A cancellation or deadline reached between or during SSH operations."""


class CounterWatch:
    """Run in a background thread. Cancellation also interrupts a blocked login."""

    def __init__(self, target: SwitchTarget, device_type: str, ports: list[str], once: bool = False):
        self._target = deepcopy(target)
        self._driver = device_type
        self._ports = tuple(ports)
        self._once = once
        self._stop = threading.Event()
        self._started = threading.Lock()

    def cancel(self) -> None:
        self._stop.set()

    def _remaining(self, deadline: float) -> float:
        if self._stop.is_set():
            raise _Stopped(_STOPPED)
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise _Stopped(_LIMIT)
        return remaining

    def _receive(self, channel, deadline: float):
        while not channel.poll(min(0.05, self._remaining(deadline))):
            pass
        message = channel.recv()
        self._remaining(deadline)
        return message

    def _collect(self, channel, deadline: float, emit: Callable[[CounterSample], None]) -> str:
        hello = self._receive(channel, deadline)
        if hello != "ready":
            return hello if hello in (_KEY, _LOGIN, _ENABLE) else _FAILED

        due = {}
        for _ in range(1 if self._once else _ROUNDS):
            for port in self._ports:
                # Preserve the minimum interval per port even after a slow read.
                wait = due.get(port, 0) - monotonic()
                if wait > 0:
                    self._stop.wait(min(wait, self._remaining(deadline)))
                self._remaining(deadline)
                due[port] = monotonic() + INTERVAL_SECONDS
                channel.send(port)
                sample = self._receive(channel, deadline)
                if (not isinstance(sample, CounterSample) or sample.port != port
                        or sample.command != counter_command(self._driver, port)
                        or sample.status not in ("ok", *_ERRORS)):
                    return _FAILED
                emit(sample)
                self._remaining(deadline)
                if sample.status != "ok":
                    return _ERRORS[sample.status]
        return "Counter read complete." if self._once else "Counter watch complete."

    def run(self, emit: Callable[[CounterSample], None]) -> str:
        """Return only fixed user messages. No raw switch output crosses the pipe."""
        if not self._started.acquire(blocking=False):
            return "Start a new counter check to read again."
        if self._stop.is_set():
            return _STOPPED
        if self._driver not in _DRIVERS:
            return "Counter checks require a supported SSH switch."
        if (not 1 <= len(self._ports) <= MAX_PORTS
                or any(not isinstance(p, str) or not counter_command(self._driver, p) for p in self._ports)
                or len({counter_identity(self._driver, p) for p in self._ports}) != len(self._ports)):
            return "Choose one to four different supported physical ports on one switch."

        # Spawn avoids inheriting Qt or any other switch session. The target
        # travels through multiprocessing's private pipe, never command arguments.
        deadline = monotonic() + WATCH_SECONDS
        try:
            ctx = mp.get_context("spawn")
            parent, child = ctx.Pipe()
            with parent, child:
                process = ctx.Process(target=_worker, args=(child, self._target, self._driver), daemon=True)
                self._remaining(deadline)
                process.start()
                child.close()
                try:
                    return self._collect(parent, deadline, emit)
                finally:
                    # EOF asks an idle worker to disconnect. Never wait for a
                    # blocked resolver, login, command or driver cleanup on Stop.
                    parent.close()
                    if not self._stop.is_set():
                        process.join(max(0, min(0.3, deadline - monotonic())))
                    if process.is_alive():
                        process.terminate()
                        process.join(0.2)
                    if process.is_alive():
                        process.kill()
                        process.join()
                    process.close()
        except _Stopped:
            return _STOPPED if self._stop.is_set() else _LIMIT
        except Exception:
            return _STOPPED if self._stop.is_set() else _FAILED
