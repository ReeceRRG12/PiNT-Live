"""Offline desktop package check. Only called by the release smoke test."""

import multiprocessing as mp
import threading
from functools import partial

from pint_live import counter_watch
from pint_live.core.session import Credentials, SwitchTarget


def _simulate(entered, channel, target, device_type):
    """Run the packaged worker with a synthetic switch and no connection."""
    class Fixture:
        def send_command(self, command, read_timeout):
            if command == "show interfaces Gi1/0/1":
                return ("GigabitEthernet1/0/1 is up, line protocol is up (connected)\n"
                        "  12 input errors, 8 CRC, 0 frame, 0 overrun, 0 ignored")
            if command == "show interfaces Gi1/0/2":
                entered.set()
                threading.Event().wait(30)
            raise TimeoutError

        def disconnect(self):
            pass

    # This module is imported afresh in the spawned process.
    counter_watch.open_session = lambda *args, **kwargs: Fixture()
    counter_watch._worker(channel, target, device_type)


def check_counter_reader() -> bool:
    """A real spawn must deliver one sample and be reaped during the next read."""
    entered = mp.get_context("spawn").Event()
    before = set(mp.active_children())
    watch = counter_watch.CounterWatch(SwitchTarget("fixture.invalid", Credentials("", "")),
                                       "cisco_ios", ["Gi1/0/1", "Gi1/0/2"], once=True)
    samples, outcomes = [], []
    runner = threading.Thread(target=lambda: outcomes.append(watch.run(samples.append)))
    # The smoke check runs in a dedicated process before the GUI can accept input.
    original = counter_watch._worker
    counter_watch._worker = partial(_simulate, entered)
    try:
        runner.start()
        try:
            if not entered.wait(20):
                raise RuntimeError("Packaged reader did not reach its second synthetic port")
        finally:
            watch.cancel()
            runner.join(5)
    finally:
        counter_watch._worker = original
    if (runner.is_alive() or set(mp.active_children()) - before or len(samples) != 1
            or samples[0].port != "Gi1/0/1" or samples[0].crc != 8
            or len(outcomes) != 1 or "stopped" not in outcomes[0]):
        raise RuntimeError("Packaged reader did not return a sample and stop cleanly")
    return True
