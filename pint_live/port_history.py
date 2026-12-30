"""Counter history belongs to one switch and one explicitly requested run at a time."""

from dataclasses import dataclass, field
from datetime import datetime

from pint_live.counters import COUNTERS, CounterSample, counter_command

MAX_RUNS = 12


@dataclass
class CounterRun:
    samples: list[CounterSample] = field(default_factory=list)
    outcome: str = ""

    def __post_init__(self):
        if len(self.samples) > 12:
            raise ValueError("Too many samples in a watch")
        ports = [sample.port for sample in self.samples]
        if len(set(ports)) > 4 or any(ports.count(port) > 3 for port in ports):
            raise ValueError("Invalid watch scope")
        for sample in self.samples:
            if sample.command not in {counter_command(driver, sample.port)
                                      for driver in ("ruckus_fastiron", "hp_procurve", "cisco_ios")}:
                raise ValueError("Counter source does not match the port")


@dataclass
class Reading:
    sample: CounterSample
    change: str
    seconds: float | None = None
    deltas: dict[str, int] = field(default_factory=dict)

    run_number: int = 1
    reset_across_gap: bool = False

    def comparison(self, key: str) -> str:
        if self.sample.status != "ok":
            return self.change
        if getattr(self.sample, key) is None:
            return "Unavailable"
        if self.reset_across_gap:
            return "Reset or wrap across a gap"
        if key in self.deltas:
            return "Increasing" if self.deltas[key] else "No increase"
        return "Totals only" if self.deltas else self.change

    def rate(self, key: str) -> float | None:
        if self.seconds and key in self.deltas:
            return self.deltas[key] / self.seconds
        return None


def _discontinuity(previous, current, seconds):
    """Use clear evidence even if busy counters already exceed the earlier totals."""
    old, new = previous.clear_age_seconds, current.clear_age_seconds
    if isinstance(new, int) and (new < seconds or old == "never" or (isinstance(old, int) and new < old)):
        return True
    if new == "never" and isinstance(old, int):
        return True
    return any(getattr(previous, key) is not None and getattr(current, key) is not None
               and getattr(current, key) < getattr(previous, key) for key in COUNTERS)


def compare_sample(previous: CounterSample | None, current: CounterSample) -> Reading:
    """A decrease in *any* shared counter could mean the whole set was cleared."""
    if current.status != "ok":
        return Reading(current, current.status.capitalize())
    if not any(getattr(current, key) is not None for key in COUNTERS):
        return Reading(current, "Unavailable")
    if previous is None:
        return Reading(current, "Totals only")
    if (previous.status != "ok" or previous.port != current.port or not current.command
            or previous.command != current.command or current.unit != previous.unit):
        return Reading(current, "Not comparable")
    then = datetime.fromisoformat(previous.timestamp)
    now = datetime.fromisoformat(current.timestamp)
    seconds = (now - then).total_seconds()
    if not 0 < seconds <= 30:
        return Reading(current, "Check times")
    if _discontinuity(previous, current, seconds):
        return Reading(current, "Reset or wrap")
    deltas = {}
    for key in COUNTERS:
        old, new = getattr(previous, key), getattr(current, key)
        if old is None or new is None:
            continue
        deltas[key] = new - old
    if not deltas:
        return Reading(current, "Not comparable")
    return Reading(current, "Increasing" if any(deltas.values()) else "No increase", seconds, deltas)


def readings(run: CounterRun, number: int = 1):
    """Never bridge missing values, a refusal, a different port or another watch."""
    points = []
    ports = {}
    for sample in run.samples:
        prior = ports.setdefault(sample.port, [])
        point = compare_sample(prior[-1].sample if prior else None, sample)
        point.run_number = number
        # At most three samples per port. If a field vanished in the middle,
        # a later decrease can invalidate either interval. Withhold both rates
        # unless an adjacent pair already locates the reset.
        if len(prior) == 2:
            first, middle = prior
            if _gap_reset(first.sample, middle, point):
                for affected in (middle, point):
                    affected.change = "Reset or wrap"
                    affected.reset_across_gap = True
                    affected.seconds = None
                    affected.deltas.clear()
        points.append(point)
        prior.append(point)
    yield from points


def _gap_reset(first, middle, last):
    if "Reset or wrap" in (middle.change, last.change):
        return False
    second, third = middle.sample, last.sample
    if any(s.status != "ok" or s.command != first.command or s.unit != first.unit for s in (first, second, third)):
        return False
    a, b, c = (datetime.fromisoformat(s.timestamp) for s in (first, second, third))
    seconds = (c - a).total_seconds()
    return a < b < c and seconds <= 30 and _discontinuity(first, third, seconds)


def latest_changes(history: list[Reading]) -> set[str]:
    """A quiet last interval cannot dismiss an earlier rise or reset in this watch."""
    return {point.change for point in history if point.run_number == history[-1].run_number}


def trend(history: list[Reading]) -> str:
    if not history:
        return "Unmeasured"
    changes = latest_changes(history)
    for status in ("Refused", "Error", "Unavailable", "Unsupported", "Reset or wrap", "Increasing"):
        if status in changes:
            return status
    return history[-1].change
