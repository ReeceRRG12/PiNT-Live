"""Generate a small synthetic PoE poll for Results and Map. No network calls."""

from argparse import ArgumentParser
from pathlib import Path

from pint_live.models import InterfaceEntry, ParsedSwitchData, Poll
from pint_live.parsers import power_cisco, power_hp, power_ruckus
from pint_live.poe import PowerSample
from pint_live.saved_poll import save_poll
from scripts.map_example import sample as map_sample


def sample() -> Poll:
    poll = map_sample()
    core, stage, booth = poll.switches

    def read(switch, driver, command, text):
        if not driver.parse(switch.power, command, text):
            raise ValueError("The example reply was not recognised")
        time = switch.polled_at.isoformat()
        switch.power.samples.append(PowerSample(command, time, "Read"))

    core.interfaces.append(InterfaceEntry("1/1/23", "Down", "Blocking", "", "", "No", "1"))
    read(core, power_ruckus, "show inline power", """
        Power Capacity: Total is 370000 mWatts. Current Free is 90000 mWatts.
        Port Admin Oper ---Power(mWatts)--- PD Type PD Class Pri Fault/Error
             State State Consumed Allocated
        1/1/20 On On 12250 15000
        1/1/21 On Off 0 0
        1/1/22 On Off 0 0
        1/1/23 On Denied 0 0
        Total 210000 280000
    """)
    core.power.notes.append("This example shows selected ports. Totals cover the whole switch.")
    stage.interfaces.append(InterfaceEntry("Gi2/0/5", "Up", "Forward", "Full", "1G", "No", "1"))
    read(stage, power_cisco, "show power inline", """
        Module Available Used Remaining
               (Watts) (Watts) (Watts)
        1 370.0 362.0 8.0
        2 370.0 180.0 190.0
        Interface Admin Oper Power Device Class Max
                             (Watts)
        Gi1/0/4 auto on 15.4 Panel 3 30.0
        Gi2/0/5 auto on 30.0 Camera 4 30.0
    """)
    read(stage, power_cisco, "show power inline police", """
        Interface Admin Oper Admin Oper Cutoff Oper
                  State State Police Police Power Power
        Gi1/0/4 auto on none n/a n/a 8.6
        Gi2/0/5 auto on none n/a n/a 18.5
    """)
    read(booth, power_hp, "show power-over-ethernet", """
        Total Available Power : 600 W
        Total Failover Power : 300 W
        Total Power Drawn : 240 W
        Total Power Reserved : 290 W
        Total Remaining Power : 310 W
    """)
    read(booth, power_hp, "show power-over-ethernet brief", """
        PoE | Power Power Alloc Alloc Actual Configured Detection Power
        Port | Enable Priority By Power Power Type Status Class
        A1 | Yes low usage 33 W 8.6 W Panel Delivering 3
        A2 | Yes low usage 33 W 0 W Searching 0
    """)
    refused = ParsedSwitchData(
        "192.0.2.5", "Annex", polled_at=booth.polled_at,
        interfaces=[InterfaceEntry("Gi1/0/1", "Up", "Forward", "Full", "1G", "No", "1")],
    )
    refused.power.samples.append(PowerSample("show power inline", booth.polled_at.isoformat(), "Refused"))
    poll.switches.append(refused)
    return poll


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="A new JSON poll file")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new file")
    print(save_poll(sample(), args.output))
