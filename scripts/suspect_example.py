"""Create two small, entirely synthetic polls to try Suspect ports offline."""

from argparse import ArgumentParser
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pint_live.counters import CounterSample
from pint_live.models import InterfaceEntry, ParsedSwitchData, Poll, PortExpectation
from pint_live.port_history import CounterRun
from pint_live.saved_poll import save_poll


def sample() -> tuple[Poll, Poll]:
    now = datetime(2026, 12, 29, 10, 15, tzinfo=timezone.utc)
    good = ParsedSwitchData("192.0.2.18", "Stage", polled_at=now - timedelta(days=1))
    current = ParsedSwitchData(good.host, good.hostname, polled_at=now)
    for index, (label, link, speed, duplex) in enumerate([
        ("Camera uplink", "Up", "100M", "Full"),
        ("Ticket printer", "Up", "100M", "Full"),
        ("Intercom", "Up", "100M", "Half"),
        ("Lighting", "Up", "1G", "Full"),
        ("Spare", "Disabled", "", ""),
        ("Lectern", "Down", "", ""),
        ("Unlabelled", "", "", ""),
        ("Stage return", "Up", "", ""),
        ("Audio rack", "Up", "1G", "Full"),
    ], 1):
        port = f"Gi1/0/{index}"
        current.interfaces.append(InterfaceEntry(port, link, "", duplex, speed, "No", "1", label))
        good.interfaces.append(InterfaceEntry(port, "Up", "", "Full", "1G", "No", "1", label))
    current.expectations = [PortExpectation("Gi1/0/2", 100, "Full"), PortExpectation("Gi1/0/3", 100)]
    watch = CounterRun(outcome="Counter watch complete.")
    for offset, rising, reset in [(0, 14, 264), (10, 14, 264), (20, 18, 2)]:
        stamp = (now + timedelta(seconds=60 + offset)).isoformat()
        for index, total in [(1, rising), (2, 78), (4, reset)]:
            port = f"Gi1/0/{index}"
            watch.samples.append(CounterSample(port, stamp, f"show interfaces {port}", crc=total, input_errors=total))
    current.counter_runs.append(watch)
    current.counter_runs.append(CounterRun([
        CounterSample("Gi1/0/9", (now + timedelta(minutes=2)).isoformat(), "show interfaces Gi1/0/9", "refused"),
    ], "The switch refused a counter read."))
    return Poll([current]), Poll([good])


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    folder = parser.parse_args().directory
    folder.mkdir(parents=True, exist_ok=True)
    for poll, filename in zip(sample(), ("suspect-ports.json", "known-good.json")):
        print(save_poll(poll, folder / filename))
