"""Create an ordinary synthetic poll for the Map. No sessions or network reads."""

from argparse import ArgumentParser
from datetime import datetime, timezone
from pathlib import Path

from pint_live.models import InterfaceEntry, LagEntry, NeighborEntry, ParsedSwitchData, Poll, UnpolledSwitch
from pint_live.saved_poll import save_poll


def sample() -> Poll:
    def switch(number, hostname, *ports):
        return ParsedSwitchData(
            f"192.0.2.{number}", hostname,
            interfaces=[InterfaceEntry(port, "Up", "Forward", "Full", "1G", "Yes", "1") for port in ports],
            polled_at=datetime(2026, 12, 29, 9, 15, number, tzinfo=timezone.utc),
        )

    core = switch(1, "Core", "1/1/20", "1/1/21", "1/1/22")
    stage = switch(2, "Stage", "Gi1/0/1", "Gi1/0/2", "Gi1/0/3", "Gi1/0/4")
    booth = switch(3, "Booth", "A1", "A2")
    core.lags = [LagEntry("6", interface="lg6", members=["1/1/20", "1/1/21"], link="Up")]
    stage.lags = [LagEntry("2", interface="Po2", members=["Gi1/0/1", "Gi1/0/2"], link="Up")]
    for i in range(1, 4):
        core.neighbors.append(NeighborEntry("LLDP", f"1/1/{19+i}", "Stage", stage.host, f"GigabitEthernet1/0/{i}"))
        stage.neighbors.append(NeighborEntry("CDP", f"Gi1/0/{i}", "Core", core.host, f"ethe 1/1/{19+i}"))
    core.neighbors.append(NeighborEntry("CDP/FDP", "1/1/20", "Stage", stage.host, "Gi1/0/1"))
    stage.neighbors.append(NeighborEntry("LLDP", "Gi1/0/4", "Booth", booth.host, "a1"))
    return Poll([core, stage, booth], [UnpolledSwitch("192.0.2.4", "Timed out")])


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="A new JSON poll file")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new file")
    print(save_poll(sample(), args.output))
