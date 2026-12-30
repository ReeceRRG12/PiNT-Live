"""Normalised PoE evidence. Power values are integer milliwatts, never floats."""

import re
from dataclasses import dataclass, field
from datetime import datetime


def mw(value: str, unit: str) -> int | None:
    """Accept exact W and mW readings. Never round an unknown unit or sub-mW value."""
    match = re.fullmatch(r"([0-9]{1,9})(?:\.([0-9]{1,6}))?", value.strip())
    if not match:
        return None
    unit = unit.strip().lower()
    if unit not in ("w", "watt", "watts", "mw", "mwatt", "mwatts"):
        return None
    digits = 0 if unit.startswith("m") else 3
    fraction = (match[2] or "").rstrip("0")
    if len(fraction) > digits:
        return None
    return int(match[1] + fraction.ljust(digits, "0"))


def watts(value: int | None) -> str:
    """Include signs for shortfalls. Leave unknowns distinct from measured zeros."""
    if value is None:
        return "Unknown"
    return f"{value / 1000:.3f}".rstrip("0").rstrip(".") + " W"


def _check_numbers(*values) -> None:
    if any(v is not None and (type(v) is not int or not 0 <= v <= 10**12) for v in values):
        raise ValueError("Invalid PoE reading")


@dataclass
class PowerPool:
    name: str
    unit: str
    budget: int | None = None
    allocated: int | None = None
    draw: int | None = None
    free: int | None = None
    used: int | None = None
    failover: int | None = None
    note: str = ""
    planning_blocked: bool = False

    def __post_init__(self):
        _check_numbers(self.budget, self.allocated, self.draw, self.free, self.used, self.failover)


@dataclass
class PowerPort:
    name: str
    unit: str
    status: str
    pool: str = ""
    allocated: int | None = None
    draw: int | None = None
    limit: int | None = None
    denied: bool = False
    note: str = ""

    def __post_init__(self):
        _check_numbers(self.allocated, self.draw, self.limit)

    @property
    def display_status(self) -> str:
        if self.denied and self.status != "State changed":
            return "Power denied"
        return self.status


@dataclass
class PowerSample:
    command: str
    time: str
    outcome: str

    def __post_init__(self):
        if datetime.fromisoformat(self.time).tzinfo is None:
            raise ValueError("PoE readings need a time zone")


@dataclass
class PowerData:
    pools: list[PowerPool] = field(default_factory=list)
    ports: list[PowerPort] = field(default_factory=list)
    samples: list[PowerSample] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    partial: bool = False
    storage_unit: str = "mW"  # Pool and port units record the original switch display.

    def __post_init__(self):
        if self.storage_unit != "mW":
            raise ValueError("Unsupported PoE storage unit")
        # Older polls retained a FastIron module subtotal without its table headings.
        if any(sample.command == "show inline power" for sample in self.samples):
            for pool in self.pools:
                self.check_fastiron_balance(pool)

    def check_fastiron_balance(self, pool: PowerPool) -> None:
        if (pool.budget is not None and pool.allocated is not None and pool.free is not None
                and pool.budget - pool.allocated > pool.free):
            pool.planning_blocked = True
            self.gap(f"{pool.name} allocation leaves more than FastIron reports free. Check the power scope.")

    def gap(self, message: str) -> None:
        self.partial = True
        if message not in self.notes:
            self.notes.append(message)

    @property
    def requested(self) -> bool:
        return bool(self.samples or self.notes or self.pools or self.ports)

    @property
    def incomplete(self) -> bool:
        return self.requested and (self.partial or not self.pools or not self.ports
                                   or any(headroom(p)[0] is None for p in self.pools)
                                   or any(sample.outcome != "Read" for sample in self.samples))

    @property
    def denied(self) -> str:
        # Missing rows cannot prove that no ports were refused.
        return ", ".join(p.name for p in self.ports if p.denied) or (
            "None observed" if self.ports and not self.partial else "Unknown")

    @property
    def history(self) -> str:
        return "\n".join(f"{s.command} · {s.outcome} · {s.time}" for s in self.samples)


def headroom(pool: PowerPool, loss: bool = False) -> tuple[int | None, str]:
    """Use one reported pool. Draw is never a reservation or an extra deduction."""
    if pool.planning_blocked:
        return None, "Power readings conflict or the allocation scope is incomplete."
    if loss:
        if (not pool.failover or not pool.budget or pool.failover > pool.budget
                or pool.allocated is None):
            return None, "Supply loss needs explicit failover power and a known allocation."
        return pool.failover - pool.allocated, "Failover budget less allocation"
    if pool.budget is not None and pool.allocated is not None:
        return pool.budget - pool.allocated, "Budget less allocation"
    if pool.free is not None and (pool.budget is None or pool.free <= pool.budget):
        return pool.free, "Reported free power only"
    return None, "No reported free power or comparable budget and allocation."


def remaining(pool: PowerPool, count: int, each_mw: int, loss: bool = False) -> int | None:
    """Signed milliwatts remaining after additional reservations in one pool."""
    _check_numbers(count, each_mw)
    available, _ = headroom(pool, loss)
    return None if available is None else available - count * each_mw
