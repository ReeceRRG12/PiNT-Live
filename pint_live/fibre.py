"""Optical evidence. Keep signed values in the units printed by the switch."""

import math
from dataclasses import dataclass, field
from datetime import datetime

UNITS = {"tx": "dBm", "rx": "dBm", "temperature": "°C", "bias": "mA", "voltage": "V"}
NAMES = {"tx": "Tx", "rx": "Rx", "temperature": "Temperature", "bias": "Bias", "voltage": "Voltage"}
STATUS = {"absent": "No module", "non-optical": "Non-optical", "unsupported": "Unsupported",
          "stale": "Stale", "refused": "Access refused", "unknown": "Unknown"}


def _source(command: str, timestamp: str):
    if not command.strip() or datetime.fromisoformat(timestamp).tzinfo is None:
        raise ValueError("Optical readings need a source and time zone")


@dataclass
class Metric:
    value: float | int | None
    unit: str
    low_alarm: float | int | None = None
    low_warning: float | int | None = None
    high_warning: float | int | None = None
    high_alarm: float | int | None = None
    indicator: str = ""
    comparable: bool = True

    def __post_init__(self):
        for n in (self.value, *self.limits):
            if n is not None and (type(n) not in (int, float) or not -1e12 < n < 1e12 or not math.isfinite(n)):
                raise ValueError("Invalid optical reading")
        if self.indicator not in ("", "warning", "alarm", "normal"):
            raise ValueError("Invalid optical indicator")

    @property
    def limits(self):
        return self.low_alarm, self.low_warning, self.high_warning, self.high_alarm

    @property
    def ordered(self):
        limits = [n for n in self.limits if n is not None]
        return all(a < b for a, b in zip(limits, limits[1:]))

    @property
    def assessment(self) -> str:
        usable = self.comparable and self.ordered
        if self.indicator == "alarm":
            return "Alarm"
        value = self.value
        if value is not None and usable:
            for low, high, state in ((self.low_alarm, self.high_alarm, "Alarm"),
                                     (self.low_warning, self.high_warning, "Warning")):
                if (low is not None and value <= low) or (high is not None and value >= high):
                    return state
        if self.indicator == "warning":
            return "Warning"
        if value is None:
            return "Unknown"
        return "Within limits" if usable and None not in self.limits else "Measured"


@dataclass
class Optic:
    port: str
    command: str
    timestamp: str
    lane: str = ""
    model: str = ""
    status: str = "present"
    readings: dict[str, Metric] = field(default_factory=dict)
    note: str = ""
    model_command: str = ""
    model_time: str = ""
    partial: bool = False
    lane_uncertain: bool = False
    module_alerts: dict[str, str] = field(default_factory=dict)
    inline_model: bool = False

    def __post_init__(self):
        _source(self.command, self.timestamp)
        if self.model_command or self.model_time:
            _source(self.model_command, self.model_time)
        if not self.port.strip() or (self.status != "present" and self.status not in STATUS):
            raise ValueError("Invalid transceiver")
        if any(key not in UNITS or level not in ("alarm", "warning")
               for key, level in self.module_alerts.items()):
            raise ValueError("Invalid module alert")
        if any(UNITS.get(key) != m.unit for key, m in self.readings.items()):
            raise ValueError("Invalid optical metric or unit")


_MODELS = {"show optic": "show media", "show interfaces transceiver detail": "show inventory"}
_OUTCOMES = {
    "Read", "Read limit exceeded", "Empty reply", "Incomplete reply", "Access refused", "Unsupported",
    "Unrecognised reply", "Timed out", "Read failed", "Cancelled",
}
_SKIPPED = {"Unsupported", "Skipped after interrupted AV read", "Skipped after incomplete PoE read", "Cancelled"}


@dataclass
class FibreSample:
    command: str
    timestamp: str
    outcome: str

    def __post_init__(self):
        _source(self.command, self.timestamp)
        if self.command == "Fibre health":
            valid = self.outcome in _SKIPPED
        elif self.command in _MODELS:
            valid = self.outcome in _OUTCOMES
        else:
            valid = self.command in _MODELS.values() and self.outcome in _OUTCOMES | {"No matching model"}
        if not valid:
            raise ValueError("Invalid optical command or outcome")


@dataclass
class FibreData:
    optics: list[Optic] = field(default_factory=list)
    samples: list[FibreSample] = field(default_factory=list)

    def __post_init__(self):
        if len(self.optics) > 4096 or len(self.samples) > 2:
            raise ValueError("Too many optical samples")
        if self.samples:
            first = self.samples[0]
            if first.command not in _MODELS and first.command != "Fibre health":
                raise ValueError("Missing primary optical command")
            if len(self.samples) == 2 and (first.outcome != "Read" or
                                           _MODELS.get(first.command) != self.samples[1].command):
                raise ValueError("Unexpected optical follow-up")
        sources = {s.command: datetime.fromisoformat(s.timestamp) for s in self.samples if s.outcome == "Read"}
        for optic in self.optics:
            source = sources.get(optic.command)
            if optic.command not in _MODELS or source is None:
                raise ValueError("Missing optical source")
            # Older examples include an explicitly stale observation from before capture.
            stamp = datetime.fromisoformat(optic.timestamp)
            if stamp != source and not (optic.status == "stale" and stamp < source):
                raise ValueError("Optical sample time does not match its source")
            if optic.inline_model:
                if not optic.model or optic.model_command or optic.model_time:
                    raise ValueError("Conflicting inline model source")
            elif optic.model_command:
                if (not optic.model or optic.model_command != _MODELS[optic.command] or
                        sources.get(optic.model_command) != datetime.fromisoformat(optic.model_time)):
                    raise ValueError("Mismatched optical inventory")
            elif optic.model:
                # A missing attribution cannot establish which read supplied the model.
                optic.model = ""
                optic.partial = True
                optic.note = (optic.note + " Model source missing.").strip()

    @property
    def requested(self):
        return bool(self.samples or self.optics)

    @property
    def incomplete(self):
        return self.requested and (not self.optics or any(s.outcome != "Read" for s in self.samples)
                                   or any(o.partial or o.status in ("unknown", "refused", "stale") for o in self.optics))
