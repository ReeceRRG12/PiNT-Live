"""Read FastIron 'show inline power' without treating draw as a reservation."""

import re
from collections import Counter

from pint_live.poe import PowerData, PowerPool, PowerPort, mw


_VALUE = r"([0-9]{1,9}(?:\.[0-9]{1,6})?|n/a|-{1,3})"
_UNIT = r"(m?W(?:atts?)?)"
_READING = re.compile(rf"{_VALUE}\s*{_UNIT}\.?", re.I)
_DYNAMIC = re.compile(rf"Total/Reserved/Unconsumed is {_VALUE}/{_VALUE}/{_VALUE}\s*{_UNIT}\.?", re.I)
_TABLE = re.compile(rf"Port Admin Oper -+\s*Power\s*\(\s*{_UNIT}\s*\)\s*-+", re.I)
_PORT = re.compile(
    rf"([0-9]{{1,3}}/[0-9]{{1,3}}/[0-9]{{1,4}}) (?:On|Off) (On|Off|Non-PD|Denied|Fault) "
    rf"{_VALUE} {_VALUE}(\*?)(?: |$)", re.I,
)
_TOTAL = re.compile(rf"(Grand Total|Total) {_VALUE} {_VALUE}\*?", re.I)


def _unit(text: str) -> str:
    return "mW" if text.lower().startswith("m") else "W"


def _capacity(line: str) -> PowerPool | None:
    if match := _DYNAMIC.fullmatch(line):
        total, reserved, unconsumed, unit = match.groups()
        # Under dynamic management only some ports have fixed reservations.
        # Unconsumed capacity is distinct from the static 'Current Free' field.
        unit = _unit(unit)
        note = f"Dynamic power. Reserved {reserved} {unit}. Unconsumed {unconsumed} {unit}."
        return PowerPool("Switch", unit, budget=mw(total, unit), note=note)
    total, _, free = line.lower().partition("current free is ")
    budget = _READING.fullmatch(total.removeprefix("total is ").strip()) if total.startswith("total is ") else None
    available = _READING.fullmatch(free)
    if not (budget or available):
        return None
    pool = PowerPool("Switch", _unit((budget or available)[2]))
    if budget:
        pool.budget = mw(*budget.groups())
    if available:
        pool.free = mw(*available.groups())
        if _unit(available[2]) != pool.unit:
            pool.note = f"Free power reported in {_unit(available[2])}."
    return pool


def _section(data: PowerData, lines: list[str], stacked: bool):
    pool = _capacity(lines[0])
    ports = []
    modules = set()
    totals, grand = [], []
    header = unit = ""
    incomplete = False
    tables = 0
    start = 0
    for line in lines[1:]:
        if module := re.match(r"([0-9]{1,3}/[0-9]{1,3})/", line):
            modules.add(module[1])
        if line.lower().startswith("port admin"):
            if tables and len(ports) == start:
                incomplete = True
            tables += 1
            start = len(ports)
            match = _TABLE.match(line)
            header = _unit(match[1]) if match else ""
            unit = ""
        elif line.lower().startswith("state state "):
            unit = header if re.match(r"State State Consumed Allocated\b", line, re.I) else ""
        elif unit and (match := _PORT.match(line)):
            port, state, draw, allocated, dynamic = match.groups()
            ports.append(PowerPort(
                port, unit, state, draw=mw(draw, unit), allocated=mw(allocated, unit),
                denied=state.lower() == "denied", note="Dynamic allocation." if dynamic else "",
            ))
        elif unit and (match := _TOTAL.fullmatch(line)):
            label, draw, allocated = match.groups()
            rows = grand if label.lower() == "grand total" else totals
            rows.append((mw(draw, unit), mw(allocated, unit), unit))
        elif re.match(r"(?:[0-9]+/|(?:Grand )?Total\b)", line, re.I):
            incomplete = True
            if line.lower().startswith("grand total"):
                grand.append((None, None, unit))
            elif line.lower().startswith("total"):
                totals.append((None, None, unit))
    if tables and len(ports) == start:
        incomplete = True
    if incomplete:
        data.gap("Some FastIron power rows or column headings could not be read.")

    members = {module.partition("/")[0] for module in modules}
    # A Total belongs to a module. Only a Grand Total covers multiple modules.
    # When capacities repeat, never apply a device-wide total to the last unit.
    device_total = bool(grand) and not stacked
    summary = grand if device_total else totals
    single_module = tables == 1 and len(modules) == 1 and not incomplete
    valid_aggregate = device_total and (not incomplete or grand[0][1] is not None)
    if len(summary) == 1 and (valid_aggregate or single_module):
        draw, allocated, unit = summary[0]
        if draw is not None or allocated is not None:
            pool = pool or PowerPool("Switch", unit)
            pool.draw, pool.allocated = draw, allocated
            if unit != pool.unit:
                pool.note = f"{pool.note} Totals reported in {unit}.".strip()
    elif summary or (tables and incomplete):
        if pool:
            pool.planning_blocked = True
        data.gap("FastIron allocation scope is incomplete or conflicting. Reported free power is shown only.")
    if pool and stacked:
        if len(members) == 1:
            pool.name = f"Member {members.pop()}"
        else:
            pool = None
            data.gap("The FastIron power capacity could not be matched to a stack member.")
    return pool, ports


def parse(data: PowerData, command: str, output: str) -> bool:
    """Return whether this reply supplied any unambiguous pool or port records."""
    if command != "show inline power":
        return False
    before = len(data.pools) + len(data.ports)
    sections = []
    for raw in output.splitlines():
        line = " ".join(raw.split())
        if line.lower().startswith("power capacity:"):
            sections.append([line.partition(":")[2].strip()])
        elif (sections and line.lower().startswith("current free is ") and len(sections[-1]) == 1
              and "current free" not in sections[-1][0].lower()):
            sections[-1][0] += f" {line}"
        elif sections:
            sections[-1].append(line)
        elif _TABLE.match(line):
            sections.append(["", line])

    results = [_section(data, lines, len(sections) > 1) for lines in sections]
    names = Counter(pool.name for pool, _ in results if pool)
    counts = Counter(port.name for _, ports in results for port in ports)
    if any(n > 1 for n in names.values()) or any(n > 1 for n in counts.values()):
        data.gap("Repeated FastIron pool or port readings were withheld.")
    for pool, ports in results:
        known = pool and names[pool.name] == 1
        if known:
            data.check_fastiron_balance(pool)
            data.pools.append(pool)
        for port in ports:
            if counts[port.name] == 1:
                if known:
                    port.pool = pool.name
                data.ports.append(port)
    return len(data.pools) + len(data.ports) > before
