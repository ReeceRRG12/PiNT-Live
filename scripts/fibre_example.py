"""Generate a small synthetic poll and workbook for offline Fibre health review."""

from argparse import ArgumentParser
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pint_live.exporters.excel import export
from pint_live.fibre import FibreSample, Metric, Optic
from pint_live.models import InterfaceEntry, NeighborEntry, ParsedSwitchData, Poll
from pint_live.saved_poll import load_poll, save_poll


def sample() -> Poll:
    now = datetime(2026, 12, 29, 11, 15, tzinfo=timezone.utc)
    command = "show interfaces transceiver detail"
    core = ParsedSwitchData("192.0.2.41", "Core", polled_at=now)
    stage = ParsedSwitchData("192.0.2.42", "Stage", polled_at=now + timedelta(seconds=12))
    rack = ParsedSwitchData("192.0.2.43", "Rack", polled_at=now)

    def interface(device, port):
        device.interfaces.append(InterfaceEntry(port, "Up", "", "Full", "10G", "Yes", "1"))

    for device, peer in ((core, stage), (stage, core)):
        stamp = device.polled_at.isoformat()
        device.fibre.samples.extend([FibreSample(command, stamp, "Read"), FibreSample("show inventory", stamp, "Read")])
        for number in (1, 2):
            port = f"Te1/1/{number}"
            interface(device, port)
            device.neighbors.append(NeighborEntry("LLDP", port, peer.hostname, peer.host, port))
            low = device is stage and number == 2
            device.fibre.optics.append(Optic(port, command, stamp, model="SFP-10G-LR",
                model_command="show inventory", model_time=stamp, readings={
                    "tx": Metric(-2.1 if device is core else -1.65, "dBm", -10, -8, 1, 2),
                    "rx": Metric(-19.25 if low else -4.5, "dBm", -16, -13, 0, 1,
                                 indicator="alarm" if low else ""),
                    "temperature": Metric(34.5, "°C", -10, 0, 70, 80),
                    "bias": Metric(7.34, "mA", 1, 2, 30, 40),
                    "voltage": Metric(3.28, "V", 2.9, 3, 3.5, 3.6),
                }))

    stamp = now.isoformat()
    interface(core, "Te1/1/3")
    core.neighbors.append(NeighborEntry("LLDP", "Te1/1/3", "Unpolled", "192.0.2.49", "A1"))
    core.fibre.optics.append(Optic("Te1/1/3", command, stamp, readings={"rx": Metric(-9.2, "dBm")}))
    interface(core, "Fo1/2/1")
    for lane, power in enumerate((-3.1, -3.3, -4.2, -5.7), 1):
        core.fibre.optics.append(Optic("Fo1/2/1", command, stamp, str(lane), "QSFP-40G-SR4",
                                      readings={"tx": Metric(-1.5, "dBm"), "rx": Metric(power, "dBm")},
                                      model_command="show inventory", model_time=stamp))
    for index, status in enumerate(("unsupported", "non-optical", "absent", "stale"), 3):
        port = f"Te1/1/{index}"
        interface(stage, port)
        optic = Optic(port, command, stage.polled_at.isoformat(), status=status)
        if status == "absent":
            stage.interfaces[-1].link = "Down"
        if status == "stale":
            optic.timestamp = (now - timedelta(minutes=12)).isoformat()
            optic.readings["rx"] = Metric(-4.6, "dBm")
        stage.fibre.optics.append(optic)
    rack.fibre.samples.append(FibreSample(command, stamp, "Access refused"))
    return Poll([core, stage, rack])


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    folder = parser.parse_args().directory
    folder.mkdir(parents=True, exist_ok=True)
    saved = save_poll(sample(), folder / "fibre-example.json")
    print(saved)
    print(export(load_poll(saved), folder / "fibre-example.xlsx"))
