"""Optional PoE reads, after inventory on the existing session. No raw replies retained."""

import re
from datetime import datetime

from netmiko.exceptions import ReadTimeout

from pint_live.core.polling import PollCancelled, collection_warnings
from pint_live.parsers import power_cisco, power_hp, power_ruckus
from pint_live.parsers.common import paged, read_refusal
from pint_live.poe import PowerData, PowerSample


_READS = {
    "Ruckus": (power_ruckus, ("show inline power",)),
    "Cisco IOS": (power_cisco, ("show power inline", "show power inline police")),
    "HP/Aruba": (power_hp, ("show power-over-ethernet", "show power-over-ethernet brief")),
}
_REFUSED = re.compile(
    r"^\s*(?:%\s*)?(?:error[: ]|invalid (?:command|input)|unknown (?:command|input)|"
    r"command not found|(?:command )?not supported|unrecognised command|access denied|"
    r"insufficient privileges|authorization failed|permission denied|not authorized)", re.I | re.M,
)


def collect_power(vendor, connection, stop_requested, *, data=None) -> PowerData:
    if data is None:
        data = PowerData()
    if vendor not in _READS:
        data.notes.append("Unsupported platform. PoE unknown.")
        return data
    driver, commands = _READS[vendor]
    for command in commands:
        if stop_requested():
            data.gap("PoE collection cancelled.")
            raise PollCancelled()
        try:
            # One bounded read per command. A missing FastIron prompt must
            # not leave a partial table looking like a complete switch total.
            if driver is power_ruckus:
                reply = connection.send_command_timing(
                    command, last_read=3.0, read_timeout=30, strip_prompt=False)
                prompt = re.escape(connection.base_prompt)
                if not re.search(r"(?m)^[ \t]*" + prompt + r"[#>]\s*\Z", reply):
                    raise ReadTimeout()
                reply = connection.strip_prompt(reply)
            else:
                reply = connection.send_command(command, read_timeout=30)
            if stop_requested():
                data.gap("PoE collection cancelled.")
                raise PollCancelled()
            if not reply.strip():
                outcome = "Empty reply"
            elif len(reply) > 1_000_000 or any(len(line) > 4096 for line in reply.splitlines()):
                outcome = "Reply exceeded the PoE read limit"
            elif (refusal := read_refusal(reply)) and not paged(reply):
                outcome = refusal
            elif _REFUSED.search(reply) or collection_warnings({command: reply}):
                outcome = "Refused, unsupported or incomplete"
            else:
                outcome = "Read" if driver.parse(data, command, reply) else "Unrecognised reply"
        except PollCancelled:
            raise
        except (ReadTimeout, TimeoutError):
            outcome = "Timed out"
        except Exception:
            # Transport exceptions and unexpected parser errors may contain CLI text.
            outcome = "Read failed"
        data.samples.append(PowerSample(command, datetime.now().astimezone().isoformat(timespec="seconds"), outcome))
        if outcome != "Read":
            break
    return data
