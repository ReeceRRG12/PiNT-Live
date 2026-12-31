"""Read-only commands and parsers for individual Ethernet port counters."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from pint_live.parsers.common import read_refusal


COUNTERS = {
    "crc": "CRC / FCS",
    "input_errors": "Input errors",
    "output_errors": "Output errors",
    "input_discards": "Input discards",
    "output_discards": "Output discards",
    "transitions": "Link transitions",
}
_MAX_COUNT = (1 << 64) - 1


@dataclass
class CounterSample:
    port: str
    timestamp: str
    command: str
    status: str = "ok"
    crc: int | None = None
    input_errors: int | None = None
    output_errors: int | None = None
    input_discards: int | None = None
    output_discards: int | None = None
    transitions: int | None = None
    unit: str = "events"
    clear_age_seconds: int | str | None = None  # IOS reports an elapsed time or "never".

    def __post_init__(self):
        if datetime.fromisoformat(self.timestamp).tzinfo is None:
            raise ValueError("Counter samples need a time zone")
        if self.unit != "events" or self.status not in ("ok", "refused", "unavailable", "error", "unsupported"):
            raise ValueError("Invalid counter unit or status")
        age = self.clear_age_seconds
        if age is not None and (self.status != "ok" or (age != "never" and
                                (type(age) is not int or not 0 <= age <= 3_599_999_999))):
            raise ValueError("Invalid age since counter clear")
        for field in COUNTERS:
            count = getattr(self, field)
            if count is not None and (type(count) is not int or not 0 <= count <= _MAX_COUNT or self.status != "ok"):
                raise ValueError("Invalid counter reading")


# Accept only whole physical identifiers. Never interpolate a range, a logical
# interface, a CLI suffix or an unvalidated token from a poll into a command.
_IOS = ("cisco_ios", "cisco_xe")
_NAMES = {
    "fa": "fastethernet", "gi": "gigabitethernet", "te": "tengigabitethernet",
    "tw": "twogigabitethernet", "fi": "fivegigabitethernet", "twe": "twentyfivegige",
    "fo": "fortygigabitethernet", "fif": "fiftygige", "hu": "hundredgige", "fou": "fourhundredgige",
    "et": "ethernet",
}
_CISCO_PORT = re.compile(r"([A-Za-z]{2,22})((?:(?:0|[1-9][0-9]?)/){1,2}(?:0|[1-9][0-9]{0,2}))")
_ICX_PORT = re.compile(r"(?:0|[1-9][0-9]?)/[1-9][0-9]?/[1-9][0-9]{0,2}(?::[1-4])?")
_HP_PORT = re.compile(r"(?:[1-9][0-9]?/)?[A-Za-z]?[1-9][0-9]{0,2}")


def _ios_name(port: str) -> str | None:
    if match := _CISCO_PORT.fullmatch(port):
        kind = match[1].lower()
        full = _NAMES.get(kind, kind)
        if full in _NAMES.values():
            return full + match[2]
    return None


def counter_identity(device_type: str, port: str) -> str | None:
    """Use one identity for short and long spellings of the same physical port."""
    driver = device_type.removesuffix("_telnet")
    if driver in _IOS:
        return _ios_name(port)
    if driver == "ruckus_fastiron" and _ICX_PORT.fullmatch(port):
        return port
    if driver == "hp_procurve" and _HP_PORT.fullmatch(port):
        return port.lower()
    return None


def counter_command(device_type: str, port: str) -> str | None:
    if not counter_identity(device_type, port):
        return None
    if device_type.removesuffix("_telnet") == "ruckus_fastiron":
        return f"show interfaces ethernet {port}"
    return f"show interfaces {port}"


_CLEAR = re.compile(r'Last clearing of "show interface" counters (never|[0-9]{1,6}:[0-5][0-9]:[0-5][0-9])', re.I)
_PAGER = re.compile(r"--\s*more\s*--|press (?:any key|space) to continue", re.I)
_HEADER = re.compile(r"([0-9.A-Za-z]{1,25} ?[0-9/]{1,12}(?::[0-9])?) is "
                     r"(?:administratively down|up|down|disabled|err-disabled)(?: \([^()]*\))?, "
                     r"line protocol is (?:up|down)(?: \([^()]*\))?", re.I)
_HP_HEADER = re.compile(r"Status and Counters - Port Counters for port (\S+)", re.I)


def _identifies(driver, port, line):
    if driver == "hp_procurve":
        match = _HP_HEADER.fullmatch(line)
        return match and match[1].lower() == port.lower()
    if not (match := _HEADER.fullmatch(line)):
        return False
    if driver in _IOS:
        return _ios_name(match[1]) == _ios_name(port)
    return re.fullmatch(r"(?:(?:[0-9]{1,3}(?:\.5)?|Ten)?Gigabit|Fast)?Ethernet ?" + re.escape(port),
                        match[1], re.I)


# Match whole labelled rows. HP's second column may include an unrelated
# collision or queue length. Cisco's unqualified output drops may count bytes.
_HP_ROWS = (
    r"FCS Rx ?: ?(?P<crc>\S+)(?: Drops Tx ?: ?(?P<output_discards>\S+))?",
    r"Total Rx Errors ?: ?(?P<input_errors>\S+)(?: Deferred Tx ?: ?\S+)?",
    r"Discard Rx ?: ?(?P<input_discards>\S+)(?: Out Queue Len ?: ?\S+)?",
    r"Drops Tx ?: ?(?P<output_discards>\S+)",
)
_ERRORS = (
    r"(?P<input_errors>\S+) input errors(?:, (?P<crc>\S+) CRC(?:, \S+ frame(?:, \S+ overrun)?, \S+ ignored)?)?",
    r"(?P<output_errors>\S+) output errors(?:, \S+ collisions(?:, \S+ interface resets)?)?",
)
_INPUT_QUEUE = (r"Input queue: [0-9]+/[0-9]+/(?P<input_discards>[0-9]+)/[0-9]+ "
                r"\(size/max/drops/flushes\)(?:; Total output drops: [0-9]+)?")
_IOS_ROWS = (*_ERRORS, _INPUT_QUEUE)


def _value(text: str, hp: bool):
    if hp and re.fullmatch(r"[0-9]{1,3}(?:,[0-9]{3}){1,6}", text):
        text = text.replace(",", "")
    if re.fullmatch(r"[0-9]{1,20}", text):
        value = int(text)
        if value <= _MAX_COUNT:
            return value
    return None


def parse_counters(device_type: str, port: str, reply: str, timestamp: str) -> CounterSample:
    """Keep only attributable event counts from one port, with the supplied sample time."""
    command = counter_command(device_type, port)

    def missing(status="unavailable"):
        return CounterSample(port, timestamp, command or "", status)

    if not command:
        return missing("unsupported")
    if len(reply) > 65536:
        return missing()
    lines = reply.splitlines()
    if len(lines) > 512 or any(len(line) > 2048 for line in lines):
        return missing()
    if refusal := read_refusal(reply):
        return missing("refused" if refusal == "Access refused" else "unsupported")
    lines = [" ".join(line.split()) for line in lines if line.strip()]
    if not lines or _PAGER.search(reply):
        return missing()

    driver = device_type.removesuffix("_telnet")
    if re.fullmatch(r"(?:\S{1,64}[>#] ?)?" + re.escape(command), lines[0], re.I):
        lines.pop(0)
    if not lines or not _identifies(driver, port, lines[0]):
        return missing()
    hp = driver == "hp_procurve"
    rows = _HP_ROWS if hp else _IOS_ROWS if driver in _IOS else _ERRORS
    seen = {}
    age = None
    for line in lines[1:]:
        if driver in _IOS and (clear := _CLEAR.fullmatch(line)):
            if age is not None:
                return missing()
            age = clear[1].lower()
            if age != "never":
                hours, minutes, seconds = map(int, age.split(":"))
                age = hours * 3600 + minutes * 60 + seconds
            continue
        if "line protocol is " in line.lower() or "port counters for port " in line.lower():
            return missing()
        for pattern in rows:
            if match := re.fullmatch(pattern, line, re.I):
                for field, token in match.groupdict().items():
                    if token is not None:
                        seen.setdefault(field, set()).add(_value(token, hp))
                break
    values = {key: next(iter(counts)) for key, counts in seen.items() if len(counts) == 1 and None not in counts}
    return CounterSample(port, timestamp, command, clear_age_seconds=age, **values) if values else missing()
