"""FastIron switch-wide DOM. Numeric thresholds require a separate per-port command."""

import re

from pint_live.fibre import Metric, NAMES, Optic, UNITS
from pint_live.parsers.common import complete_table


COMMAND = "show optic"
MODEL_COMMAND = "show media"

_PORT = r"([1-9][0-9]?/[1-9][0-9]?/[1-9][0-9]{0,2}(?::[1-4])?)"
_MEDIA = re.compile(rf"Port {_PORT} ?: Type ?: (.+)", re.I)
# Restrict the media field to recognisable optical types. No serial, free-form
# description, part-number line, vendor name or unqualified copper cable.
_TYPE = re.compile(
    r"[1-9][0-9]{0,2}G(?:E|BASE)?[ _-](?:M-)?"
    r"(?:[SELZ]X|[UELSVFDZ]?R|USR|LHA|GBX[DU]|BX[DU]?|CWDM|DWDM|AOC)[0-9]{0,2}"
    r"(?: PAM4)?(?: [0-9]{1,5}k?m)?(?: ?\((?:Q?SFP(?: ?\+|28|56|DD)?|XFP)\))?", re.I,
)
_HEADERS = {
    "port temperature tx power rx power tx bias current": ("temperature", "tx", "rx", "bias"),
    "port temperature voltage tx power rx power tx bias current": ("temperature", "voltage", "tx", "rx", "bias"),
}
_LANES = {
    "chan " + " ".join(f"{field} #{i}" for i in range(1, 5)): key
    for field, key in (("rx power", "rx"), ("tx power", "tx"), ("tx bias", "bias"))
}
_CELL = re.compile(r"(?:([+-]?[0-9]{1,4}(?:\.[0-9]{1,6})?) ?(°?C|volts?|V|dBm|mA)|N/A|None|Not Available)(?: |$)", re.I)
_HEADING = re.compile(r"\b(?:temperature|voltage|power|current)\b", re.I)
_UNREAD = "Unrecognised or incomplete FastIron optical table."
_FLAGS = {"low-alarm": "alarm", "high-alarm": "alarm", "low-warn": "warning",
          "high-warn": "warning", "normal": "normal", "n/a": ""}
_MESSAGES = {
    rf"Optic is not present on port {_PORT}": "absent",
    rf"Port {_PORT} is copper and not capable of optical monitoring": "non-optical",
    rf"(?:Port )?{_PORT}(?: ?: | is | )Not Available": "unsupported",
    rf"Optical monitoring is not available (?:on|for) port {_PORT}": "unsupported",
    rf"Port {_PORT} is not capable of optical monitoring": "unsupported",
}


def models(reply: str) -> dict[str, str]:
    """The device-wide listing provides module type, not a manufacturer's part number."""
    found = {}
    for raw in complete_table(reply).splitlines():
        if match := _MEDIA.fullmatch(" ".join(raw.split())):
            port, value = match.groups()
            model = value if _TYPE.fullmatch(value) else ""
            if found.setdefault(port, model) != model:
                found[port] = ""
    return {port: value for port, value in found.items() if value}


def _flags(line):
    fields = line.lower().split()
    return fields if fields and all(field in _FLAGS for field in fields) else []


def _columns(line, keys, flags):
    """Verify the entire layout and its units before assigning a single value."""
    values = []
    offset = 0
    for key in keys:
        cell = _CELL.match(line, offset)
        if not cell:
            return None
        offset = cell.end()
        if cell[1] is None:
            values.append(None)
            continue
        unit = {"c": "°c", "volt": "v", "volts": "v"}.get(cell[2].lower(), cell[2].lower())
        if unit != UNITS[key].lower():
            return None
        values.append(float(cell[1]))
    if offset != len(line):
        return None

    # FastIron may omit trailing status cells under N/A readings. Never
    # shift a flag onto another metric when a status row is incomplete.
    if len(flags) != len(keys):
        if len(flags) < len(keys) and all(v is None for v in values[len(flags):]):
            flags = flags + ["n/a"] * (len(keys) - len(flags))
        else:
            flags = ["n/a"] * len(keys)
    return [(Metric(value, UNITS[key], indicator=_FLAGS[flag]), flag)
            for key, value, flag in zip(keys, values, flags)]


