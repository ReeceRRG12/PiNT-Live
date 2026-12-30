"""Create an offline Find a device demonstration with fictional addresses."""

from argparse import ArgumentParser
from datetime import datetime, timedelta, timezone
from pathlib import Path

from openpyxl import Workbook

from pint_live.models import InterfaceEntry, LagEntry, MacEntry, ParsedSwitchData, Poll, UnpolledSwitch
from pint_live.saved_poll import save_poll

CAMERA = "0200.0000.00ab"
PRINTER = "0200.0000.00cd"


def sample(ambiguous=False):
    stamp = datetime(2026, 12, 30, 10, 0, tzinfo=timezone.utc)

    def port(number):
        return InterfaceEntry(f"Gi1/0/{number}", "Up", "Forward", "Full", "1G", "No", "20")

    core = ParsedSwitchData("192.0.2.1", "Core", interfaces=[port(1), port(2)], polled_at=stamp,
                            lags=[LagEntry("7", interface="Po7", members=["Gi1/0/1", "Gi1/0/2"])],
                            mac_table=[MacEntry(CAMERA, "Po7", "20", "Dynamic")])
    stage = ParsedSwitchData("192.0.2.2", "Stage", interfaces=[port(3)], polled_at=stamp + timedelta(seconds=4),
                             mac_table=[MacEntry(CAMERA, "Gi1/0/3", "20", "Dynamic")])
    hall = ParsedSwitchData("192.0.2.3", "Hall", interfaces=[port(4), port(5)], polled_at=stamp,
                            mac_table=[MacEntry(PRINTER, "Gi1/0/5", "20", "Dynamic")])
    if ambiguous:
        hall.mac_table.append(MacEntry(CAMERA, "Gi1/0/4", "20", "Dynamic"))
    return Poll([core, stage, hall], [UnpolledSwitch("192.0.2.4", "Timed out")])


def write(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    save_poll(sample(), folder / "one-edge.json")
    save_poll(sample(True), folder / "two-edges.json")
    book = Workbook()
    sheet = book.active
    sheet.append(["IP Address", "MAC Address", "Hostname", "IP Assignment"])
    sheet.append(["192.0.2.40", CAMERA, "camera", "DHCP lease"])
    sheet.append(["192.0.2.50", PRINTER, "printer", "DHCP reserved"])
    book.save(folder / "addresses.xlsx")
    book.close()


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    write(parser.parse_args().directory)
