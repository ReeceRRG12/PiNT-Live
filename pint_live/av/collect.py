"""Optional show commands on the already open, selected switch's session."""

import re

from netmiko.exceptions import ReadTimeout

from pint_live.av import cisco_ios, hp_aruba, ruckus
from pint_live.av.models import Evidence
from pint_live.collectors.ruckus import _read_to_prompt
from pint_live.core.polling import PollCancelled, collection_warnings
from pint_live.models import ParsedSwitchData

DRIVERS = {"Cisco IOS": cisco_ios, "HP/Aruba": hp_aruba, "Ruckus": ruckus}

_ERROR = re.compile(
    r"^\s*(?:%\s*)?(?:error[: ]|invalid (?:command|input)|unknown (?:command|input)|"
    r"command not found|(?:command )?not supported|unrecognised command|"
    r"access denied|insufficient privileges|authorization failed|permission denied)|--\s*more\s*--",
    re.I | re.M,
)


def _read(connection, command, fastiron, stop_requested):
    if not fastiron:
        return connection.send_command(command, read_timeout=60)
    output = connection.send_command_timing(command, last_read=3.0, read_timeout=60, strip_prompt=False)
    output, complete = _read_to_prompt(connection, output, stop_requested)
    if not complete:
        raise ReadTimeout()
    return connection.strip_prompt(output)


def collect_av(data: ParsedSwitchData, vendor: str, connection, stop_requested) -> None:
    """Keep ordinary results when an optional read fails. Never retain its raw reply."""
    driver = DRIVERS.get(vendor)
    if driver is None:
        data.av = Evidence(vendor=vendor, gaps=["Unsupported platform. IGMP and QoS unknown."])
        return
    config = data.raw_outputs.get("show running-config", "")
    gaps = collection_warnings({"show running-config": config})
    if gaps:
        config = ""
    outputs = {}
    commands = list(driver.COMMANDS)
    follow_ups = getattr(driver, "follow_ups", lambda command, output: [])
    for index, command in enumerate(commands):
        if stop_requested():
            raise PollCancelled()
        try:
            output = _read(connection, command, driver is ruckus, stop_requested)
        except PollCancelled:
            raise
        except Exception as error:
            # The prompt may be out of sync. Do not attribute the tail of this
            # answer to another command or forward an exception containing CLI.
            reason = "timed out" if isinstance(error, (ReadTimeout, TimeoutError)) else "failed"
            gaps.append(f"{command} {reason}")
            gaps.extend(f"{item} not read" for item in commands[index + 1:])
            break
        if not output.strip():
            gaps.append(f"{command} returned no data")
        elif _ERROR.search(output) or collection_warnings({command: output}):
            gaps.append(f"{command} refused, unsupported or incomplete")
        else:
            outputs[command] = output
            # Each driver's list is fixed. These read one port of a reply already accepted.
            commands.extend(follow_ups(command, output))
    try:
        data.av = driver.parse(data, config, outputs)
    except (ValueError, IndexError, KeyError, TypeError, OverflowError):
        data.av = Evidence(vendor=vendor, gaps=["Unrecognised AV output. IGMP and QoS unknown."])
    data.av.gaps = list(dict.fromkeys(gaps + data.av.gaps))
