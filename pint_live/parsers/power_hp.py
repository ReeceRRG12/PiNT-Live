"""Read AOS-Switch PoE summaries and the two ProCurve brief port layouts."""

import re

from pint_live.poe import PowerData, PowerPool, PowerPort, mw

_SHOW = "show power-over-ethernet"
_TOTALS = {
    "total available power": "budget",
    "total used power": "used",
    "total power drawn": "draw",
    "total power reserved": "allocated",
    "total remaining power": "free",
    "total failover power": "failover",
    "total failover pwr avl": "failover",
}
_BRIEF = {"available": "budget", "used": "used", "remaining": "free"}
_SCOPE = re.compile(
    r"(?:(?:Status and Counters - )?System Power Status for )?"
    r"(Member|Module|Slot) ([0-9]{1,2}(?:/[A-Z])?|[A-Z])(?: Power)?:?", re.I)
_NUMBER = r"[0-9]{1,9}(?:\.[0-9]{1,6})?"
_UNIT = r"m?W(?:atts?)?"
_READING = re.compile(rf"({_NUMBER}) ?({_UNIT})(?: (?:\+/-|±) ?({_NUMBER}) ?({_UNIT}))?", re.I)
_CELL = rf"(?:{_NUMBER} ?{_UNIT}|-{{1,3}}|N/A)"
_NAME = r"(?P<port>(?:[0-9]{1,2}/)?[A-Z]?[0-9]{1,3})"
_STATUS = r"(?P<status>Delivering|Searching|Disabled|Other Fault|Fault|Power Denied|Denied)"
_LEGACY = re.compile(
    rf"{_NAME} ?\| ?(?P<enable>Yes|No) (?:low|high|critical) (?:usage|value|class|lldp) "
    rf"(?P<first>{_CELL}) (?P<draw>{_CELL}) (?:.{{1,32}}? )??{_STATUS} (?:[0-9]|-|n/a)", re.I)
# Some firmware adds "Pre-std Detect" as a last column.
_LEGACY_PRESTD = re.compile(_LEGACY.pattern + r" (?:on|off|-|n/a)", re.I)
_BT = re.compile(
    rf"[#*]{{0,2}}{_NAME}\*? (?P<enable>Yes|No) (?:low|high|critical) (?:on|off) "
    rf"(?:usage|value|class) (?:usage|value|class|lldp) (?P<first>{_CELL}) (?P<draw>{_CELL}) "
    rf"{_STATUS} [0-9-]\^? [0-9-]", re.I)

# A change of column order can silently exchange a limit, reservation and draw.
_HEADERS = {
    "poe | power power alloc alloc actual configured detection power "
    "port | enable priority by power power type status class": _LEGACY,
    "poe | power power alloc alloc actual configured detection power pre-std "
    "port | enable priority by power power type status class detect": _LEGACY_PRESTD,
    "poe pwr pwr pre-std alloc alloc pse pwr pd pwr poe port plc plc "
    "port enab priority detect cfg actual rsrvd draw status cls type": _BT,
}


def _reading(text):
    match = _READING.fullmatch(text)
    if not match:
        return None, "", ""
    unit = "mW" if match[2].lower().startswith("m") else "W"
    tolerance = f"±{match[3]} {match[4]}" if match[3] else ""
    return mw(match[1], unit), unit, tolerance


def _port(match, scope):
    # AOS-S 16.11, 2930 M/F Management and Configuration Guide pp. 102, 108.
    # Legacy Alloc Power is a maximum, even on ports still searching for a PD.
    legacy = match.re is not _BT
    first, unit, _ = _reading(match["first"])
    draw, draw_unit, _ = _reading(match["draw"])
    status = match["status"].title()
    denied = status in ("Denied", "Power Denied")
    notes = []
    if legacy and status == "Disabled" and match["enable"].lower() == "yes":
        denied = True
        notes.append("PoE enabled with detection disabled indicates insufficient module power.")
    if "^" in match[0] and not legacy:
        notes.append("Power demoted.")
    if "*" in match[0] and not legacy:
        notes.append("Power at risk if a supply fails.")
    if unit and draw_unit and unit != draw_unit:
        notes.append(f"Draw reported in {draw_unit}.")
    return PowerPort(match["port"], unit or draw_unit, status, pool=scope, draw=draw,
                     limit=first if legacy else None, allocated=None if legacy else first,
                     denied=denied, note=" ".join(notes))


