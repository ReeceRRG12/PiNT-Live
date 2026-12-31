"""Cisco IOS and IOS XE digital optical monitoring and port inventory."""

import re

from pint_live.fibre import Metric, Optic, UNITS
from pint_live.parsers.cisco_ios import _normalize_port

COMMAND = "show interfaces transceiver detail"
MODEL_COMMAND = "show inventory"

_PORT = re.compile(r"(Fa|Gi|Te|Tw|Fi|Twe|Fif|Et|Fo|Fou|Hu)((?:(?:0|[1-9][0-9]?)/){1,3}(?:0|[1-9][0-9]{0,2}))", re.I)
_OTHER_INTERFACE = re.compile(r"[a-zA-Z]{1,24}[0-9][0-9/.:]{0,15}")
_NAME = re.compile(r'NAME:\s*"([^"]{1,48})",\s*DESCR:\s*"[^"]*"', re.I)
_PID = re.compile(r'PID:\s*([a-z0-9][a-z0-9+._-]{0,47})\s*,\s*VID:.*', re.I)


def _port(name: str) -> str:
    match = _PORT.fullmatch(_normalize_port(name))
    return match[1].capitalize() + match[2] if match else ""


def models(reply: str) -> dict[str, str]:
    """Only take the PID immediately following a physical interface NAME."""
    found = {}
    conflicts = set()
    port = ""
    for line in reply.splitlines():
        line = line.strip()
        if name := _NAME.fullmatch(line):
            port = _port(name[1])
            continue
        if port and (pid := _PID.fullmatch(line)):
            model = pid[1]
            if model.casefold() not in {"unknown", "na", "unspecified", "none"}:
                if port in found and found[port] != model:
                    conflicts.add(port)
                found[port] = model
        port = ""
    return {name: model for name, model in found.items() if name not in conflicts}


# The last four columns run from high alarm to low alarm on the switch.
# Validate the headers together, as the Tx and Rx unit rows are identical.
_COLUMNS = "high alarm high warn low warn low alarm"
_TABLES = {
    "temperature": ("temperature", "(celsius)" + " (celsius)" * 4),
    "voltage": ("voltage", "(volts)" + " (volts)" * 4),
    "current": ("bias", "(milliamperes)" + " (ma)" * 4),
    "transmit power": ("tx", "(dbm)" + " (dbm)" * 4),
    "receive power": ("rx", "(dbm)" + " (dbm)" * 4),
}
_CELL = r"(?:[+-]?[0-9]{1,6}(?:\.[0-9]{1,6})?|n/?a)"
# An optional A2D value in parentheses is the raw sensor readout. Only the
# first value is the displayed measurement. A separate sign is a status flag.
_READING = re.compile(
    rf"({_CELL})(?: *\( *{_CELL} *\))? *(--?|\+\+?)?" + rf" ({_CELL})" * 4, re.I
)
_FLAGGED = re.compile(
    rf"({_CELL})(?: *\( *{_CELL} *\))? *(--?|\+\+?)(?: {_CELL}){{0,3}}", re.I
)
_FLAGS = {"++": "alarm", "--": "alarm", "+": "warning", "-": "warning"}


def _table(top: str, middle: str, units: str) -> tuple[str, bool] | None:
    if top.removeprefix("optical ") != _COLUMNS or not middle.endswith(" threshold" * 4):
        return None
    table = _TABLES.get(middle.removesuffix(" threshold" * 4))
    if table:
        key, expected = table
        for prefix in ("port ", "port lane "):
            if units == prefix + expected:
                return key, prefix == "port lane "
    return None


def _number(value: str) -> float | None:
    return None if value.lower() in {"na", "n/a"} else float(value)


def parse(command: str, reply: str, timestamp: str) -> list[Optic]:
    """Join complete labelled rows by physical interface and explicit lane."""
    if command != COMMAND:
        return []
    records = {}
    conflicts = set()
    incomplete = set()
    uncertain_lanes = set()
    top = middle = ""
    table = None
    comparable = True
    for raw in reply.splitlines():
        fields = raw.split()
        if not fields:
            continue
        line = " ".join(fields).lower()
        if line.startswith("the threshold values are "):
            comparable = line.rstrip(".") == "the threshold values are calibrated"
        if line.startswith("port "):
            table = _table(top, middle, line)
        elif table and (port := _port(fields[0])):
            key, has_lane = table
            lane = ""
            if has_lane:
                if len(fields) < 2:
                    uncertain_lanes.add(port)
                    continue
                if re.fullmatch(r"0|[1-9][0-9]?", fields[1]):
                    lane = fields[1]
                elif fields[1].lower() not in {"na", "n/a"}:
                    uncertain_lanes.add(port)
                    continue
            row = " ".join(fields[2 if has_lane else 1:])
            if match := _READING.fullmatch(row):
                value, flag, ha, hw, lw, la = match.groups()
                metric = Metric(_number(value), UNITS[key], _number(la), _number(lw),
                                _number(hw), _number(ha), _FLAGS.get(flag, ""), comparable)
            else:
                incomplete.add(port)
                if lane:
                    uncertain_lanes.add(port)
                # An explicit status survives a truncated tail. Never shift limits.
                if not (flagged := _FLAGGED.fullmatch(row)):
                    continue
                metric = Metric(_number(flagged[1]), UNITS[key], indicator=_FLAGS[flagged[2]])
            identity = (port, lane)
            if identity not in records:
                records[identity] = Optic(port, command, timestamp, lane=lane)
            optic = records[identity]
            if key in optic.readings and optic.readings[key] != metric:
                conflicts.add((identity, key))
            optic.readings[key] = metric
        # Skip unsupported interface rows without losing the next valid port.
        elif not re.fullmatch(r"[- ]+", line) and not _OTHER_INTERFACE.fullmatch(fields[0]):
            table = None
        top, middle = middle, line

    for identity, key in conflicts:
        optic = records[identity]
        del optic.readings[key]
        optic.partial = True
        optic.note = "Conflicting optical readings omitted."
        if not optic.readings:
            optic.status = "unknown"
    for optic in records.values():
        if optic.port in incomplete or optic.port in uncertain_lanes:
            optic.partial = True
            optic.lane_uncertain = optic.port in uncertain_lanes
            optic.note = (optic.note + " Incomplete optical table.").strip()
    return list(records.values())
