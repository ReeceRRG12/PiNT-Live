"""Read IOS and IOS XE PoE allocation and power-sensing summaries."""

import re

from pint_live.parsers.cisco_ios import _normalize_port
from pint_live.poe import PowerData, PowerPool, PowerPort, mw


# Catalyst 9300 IOS XE 17.14 command reference, tables 17 and 18.
# The older Catalyst 3560 reports its switch budget on a single line.
_CELL = r"([0-9]{1,9}(?:\.[0-9]{1,6})?|n/a|-{1,3})"
_STANDALONE = re.compile(
    rf"available: *{_CELL}\((w|watts)\) used: *{_CELL}\(\2\) remaining: *{_CELL}\(\2\)"
)
_INTERFACE = re.compile(r"(?:Fa|Gi|Te|Tw|Fi|Twe|Ap|Et|Fo|Hu)(?:[0-9]{1,2}/){1,3}[0-9]{1,3}", re.I)
_STATES = {"on", "off", "faulty", "power-deny", "power-denied", "errdisable", "err-disabled"}
_POLICE = {
    # IOS places Interface on either line of the two-line header.
    "interface admin oper admin oper cutoff oper state state police police power power",
    "admin oper admin oper cutoff oper interface state state police police power power",
}


def _pool_name(port: str, pools: set[str]) -> str:
    if pools == {"Switch"}:
        return "Switch"
    match = re.fullmatch(r"[A-Za-z]+([0-9]+)(?:/[0-9]+){2,3}", port)
    if match and (name := f"Member {match[1]}") in pools:
        return name
    return ""


def _port(fields: list[str], police: bool) -> PowerPort | None:
    if len(fields) < 4 or fields[1] not in {"auto", "static", "off", "never"} or fields[2] not in _STATES:
        return None
    name = _normalize_port(fields[0])
    if not _INTERFACE.fullmatch(name):
        return None
    status = fields[2]
    port = PowerPort(name, "W", status, denied=status in {"power-deny", "power-denied"})
    if police:
        if (len(fields) != 7 or fields[3] not in {"none", "log", "errdisable"}
                or fields[4] not in {"ok", "log", "errdisable", "overdrawn", "n/a"}):
            return None
        # Oper Power is the measured reading, even when policing is disabled.
        port.draw = mw(fields[6], "W")
    else:
        # A static port can reserve power when off. A denied request can
        # display a positive Power value even if the budget is exhausted.
        if status in {"on", "off"}:
            port.allocated = mw(fields[3], "W")
        if len(fields) >= 7 and re.fullmatch(r"n/a|[0-9]", fields[-2]):
            port.limit = mw(fields[-1], "W")
    if port.denied:
        port.note = "Check the port limit and the available PoE budget."
    return port


def _unique(records, data: PowerData):
    unique = {}
    conflicts = set()
    for record in records:
        key = record.name.casefold()
        if key in unique and unique[key] != record:
            conflicts.add(key)
        unique[key] = record
    if conflicts:
        data.gap("Conflicting Cisco PoE rows were omitted.")
    return {key: value for key, value in unique.items() if key not in conflicts}


def parse(data: PowerData, command: str, output: str) -> bool:
    """Keep the first budget snapshot and attach only unambiguous measurements."""
    if command not in {"show power inline", "show power inline police"}:
        return False
    police = command == "show power inline police"
    pools, ports, totals = [], [], []
    incomplete = False
    previous = table = ""
    for line in output.splitlines():
        fields = line.split()
        if not fields:
            continue
        fields[1:] = [cell.lower() for cell in fields[1:]]
        text = " ".join(fields).lower()
        heading = f"{previous} {text}"
        previous = text
        if match := _STANDALONE.fullmatch(text):
            pools.append(PowerPool("Switch", "W", budget=mw(match[1], "W"),
                                   allocated=mw(match[3], "W"), free=mw(match[4], "W")))
            table = ""
        elif heading == "module available used remaining (watts) (watts) (watts)":
            table = "pools"
        elif police and heading in _POLICE:
            table = "ports"
        elif not police and heading == "interface admin oper power device class max (watts)":
            table = "ports"
        elif text.startswith(("interface ", "module ", "admin ")):
            table = ""
        elif table == "pools" and fields[0].isdigit():
            if (len(fields) != 4 or not re.fullmatch("[1-9]", fields[0])
                    or not all(re.fullmatch(_CELL, cell) for cell in fields[1:])):
                incomplete = True
                continue
            pools.append(PowerPool(f"Member {fields[0]}", "W", budget=mw(fields[1], "W"),
                                   allocated=mw(fields[2], "W"), free=mw(fields[3], "W")))
        elif table == "ports":
            if police and text.startswith("totals:"):
                totals.append(mw(text[7:], "W"))
            elif port := _port(fields, police):
                ports.append(port)
            elif _INTERFACE.fullmatch(_normalize_port(fields[0])):
                incomplete = True

    if incomplete:
        data.gap("Some Cisco PoE rows could not be read.")

    budgets = _unique(pools, data)
    readings = _unique(ports, data)
    if not data.pools:
        data.pools.extend(budgets.values())
    existing = {pool.name.casefold(): pool for pool in data.pools}
    if budgets and existing != budgets:
        data.gap("Cisco PoE budgets differed between readings. The first budget is shown.")

    by_name = {port.name.casefold(): port for port in data.ports}
    changed = False
    pool_names = {pool.name for pool in data.pools}
    for key, port in readings.items():
        port.pool = _pool_name(port.name, pool_names)
        first = by_name.get(key)
        if first is None:
            data.ports.append(port)
        elif police and first.status == port.status:
            first.draw = port.draw
            first.pool = port.pool
        else:
            changed = True
            first.note = f"First read {first.status}. Second read {port.status}. Allocation is from the first read."
            first.status = "State changed"
            first.denied |= port.denied
    if changed:
        data.gap("PoE port state changed between Cisco readings. Affected draw is unknown.")

    # A police total spans the whole table. Never assign it to one member
    # of a stack, infer it from per-port rows or treat it as a reservation.
    if (len(totals) == 1 and len(pools) == 1 and existing == budgets
            and not changed and not data.partial and ports and all(port.pool for port in ports)):
        data.pools[0].draw = totals[0]
    elif totals and len(existing) > 1:
        data.notes.append("Cisco reported a combined draw across multiple power pools.")
    return bool(budgets or readings)
