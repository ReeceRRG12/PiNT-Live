"""AOS-Switch DOM. One detail read covers the installed transceivers."""

import re
from collections import defaultdict

from pint_live.fibre import Metric, Optic, UNITS
from pint_live.parsers.common import paged


COMMAND = "show interfaces transceiver detail"
_PORT = r"((?:[1-9][0-9]?/)?[A-Z]?[1-9][0-9]{0,2})"
_PRESENT = re.compile(rf"Transceiver in {_PORT}:?", re.I)
_ABSENT = re.compile(rf"No transceiver found on interface {_PORT}\.?", re.I)
_NUMBER = r"[0-9]{1,5}(?:\.[0-9]{1,8})?"
_POWER = rf"(?:{_NUMBER} ?mW, ?)?([+-]?{_NUMBER}) ?dBm"
_VALUES = {
    "rx power": ("rx", _POWER),
    "tx power": ("tx", _POWER),
    "temperature": ("temperature", rf"([+-]?{_NUMBER}) ?°?C"),
    "voltage": ("voltage", rf"({_NUMBER}) ?V"),
    "tx bias": ("bias", rf"({_NUMBER}) ?mA"),
}
_MISSING = r"(?:n/a|--?|\?\?)"
_PAIR = rf"(?:{_NUMBER}, ?[+-]?{_NUMBER}|{_MISSING})"
_CHANNEL = re.compile(rf"([1-9][0-9]?) ({_NUMBER}|{_MISSING}) ({_PAIR}) ({_PAIR})", re.I)
_SCOPE = re.compile(r"channel #?([1-9][0-9]?) ?:?", re.I)
_ALARM = re.compile(r"(rx power|tx power|tx bias|temp|temperature|voltage) (high|low) (alarm|warning)")
_STAMP = re.compile(r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun) (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) "
                    r"[0-9]{1,2} [0-9]{2}:[0-9]{2}:[0-9]{2} [0-9]{4}")


class _Ambiguous(Exception):
    """Do not choose between conflicting module or channel records."""


def _sections(lines):
    section = "module"
    groups = defaultdict(list)
    for line in lines:
        key = line.lower().rstrip(":").strip()
        if key in ("status", "current alarms", "current errors", "recent alarms", "recent errors"):
            if key in groups:
                raise _Ambiguous
            section = key
        elif key.startswith("time stamp"):
            section = "end"
            stamp = line.partition(":")[2].strip()
            if _STAMP.fullmatch(stamp):
                groups["stamp"].append(stamp)
        elif (line.endswith(":") and section != "module"
              and key not in _VALUES and not _SCOPE.fullmatch(line)):
            section = "other"
        else:
            groups[section].append(line)
    return groups


def _values(lines):
    """Module temperature and voltage can accompany separate per-channel powers."""
    common, channels = {}, {}
    table = False
    for i, line in enumerate(lines):
        if line.lower() == "tx bias rx power tx power":
            if table or i + 1 == len(lines) or lines[i + 1].lower() != "channel# (ma) (mw/dbm) (mw/dbm)":
                raise _Ambiguous
            table = True
        elif line.lower().startswith("channel"):
            if not table or lines[i - 1].lower() != "tx bias rx power tx power":
                raise _Ambiguous
        elif table:
            if re.fullmatch(r"[- ]+", line):
                continue
            match = _CHANNEL.fullmatch(line)
            if not match or match[1] in channels:
                raise _Ambiguous
            lane, bias, rx, tx = match.groups()
            channels[lane] = {
                key: float(value.split(",")[-1])
                for key, value in (("bias", bias), ("rx", rx), ("tx", tx))
                if not re.fullmatch(_MISSING, value, re.I)
            }
        else:
            name, _, text = line.partition(":")
            if field := _VALUES.get(name.strip().lower()):
                key, pattern = field
                if key in common:
                    raise _Ambiguous
                match = re.fullmatch(pattern, text.strip(), re.I)
                common[key] = float(match[1]) if match else None
    if table and (not channels or common.keys() & {"tx", "rx", "bias"}):
        raise _Ambiguous
    return {key: value for key, value in common.items() if value is not None}, channels