def _record(port, timestamp, model, columns, lane=""):
    readings = {}
    notes = []
    for key, (metric, flag) in columns.items():
        if metric.value is not None or metric.indicator in ("warning", "alarm"):
            readings[key] = metric
            if metric.indicator in ("alarm", "warning"):
                notes.append(f"{NAMES[key]} {flag}.")
    return Optic(port, COMMAND, timestamp, model=model, lane=lane, readings=readings,
                 status="present" if readings else "unknown", note=" ".join(notes))


def _rows(lines, index, port, timestamp, model, keys, values):
    flags = _flags(lines[index]) if index < len(lines) else []
    columns = _columns(values, keys, flags)
    index += bool(flags)
    summary = dict(zip(keys, columns)) if columns else {}
    channels = {}
    alerts = {}
    incomplete = not columns
    while index < len(lines) and lines[index].lower().partition(" ")[0] == "chan":
        key = _LANES.get(lines[index].lower())
        index += 1
        if not key or key in channels or index >= len(lines):
            incomplete = True
            break
        flags = _flags(lines[index + 1]) if index + 1 < len(lines) else []
        fields = _columns(lines[index], [key] * 4, flags)
        if not fields:
            incomplete = True
            break
        channels[key] = fields
        # The unnumbered row can repeat channel 1. It cannot establish
        # a separate signal path, nor supply a missing numbered reading.
        if key in summary:
            metric, flag = summary.pop(key)
            if metric.indicator in ("warning", "alarm"):
                alerts[key] = (metric.indicator, flag)
        index += 1 + bool(flags)
    if (index + 1 < len(lines) and lines[index + 1].lower().startswith("chan ")
            and not re.match(rf"^{_PORT} ", lines[index])):
        # An unreadable status line before a lane block must not turn a
        # multi-lane port into a single physical pair.
        incomplete = True
    if incomplete:
        return [Optic(port, COMMAND, timestamp, status="unknown", model=model, note=_UNREAD)], index
    module = _record(port, timestamp, model, summary)
    for key, (level, flag) in alerts.items():
        module.module_alerts[key] = level
        module.status = "present"
        module.note = (module.note + f" Module {NAMES[key]} {flag} (channel unspecified).").strip()
        if not any(metric.indicator == level for metric, _ in channels[key]):
            module.note += " Channel flags differ."
            module.partial = True
    records = [module]
    if channels:
        for i in range(4):
            lane = {key: fields[i] for key, fields in channels.items()}
            records.append(_record(port, timestamp, model, lane, str(i + 1)))
    return records, index


def parse(command: str, reply: str, timestamp: str) -> list[Optic]:
    if command != COMMAND:
        return []
    lines = [" ".join(raw.split()) for raw in complete_table(reply).splitlines()
             if raw.strip() and not re.fullmatch(r"[ +=-]+", raw.strip())]
    results, unread = {}, []
    keys, model = None, ""
    index = 0
    while index < len(lines):
        line = lines[index]
        index += 1
        if _TYPE.fullmatch(line):
            keys, model = None, line
            continue
        if line.lower() in _HEADERS:
            keys = _HEADERS[line.lower()]
            continue
        for pattern, status in _MESSAGES.items():
            if match := re.fullmatch(pattern, line, re.I):
                port = match[1]
                records = [Optic(port, command, timestamp, status=status)]
                break
        else:
            if not (match := re.fullmatch(rf"{_PORT} (.+)", line)):
                # A message can sit between two rows. Only another heading can
                # change what the columns mean.
                model = ""
                if _HEADING.search(line):
                    keys = None
                continue
            port = match[1]
            if not keys:
                unread.append(port)
                continue
            records, index = _rows(lines, index, port, timestamp, model, keys, match[2])
        model = ""
        if results.setdefault(port, records) != records:
            results[port] = [Optic(port, command, timestamp, status="unknown",
                                   note="Conflicting FastIron optical reports for this port.")]
    # With nothing else readable, the reply as a whole is reported as unrecognised.
    for port in unread if results else ():
        results.setdefault(port, [Optic(port, command, timestamp, status="unknown", note=_UNREAD)])
    return [record for records in results.values() for record in records]
