"""Data collector for Ruckus ICX (FastIron OS) switches."""

import re
import time
from dataclasses import dataclass

from netmiko.exceptions import ReadTimeout

from pint_live.core.polling import PollCancelled

_PAUSE_LIMIT = 30       # seconds of silence allowed part-way through a command
_READ_LIMIT = 120       # seconds allowed for one command


@dataclass
class RawSwitchData:
    host: str
    version_output: str = ""
    interfaces_output: str = ""
    mac_table_output: str = ""
    lag_output: str = ""
    lldp_neighbors_output: str = ""
    cdp_neighbors_output: str = ""
    running_config_output: str = ""


def _read_to_prompt(connection, output: str, stop_requested) -> tuple[str, bool]:
    """Read on until the output ends with the prompt, and say whether it did."""
    prompt = re.compile(r"(?m)^[ \t]*" + re.escape(connection.base_prompt) + r"[#>]\s*\Z")
    started = heard = time.monotonic()
    while not prompt.search(output):
        now = time.monotonic()
        if now - heard > _PAUSE_LIMIT or now - started > _READ_LIMIT:
            return output, False
        if stop_requested():
            raise PollCancelled()
        time.sleep(0.1)
        more = connection.read_channel()
        if more:
            output += more
            heard = time.monotonic()
    return output, True


def collect(connection, host: str, stop_requested=lambda: False) -> RawSwitchData:
    """
    Run collection commands against an open Netmiko session.
    Returns RawSwitchData containing raw CLI output for each command.
    """
    data = RawSwitchData(host=host)

    commands = {
        "version_output":        "show version",
        "interfaces_output":     "show interfaces brief",
        "mac_table_output":      "show mac-address",
        "lag_output":            "show lag",
        "lldp_neighbors_output": "show lldp neighbors detail",
        "cdp_neighbors_output":  "show fdp neighbors detail",
        "running_config_output": "show running-config",
    }

    wait_for_prompt = True
    for attr, cmd in commands.items():
        if stop_requested():
            raise PollCancelled()
        # FastIron 09.x can confuse Netmiko's learned prompt after
        # skip-page-display. Timing-based reads avoid waiting for that
        # incorrect prompt; a command completes after three quiet seconds.
        output = connection.send_command_timing(
            cmd,
            last_read=3.0,
            read_timeout=_READ_LIMIT,
            strip_prompt=False,
        )
        # A busy switch can pause for longer than that part-way through, which
        # would cut this output short and spill the rest into the next command.
        # The prompt has to come last, because "show version" often starts with
        # some left over from logging in.
        if wait_for_prompt:
            output, finished = _read_to_prompt(connection, output, stop_requested)
            if not finished and attr == "version_output":
                wait_for_prompt = False     # not the prompt Netmiko learned
            elif not finished and not re.search(
                r"(?m)^[ \t]*" + re.escape(connection.base_prompt) + r"[#>][ \t]*\r?$", output,
            ):
                raise ReadTimeout(f"{host} stopped part-way through {cmd}")
        setattr(data, attr, connection.strip_prompt(output))

    return data