def _alerts(groups, lane, readings, notes, multichannel, module_alerts):
    """A recent alarm may already have cleared. Only explicit current flags apply."""
    for section in ("current alarms", "current errors"):
        scope = ""
        for raw in groups[section]:
            text = raw.lower()
            if text.startswith("channel"):
                match = _SCOPE.fullmatch(text)
                scope = match[1] if match else None
                continue
            if scope != lane:
                continue
            if section == "current alarms" and (flag := _ALARM.fullmatch(text)):
                name = "temperature" if flag[1] == "temp" else flag[1]
                key = _VALUES[name][0]
                if multichannel and not lane and key not in ("temperature", "voltage"):
                    if module_alerts.get(key) != "alarm":
                        module_alerts[key] = flag[3]
                    notes.append(f"Current {text} (channel unspecified).")
                    continue
                metric = readings.setdefault(key, Metric(None, UNITS[key]))
                if metric.indicator != "alarm":
                    metric.indicator = flag[3]
                notes.append(f"Current {text}.")
            elif section == "current errors" and text in ("rx loss of signal", "tx fault"):
                notes.append(f"Current {text}.")


def _module(port, lines, timestamp):
    groups = _sections(lines)
    details = {}
    for line in groups["module"]:
        label, _, value = line.partition(":")
        key = label.lower().strip()
        if key in ("model", "type", "diagnostic support", "connector type"):
            if key in details:
                raise _Ambiguous
            details[key] = value.strip()
    model = details.get("model", "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9./_+-]{0,47}", model) or model.lower() in ("unknown", "n/a", "none"):
        model = ""
    support = details.get("diagnostic support", "").lower()
    kind = details.get("type", "").lower()
    copper = (support == "vct" or details.get("connector type", "").lower() in ("rj45", "rj-45")
              or re.fullmatch(r"(?:1000t-sfp|10gbe-cx4|(?:q?sfp\+)?dac[0-9]{0,2})", kind))
    if copper:
        return [Optic(port, COMMAND, timestamp, model=model, status="non-optical")]
    if support != "dom":
        status = "unsupported" if support in ("none", "not supported", "unsupported") else "unknown"
        return [Optic(port, COMMAND, timestamp, model=model, status=status)]

    common, channels = _values(groups["status"])
    results = []
    for lane, values in {"": common, **channels}.items():
        readings = {key: Metric(value, UNITS[key]) for key, value in values.items()}
        notes = []
        module_alerts = {}
        _alerts(groups, lane, readings, notes, bool(channels), module_alerts)
        if not lane and (groups["recent alarms"] or groups["recent errors"]):
            recent = [text.lower() for text in groups["recent alarms"] if _ALARM.fullmatch(text.lower())]
            if recent:
                notes.append("Recent history only (" + ", ".join(dict.fromkeys(recent)) + ").")
            else:
                notes.append("Recent history is separate from current alarms.")
        if channels and not lane and not readings and not notes:
            continue
        if len(groups["stamp"]) == 1:
            notes.append(f"Switch time {groups['stamp'][0]} (zone unknown).")
        results.append(Optic(port, COMMAND, timestamp, lane=lane, model=model, readings=readings,
                             status="present" if readings or module_alerts else "unknown",
                             module_alerts=module_alerts, note=" ".join(dict.fromkeys(notes))))
    return results


def parse(command: str, reply: str, timestamp: str) -> list[Optic]:
    """Use the physical heading, never the numerical interface index or wavelength."""
    if command != COMMAND or len(reply) > 1_000_000 or paged(reply):
        return []
    blocks = {}
    duplicates = set()
    block = None
    for raw in reply.splitlines():
        if len(raw) > 4096:
            return []
        line = " ".join(raw.split())
        if re.match(r"(?:no )?transceiver\b", line, re.I):
            block = None  # An invalid heading must also terminate the previous port.
            present = _PRESENT.fullmatch(line)
            if match := present or _ABSENT.fullmatch(line):
                port = match[1]
                key = port.lower()
                block = [] if present else None
                if key in blocks:
                    duplicates.add(key)
                else:
                    blocks[key] = (port, block)
        elif line and block is not None:
            block.append(line)

    result = []
    for key, (port, lines) in blocks.items():
        try:
            if key in duplicates or (lines and len(lines) > 512):
                raise _Ambiguous
            if lines is None:
                result.append(Optic(port, command, timestamp, status="absent"))
            else:
                result.extend(_module(port, lines, timestamp))
        except _Ambiguous:
            result.append(Optic(port, command, timestamp, status="unknown",
                                note="Ambiguous or incomplete ProCurve transceiver details."))
    return result