def _match_pool(port, available, data):
    """A shared port table may follow several member or module summaries."""
    match = re.fullmatch(r"(?:(\d+)/)?([A-Z]?)\d+", port.name.upper())
    if not match:
        return
    member, module = match.groups()
    if not member and not module:
        return
    qualified = "/".join(filter(None, (member, module)))
    candidates = {f"Module {qualified}", f"Slot {qualified}"}
    if member:
        candidates.add(f"Member {member}")
    choices = candidates & available
    if len(choices) == 1:
        port.pool = choices.pop()
    elif port.pool != "Chassis" or available - {"Chassis"}:
        port.pool = ""
        data.gap("Some ProCurve ports could not be assigned to a unique power pool.")


def parse(data: PowerData, command: str, output: str) -> bool:
    """Prefer the detailed totals over a later brief snapshot of the same pool."""
    if command not in (_SHOW, _SHOW + " brief"):
        return False
    brief = command.endswith(" brief")
    labels = _BRIEF if brief else _TOTALS
    scope = "Chassis"
    pools, ports = {}, {}
    header = ""
    table = None
    incomplete = False
    for raw in output.splitlines():
        line = " ".join(raw.split())
        if not line:
            continue
        if match := _SCOPE.fullmatch(line):
            scope = f"{match[1].title()} {match[2].upper()}"
            header, table = "", None
            continue
        # A different scope may carry an unrelated budget. Never inherit
        # the preceding module when we cannot identify the new one.
        if re.match(r"^(?:.*system power status for )?(?:member|module|slot)\b", line, re.I):
            scope, table, incomplete = "", None, True
            continue
        if line.lower().startswith("chassis power-over-ethernet"):
            scope, table = "Chassis", None
            continue
        if not scope:
            continue
        if brief and line.lower().startswith("poe "):
            header, table = line.lower(), None
            continue
        if brief and line.lower().startswith("port "):
            table = _HEADERS.get(f"{header} {line.lower()}")
            continue
        if brief and re.match(r"[#*]{0,2}(?:[0-9]|[A-Za-z][0-9])", line):
            if not table or not (match := table.fullmatch(line)):
                incomplete = True
                continue
            port = _port(match, scope)
            key = port.name.casefold()
            if ports.setdefault(key, port) != port:
                ports[key] = None
            continue
        if line.partition(":")[0].strip().lower() not in labels:
            continue
        columns = re.split(r" (?=(?:Used|Remaining) ?:)", line, flags=re.I) if brief else [line]
        for column in columns:
            label, _, value = column.partition(":")
            field = labels.get(label.strip().lower())
            if field:
                reading = _reading(value.strip())
                if reading[0] is not None:
                    values = pools.setdefault(scope, {})
                    if values.setdefault(field, reading) != reading:
                        values[field] = None

    if incomplete:
        data.gap("Some ProCurve power columns or port readings could not be identified.")
    if None in ports.values():
        data.gap("Conflicting ProCurve port readings were withheld.")
    existing = {pool.name: pool for pool in data.pools}
    for name, readings in pools.items():
        if None in readings.values():
            data.gap(f"Conflicting {name} power readings were withheld.")
            continue
        values = {field: reading[0] for field, reading in readings.items()}
        failover = values.pop("failover", None)
        if not values:
            continue
        # Redundancy Power is held in reserve. Only an explicit positive
        # failover capacity for this same budget can support the scenario.
        if failover and failover <= values.get("budget", 0):
            values["failover"] = failover
        if name in existing:
            pool = existing[name]
            if any(getattr(pool, field) not in (None, value) for field, value in values.items()):
                data.gap(f"{name} power changed between readings. The detailed totals are shown.")
            elif brief:
                # Keep the original budget snapshot. A brief reading has its
                # own timestamp in the command history and cannot prove a reservation.
                for field in ("used", "free"):
                    if field in values and getattr(pool, field) is None:
                        setattr(pool, field, values[field])
                        _, unit, tolerance = readings[field]
                        source = f"{field.title()} from {command} ({unit}{' ' + tolerance if tolerance else ''})."
                        pool.note = f"{pool.note} {source}".strip()
            continue
        unit = next(iter(readings.values()))[1]
        notes = []
        for field, (_, source_unit, tolerance) in readings.items():
            if source_unit != unit:
                notes.append(f"{field.title()} reported in {source_unit}.")
            if tolerance:
                notes.append(f"{field.title()} {tolerance}.")
        data.pools.append(PowerPool(name, unit, **values, note=" ".join(notes)))
    available = {pool.name for pool in data.pools}
    for port in ports.values():
        if port:
            _match_pool(port, available, data)
            data.ports.append(port)
    if brief and len(data.pools) > 1 and any(pool.name == "Chassis" for pool in data.pools):
        data.notes.append("Chassis and module budgets overlap. Do not add them together.")
    return bool(pools or ports)
