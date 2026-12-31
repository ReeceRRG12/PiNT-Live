"""Excel workbook exporter using openpyxl."""

from collections import Counter
from pathlib import Path
import re

from openpyxl import Workbook
from openpyxl.cell.cell import Cell, ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from pint_live.arp    import ArpTable
from pint_live.counters import COUNTERS
from pint_live.fibre import NAMES
from pint_live.fibre_report import fibre_rows
from pint_live.port_history import readings
from pint_live.suspect import assess_ports
from pint_live.av.report import FAULT, OBS, UNKNOWN, analyse
from pint_live.models import MacEntry, ParsedSwitchData, Poll, UnpolledSwitch
from pint_live.output import pending_output
from pint_live.poe import PowerPool, headroom
from pint_live.port_rows import DISABLED, DOWN, UNKNOWN_LINK, UP, link_state


# ---------------------------------------------------------------------------
# Colour palette
# ---------------------------------------------------------------------------

COLOUR_UP        = "C6EFCE"   # green fill
COLOUR_DOWN      = "FFC7CE"   # red fill
COLOUR_DISABLED  = "D9D9D9"   # grey fill
COLOUR_HEADER    = "1F4E79"   # dark blue header
COLOUR_HEADER_FG = "FFFFFF"
COLOUR_WARNING    = "FFF2CC"

THIN = Side(style="thin", color="CCCCCC")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


# Excel's limit for one cell. openpyxl silently cuts longer text.
MAX_CELL_CHARS = 32_767


def _clean_text(value: str) -> str:
    """Remove control characters Excel cannot store in worksheet XML."""
    return ILLEGAL_CHARACTERS_RE.sub("", value)


def _set_literal_text(cell, value: str) -> None:
    """Keep device and imported text literal, including leading '=' values."""
    cell.value = _clean_text(value)
    cell.data_type = "s"


def _style(ws, **parts):
    """Prepare a style once. openpyxl is slow to look one up again for every cell."""
    cell = Cell(ws)
    for name, value in parts.items():
        setattr(cell, name, value)
    return cell._style


def _append_literal_row(ws, values, *styles) -> int:
    """Add a row, given one style for all of it or one for each value."""
    cells = []
    for index, value in enumerate(values):
        cell = Cell(ws, style_array=styles[index % len(styles)])
        if isinstance(value, str):
            _set_literal_text(cell, value)
        else:
            cell.value = value
        cells.append(cell)
    ws.append(cells)
    return cells[0].row


def _detail_sheet_name(wb: Workbook, name: str, suffix: str = "") -> str:
    """Allocate a valid, unique Excel title while retaining the sheet purpose."""
    base = re.sub(r"[\\/*?:\[\]]", "_", _clean_text(name)).strip(" '") or "Switch"
    existing = {title.casefold() for title in wb.sheetnames}
    counter = 1
    while True:
        tail = (f" ({counter})" if counter > 1 else "") + suffix
        candidate = (base[:31 - len(tail)] + tail).strip("'")
        if candidate.casefold() not in existing:
            return candidate
        counter += 1


def _header_style(cell, text: str) -> None:
    cell.value = text
    cell.font = Font(bold=True, color=COLOUR_HEADER_FG, size=10)
    cell.fill = PatternFill("solid", fgColor=COLOUR_HEADER)
    cell.alignment = Alignment(horizontal="center", vertical="center")
    cell.border = BORDER


def _link_fill(state: str) -> PatternFill:
    if state == UP:
        return PatternFill("solid", fgColor=COLOUR_UP)
    if state == DISABLED:
        return PatternFill("solid", fgColor=COLOUR_DISABLED)
    if state == DOWN:
        return PatternFill("solid", fgColor=COLOUR_DOWN)
    return PatternFill("solid", fgColor=COLOUR_WARNING)


def _set_col_widths(ws, widths: list[int]) -> None:
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w


def _add_summary_link(ws) -> None:
    """Add a consistent internal backlink in the top-left cell."""
    cell = ws["A1"]
    cell.value = "← Back to Summary"
    cell.hyperlink = "#'Summary'!A1"
    cell.style = "Hyperlink"
    cell.font = Font(color="0563C1", underline="single", bold=True, size=10)


def _add_sheet_link(cell, sheet_name: str | None) -> None:
    """Populate a Summary navigation cell when the target sheet exists."""
    if not sheet_name:
        cell.value = "—"
        return
    cell.value = "Open"
    escaped_name = sheet_name.replace("'", "''")
    cell.hyperlink = f"#'{escaped_name}'!A1"
    cell.style = "Hyperlink"


# ---------------------------------------------------------------------------
# Per-switch sheet
# ---------------------------------------------------------------------------

_INTF_HEADERS_BASE = ["Interface", "Link", "State", "Duplex", "Speed", "Untagged VLAN", "Tagged VLANs", "MAC (from table)", "Neighbour Protocol", "Neighbour Device", "Neighbour IP", "Remote Port", "Neighbour Platform", "Description", "MAC VLAN", "Voice VLAN"]
_INTF_WIDTHS_BASE  = [14,          10,     12,      10,       10,      20,              32,              22,                 18,                   28,                 18,             20,            34,                   30,            22,         22]
_INTF_HEADERS_ARP  = ["IP address", "Hostname"]
_INTF_WIDTHS_ARP   = [22,              26]


def _split_to_fit(*columns: list[str]) -> list[tuple[list[str], ...]]:
    """Split parallel lists at the same positions so each fits in one cell.

    MACs, IPs, hostnames, assignments and learned VLANs align by position,
    so they must break together. Return one group of slices per worksheet row.
    """
    groups = []
    start = 0
    lengths = [0] * len(columns)
    for index, values in enumerate(zip(*columns)):
        lengths = [length + len(value) + 2 for length, value in zip(lengths, values)]
        if index > start and max(lengths) > MAX_CELL_CHARS:
            groups.append(tuple(column[start:index] for column in columns))
            start = index
            lengths = [len(value) + 2 for value in values]
    groups.append(tuple(column[start:] for column in columns))
    return groups


def _write_interfaces_sheet(
    wb: Workbook,
    data: ParsedSwitchData,
    arp_table: ArpTable | None = None,
) -> str:
    tab_name = _detail_sheet_name(wb, data.hostname or data.host)
    ws = wb.create_sheet(title=tab_name)

    # Keep the assignment visible even when no address sources were imported.
    mac_idx = _INTF_HEADERS_BASE.index("MAC (from table)")
    address_headers = (_INTF_HEADERS_ARP if arp_table is not None else []) + ["IP assignment"]
    address_widths = (_INTF_WIDTHS_ARP if arp_table is not None else []) + [24]
    headers = _INTF_HEADERS_BASE[:mac_idx + 1] + address_headers + _INTF_HEADERS_BASE[mac_idx + 1:]
    widths = _INTF_WIDTHS_BASE[:mac_idx + 1] + address_widths + _INTF_WIDTHS_BASE[mac_idx + 1:]
    if data.power.requested:
        headers += ["PoE status", "PoE pool", "Draw W", "Allocated W", "Port limit W", "Source unit", "PoE notes"]
        widths += [20, 16, 12, 15, 15, 15, 60]
    num_cols = len(headers)

    # --- Summary backlink + title row ---
    _add_summary_link(ws)
    col_span = f"A2:{get_column_letter(num_cols)}2"
    ws.merge_cells(col_span)
    title_cell = ws["A2"]
    polled = data.polled_at.astimezone().strftime("%Y-%m-%d %H:%M") if data.polled_at else "Unknown"
    _set_literal_text(title_cell, f"{data.model or 'Unknown model'}  |  {data.hostname or data.host}  |  {data.host}  |  Polled: {polled}")
    title_cell.font = Font(bold=True, size=11, color=COLOUR_HEADER)
    title_cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[2].height = 22

    ws.append([])  # blank row

    # --- Headers ---
    ws.append(headers)
    for col, header in enumerate(headers, start=1):
        _header_style(ws.cell(row=4, column=col), header)
    ws.row_dimensions[4].height = 18

    # One MAC can be learned in several VLANs on the same port.
    port_macs: dict[str, list[MacEntry]] = {}
    for entry in data.mac_table:
        port_macs.setdefault(entry.port, []).append(entry)
    port_neighbors = {}
    for neighbor in data.neighbors:
        port_neighbors.setdefault(neighbor.local_port, []).append(neighbor)

    # --- Data rows ---
    styles = {}
    for intf in data.ports_and_lags:
        entries = port_macs.get(intf.port, [])
        macs_list = [entry.mac for entry in entries]
        mac_vlans = [entry.vlan for entry in entries]
        address_columns = [macs_list]
        if arp_table is not None:
            address_columns += [
                arp_table.resolve_ips(macs_list),
                arp_table.resolve_hostnames(macs_list),
                arp_table.resolve_assignments(macs_list),
            ]
        else:
            address_columns.append(["Unknown"] * len(macs_list))
        neighbors = port_neighbors.get(intf.port, [])
        link = link_state(intf.link)
        if link not in styles:
            styles[link] = _style(
                ws, fill=_link_fill(link), border=BORDER,
                alignment=Alignment(vertical="center"), font=Font(size=10),
            )

        # A busy uplink can hold more MACs than one cell allows. Continue on
        # further rows for the same port rather than losing the remainder.
        # Keep the new columns at the end so existing spreadsheet references still work.
        learned = _split_to_fit(*address_columns, mac_vlans)
        tagged = _split_to_fit(intf.tagged_vlans.split(", "))
        for index in range(max(len(learned), len(tagged))):
            *addresses, vlans = learned[index] if index < len(learned) else [[]] * len(learned[0])
            carried, = tagged[min(index, len(tagged) - 1)]
            _append_literal_row(ws, [
                intf.port,
                intf.link if intf.link.strip() else "Unknown",
                intf.state,
                intf.duplex,
                intf.speed,
                intf.untagged_vlan,
                ", ".join(carried),
                *(", ".join(values) for values in addresses),
                ", ".join(n.protocol for n in neighbors),
                ", ".join(n.device_id for n in neighbors),
                ", ".join(n.management_ip for n in neighbors),
                ", ".join(n.remote_port for n in neighbors),
                ", ".join(n.platform for n in neighbors),
                intf.description,
                ", ".join(vlans),
                intf.voice_vlan,
                *_power_columns(data, intf.port),
            ], styles[link])

    _set_col_widths(ws, widths)
    ws.freeze_panes = "A5"
    ws.auto_filter.ref = f"A4:{get_column_letter(num_cols)}{ws.max_row}"
    return ws.title


def _write_lags_sheet(wb: Workbook, data: ParsedSwitchData) -> str:
    """Write a dedicated LAG summary for a switch."""
    base_name = _detail_sheet_name(wb, data.hostname or data.host, " LAGs")
    ws = wb.create_sheet(title=base_name)
    _add_summary_link(ws)
    headers = [
        "LAG ID", "Name", "Mode", "Status", "Interface", "Trunk Type",
        "LACP Key", "Members", "Members Up", "Untagged VLAN", "Tagged VLANs",
    ]
    widths = [10, 28, 12, 12, 12, 16, 12, 42, 14, 22, 60]
    ws.append(headers)
    for col, header in enumerate(headers, start=1):
        _header_style(ws.cell(row=2, column=col), header)

    style = _style(
        ws, border=BORDER, alignment=Alignment(vertical="top", wrap_text=True), font=Font(size=10),
    )
    for lag in sorted(data.lags, key=lambda item: int(item.lag_id)):
        up_count = sum(state.lower() == "up" for state in lag.member_states.values())
        known_count = len(lag.member_states)
        member_health = f"{up_count}/{known_count}" if known_count and set(lag.member_states) >= set(lag.members) else "Unknown"
        for carried, in _split_to_fit(lag.tagged_vlans.split(", ")):
            _append_literal_row(ws, [
                lag.lag_id,
                lag.name,
                lag.mode,
                "Deployed" if lag.deployed else "Configured",
                lag.interface,
                lag.trunk_type,
                lag.lacp_key,
                ", ".join([*lag.members, *(f"{port} ({lag.member_states[port]})" for port in lag.outside)]),
                member_health,
                lag.untagged_vlan,
                ", ".join(carried),
            ], style)

    _set_col_widths(ws, widths)
    ws.freeze_panes = "A3"
    ws.auto_filter.ref = f"A2:{get_column_letter(len(headers))}{ws.max_row}"
    return ws.title


def _write_raw_outputs_sheet(wb: Workbook, data: ParsedSwitchData) -> str:
    """Write command output one line per row, avoiding Excel cell limits."""
    base_name = _detail_sheet_name(wb, data.hostname or data.host, " Raw")
    ws = wb.create_sheet(title=base_name)
    _add_summary_link(ws)
    ws.merge_cells("A2:C2")
    warning = ws["A2"]
    warning.value = (
        "SENSITIVE DATA — raw switch output may contain credentials, password "
        "hashes, SNMP communities, addresses, and configuration details."
    )
    warning.font = Font(bold=True, color="9C6500", size=10)
    warning.fill = PatternFill("solid", fgColor=COLOUR_WARNING)
    warning.alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[2].height = 34

    headers = ["Command", "Line", "Raw output"]
    ws.append([])
    ws.append(headers)
    for col, header in enumerate(headers, start=1):
        _header_style(ws.cell(row=4, column=col), header)

    label, code = (
        _style(ws, border=BORDER, alignment=Alignment(vertical="top"), font=Font(name=name, size=9))
        for name in ("Arial", "Courier New")
    )
    for command, output in data.raw_outputs.items():
        lines = output.splitlines() or [""]
        for line_number, line in enumerate(lines, start=1):
            _append_literal_row(ws, [command, line_number, line], label, label, code)

    _set_col_widths(ws, [26, 9, 120])
    ws.freeze_panes = "C5"
    ws.auto_filter.ref = f"A4:C{ws.max_row}"
    return ws.title


# ---------------------------------------------------------------------------
# Summary sheet
# ---------------------------------------------------------------------------

def _optional_notes(data: ParsedSwitchData):
    """Name each PoE or optic read that stopped. Their own sheets hold the detail."""
    for sheet, part in (("PoE", data.power), ("Fibre health", data.fibre)):
        if part.incomplete:
            failed = [s.outcome if s.command == sheet else f"{s.command} ({s.outcome})"
                      for s in part.samples if s.outcome != "Read"]
            yield f"{sheet}: {', '.join(failed) or 'some readings are missing'}"


def _write_summary_sheet(
    wb: Workbook,
    all_data: list[ParsedSwitchData],
    sheet_links: list[dict[str, str | None]],
    unpolled: list[UnpolledSwitch] = (),
) -> None:
    ws = wb["Summary"]

    headers = [
        "Switch", "Host", "Model", "Firmware", "Total Ports", "Up", "Down",
        "Disabled", "Main", "RAW", "LAG", "Collection notes",
    ]
    widths = [20, 18, 24, 16, 12, 8, 8, 10, 10, 10, 10, 50]

    ws.append(headers)
    for col, h in enumerate(headers, start=1):
        _header_style(ws.cell(row=1, column=col), h)
    ws.row_dimensions[1].height = 18

    style = _style(ws, border=BORDER, alignment=Alignment(vertical="center"), font=Font(size=10))
    for row_idx, (data, links) in enumerate(zip(all_data, sheet_links), start=2):
        ports = data.physical_ports
        counts = Counter(link_state(i.link) for i in ports)
        notes = [*data.problems, *_optional_notes(data)]
        if unknown := counts[UNKNOWN_LINK]:
            notes.append(f"Unknown link state on {unknown} {'port' if unknown == 1 else 'ports'}")
        _append_literal_row(ws, [
            data.hostname or data.host,
            data.host,
            data.model,
            data.firmware,
            len(ports),
            counts[UP],
            counts[DOWN],
            counts[DISABLED],
            "",
            "",
            "",
            f"Incomplete: {'; '.join(notes)}" if notes else "",
        ], style)
        _add_sheet_link(ws.cell(row=row_idx, column=9), links["main"])
        _add_sheet_link(ws.cell(row=row_idx, column=10), links["raw"])
        _add_sheet_link(ws.cell(row=row_idx, column=11), links["lag"])
    for switch in unpolled:
        _append_literal_row(ws, [switch.host, switch.host, *[""] * 9, f"Not polled: {switch.reason}"], style)

    _set_col_widths(ws, widths)
    ws.freeze_panes = "A2"


_AV_COLUMNS = {
    "IGMP": (
        "Switch", "Platform", "VLAN", "AV VLAN", "Configured snooping", "Observed snooping",
        "Configured querier", "Active querier", "Configured query interval", "Observed query interval",
        "Configured multicast router ports", "Observed multicast router ports",
        "Configured fast leave", "Observed fast leave", "Observed groups and ports",
    ),
    "QoS": (
        "Switch", "Platform", "Interface", "Port role", "Peer in poll", "Untagged VLAN",
        "Tagged / allowed VLANs", "Voice VLAN", "AV VLANs", "Configured DSCP trust", "Observed trust",
        "Configured classification / remarking", "Observed policy", "Configured DSCP / queue map",
        "Observed DSCP / queue map", "Configured scheduling", "Observed scheduling",
        "DSCP assessment", "Basis",
    ),
}


def _av_chunks(value, width):
    """Keep multiline memberships within Excel's row height as well as cell size."""
    span = width - 4
    limit = 15
    current, height = [], 0
    for line in (value or "Unknown").splitlines():
        rest = [line]
        while rest:
            piece, room = rest.pop(), span * limit
            if len(piece) > room:
                # Part of a port or VLAN number can read as another one, so end on a whole item.
                cut = piece.rfind(",", 0, room) + 1 or piece.rfind(" ", 0, room) + 1 or room
                piece, rest = piece[:cut], [piece[cut:].lstrip(" ")]
            lines = max(1, (len(piece) + span - 1) // span)
            if height + lines > limit:
                yield "\n".join(current), height
                current, height = [], 0
            current.append(piece)
            height += lines
    yield "\n".join(current), height


def _av_row(ws, values, style, widths):
    """Continue on another row with the same switch and VLAN or interface."""
    chunks = [list(_av_chunks(value, width)) for value, width in zip(values, widths)]
    for index in range(max(map(len, chunks))):
        cells = [parts[index] if index < len(parts) else parts[0] if col < 3 else ("", 0)
                 for col, parts in enumerate(chunks)]
        record, heights = zip(*cells)
        number = _append_literal_row(ws, record, style)
        ws.row_dimensions[number].height = 10 + 15 * max(heights)


def _in_watts(value):
    return value / 1000 if value is not None else None


def _power_columns(data, port_name):
    if not data.power.requested:
        return []
    port = data.power_ports.get(port_name)
    if not port:
        return ["Unknown", None, None, None, None, None, None]
    return [port.display_status, port.pool, _in_watts(port.draw),
            _in_watts(port.allocated), _in_watts(port.limit), port.unit, port.note]


def _write_diagnostic_sheets(wb, poll, baseline):
    """Additional sheets only when the user has added expectations, a baseline or samples."""
    switches = poll.switches
    has_counters = any(s.counter_runs for s in switches)
    if not (baseline or has_counters or any(s.expectations for s in switches)):
        return []

    def sheet(title, headers, widths):
        ws = wb.create_sheet(title)
        _add_summary_link(ws)
        _set_col_widths(ws, widths)
        for col, heading in enumerate(headers, 1):
            _header_style(ws.cell(2, col), heading)
        ws.row_dimensions[2].height = 22
        ws.freeze_panes = "C3"
        return ws

    ports = sheet("Suspect ports",
                  ["Switch", "Address", "Port", "Polled at", "Link assessment", "Baseline source",
                   "Expected", "Observed", "Evidence", "Next check"],
                  [22, 20, 18, 32, 21, 48, 28, 31, 48, 49])
    style = _style(ports, border=BORDER, font=Font(size=10), alignment=Alignment(wrap_text=True, vertical="center"))
    for item in assess_ports(poll, baseline):
        s = item.switch
        stamp = s.polled_at.astimezone().isoformat() if s.polled_at else None
        row = _append_literal_row(ports, [
            s.hostname, s.host, item.interface.port, stamp, item.state, item.source,
            item.expected, item.observed, item.evidence, item.next_check,
        ], style)
        ports.row_dimensions[row].height = 60
    ports.auto_filter.ref = f"A2:J{ports.max_row}"
    if not has_counters:
        return [ports.title]

    history = sheet("Port counters",
                    ["Switch", "Address", "Port", "Run", "Sampled at", "Command", "Status", "Comparison",
                     "Counter", "Unit", "Total", "Change", "Seconds", "Events/s", "Outcome"],
                    [22, 20, 18, 9, 36, 38, 16, 21, 23, 12, 24, 24, 15, 22, 55])
    history.merge_cells("C1:N1")
    history["C1"] = "Blank means unknown. Totals since the last clear are separate from changes within one run."
    history["C1"].font = Font(bold=True, color=COLOUR_HEADER)

    def exact(number):
        # Excel rounds long integers to 15 significant digits.
        return str(number) if number is not None and number >= 10**15 else number

    for switch in switches:
        for index, run in enumerate(switch.counter_runs, 1):
            for point in readings(run):
                sample = point.sample
                for key, label in COUNTERS.items():
                    row = _append_literal_row(history, [
                        switch.hostname, switch.host, sample.port, index, sample.timestamp, sample.command,
                        sample.status, point.comparison(key), label, sample.unit, exact(getattr(sample, key)),
                        exact(point.deltas.get(key)), point.seconds if key in point.deltas else None,
                        point.rate(key), run.outcome,
                    ], style)
                    history.row_dimensions[row].height = 34
    history.auto_filter.ref = f"A2:O{history.max_row}"
    return [ports.title, history.title]


def _write_fibre_sheet(wb, poll):
    ws = wb.create_sheet("Fibre health")
    _add_summary_link(ws)
    ws.merge_cells("C1:O1")
    ws["C1"] = "Blank readings are unknown. Limits use the reading unit. Only reciprocal physical ports are compared."
    ws["C1"].font = Font(bold=True, color=COLOUR_HEADER)
    headers = ["Switch", "Address", "Port", "Lane", "Evidence", "Model / type", "Sampled at", "Command",
               "Metric", "Value", "Unit", "Low alarm", "Low warning", "High warning", "High alarm",
               "Module flag", "Limit check", "Assessment at sample", "Peer", "Peer address", "Peer port",
               "Peer time", "Local Tx to peer Rx", "Peer Tx to local Rx", "Pairing", "Model command",
               "Model sampled at", "Notes"]
    _set_col_widths(ws, [20, 20, 17, 9, 22, 22, 32, 38, 16, 14, 10, 13, 15, 16, 14, 15, 20,
                         23, 21, 20, 16, 32, 39, 39, 44, 28, 32, 62])
    for col, heading in enumerate(headers, 1):
        _header_style(ws.cell(2, col), heading)
    ws.freeze_panes = "E3"
    style = _style(ws, border=BORDER, font=Font(size=10), alignment=Alignment(wrap_text=True, vertical="center"))
    for item in fibre_rows(poll):
        o, peer = item.optic, item.peer
        source = o or item.gap
        for key, metric in (o.readings.items() if o and o.readings else [("", None)]):
            check = None
            if metric:
                if not metric.comparable:
                    check = "Calibration differs"
                elif not metric.ordered:
                    check = "Inconsistent"
                else:
                    check = "Partial" if None in metric.limits else "Complete"
                    if all(limit is None for limit in metric.limits):
                        check = "No limits"
            row = _append_literal_row(ws, [
                item.switch.hostname, item.switch.host, o.port if o else "", o.lane if o else "",
                item.state, o.model if o else "", source.timestamp, source.command, NAMES.get(key, ""),
                metric.value if metric else None, metric.unit if metric else None,
                *(metric.limits if metric else [None] * 4), metric.indicator if metric else None, check,
                metric.assessment if metric else None, peer.switch.hostname if peer else "",
                peer.switch.host if peer else "", peer.port if peer else "", peer.optic.timestamp if peer else "",
                item.direction(), item.direction(True), item.pairing, o.model_command if o else "",
                o.model_time if o else "", o.note if o else item.gap.outcome,
            ], style)
            ws.row_dimensions[row].height = 48
    ws.auto_filter.ref = f"A2:AB{ws.max_row}"
    return ws.title


def _write_power_sheet(wb, switches):
    ws = wb.create_sheet("PoE")
    _add_summary_link(ws)
    ws.merge_cells("C1:K1")
    ws["C1"] = "One row per pool. Blank readings are unknown. Check port limits and spare sockets separately."
    ws["C1"].font = Font(bold=True, color=COLOUR_HEADER)
    ws.row_dimensions[1].height = 26
    headers = ("Switch", "Address", "Pool", "Budget W", "Draw W", "Allocated W", "Free W",
               "Headroom W", "Basis", "Denied on switch", "Failover W", "Used W", "Source unit",
               "Command, outcome and sample time", "Notes")
    _set_col_widths(ws, [24, 22, 15, 13, 12, 15, 12, 16, 29, 26, 14, 12, 14, 70, 52])
    for col, title in enumerate(headers, 1):
        _header_style(ws.cell(2, col), title)
    ws.row_dimensions[2].height = 22
    style = _style(ws, border=BORDER, font=Font(size=10), alignment=Alignment(wrap_text=True, vertical="center"))
    for switch in switches:
        power = switch.power
        for pool in power.pools or [PowerPool("Unknown", "")]:
            available, basis = headroom(pool)
            notes = [pool.note, *power.notes]
            if pool.used is not None:
                notes.append("Used has no explicit allocation or draw basis.")
            values = [
                switch.hostname or switch.host, switch.host, pool.name, _in_watts(pool.budget),
                _in_watts(pool.draw), _in_watts(pool.allocated), _in_watts(pool.free),
                _in_watts(available), basis, power.denied, _in_watts(pool.failover),
                _in_watts(pool.used), pool.unit, power.history or "No PoE reading",
                " ".join(filter(None, notes)),
            ]
            number = _append_literal_row(ws, values, style)
            ws.row_dimensions[number].height = min(400, 54 + 15 * (len(values[-1]) // 45 + len(power.denied) // 22))
    ws.freeze_panes = "D3"
    ws.auto_filter.ref = f"A2:O{ws.max_row}"


def _write_av_sheets(wb, poll):
    report = analyse(poll)
    for title, inventory in (("IGMP", report.igmp), ("QoS", report.qos)):
        ws = wb.create_sheet(title)
        headers = _AV_COLUMNS[title]
        widths = [32, 28, 16, 42, 54, 40, 48] + [max(24, len(h) + 5) for h in headers[7:]]
        _set_col_widths(ws, widths)
        ws.sheet_view.showGridLines = False
        ws.sheet_properties.tabColor = "117C77" if title == "IGMP" else "285994"
        _add_summary_link(ws)
        ws.merge_cells("C1:G1")
        _set_literal_text(ws["C1"], f"{title} findings   |   AV VLANs {', '.join(poll.av_vlans)}"
                          f"   |   Querier expected on {', '.join(poll.expect_querier) or 'none'}")
        ws["C1"].font = Font(size=12, bold=True, color=COLOUR_HEADER)
        ws.row_dimensions[1].height = 28

        def heading(row_number, names):
            for col, label in enumerate(names, 1):
                _header_style(ws.cell(row_number, col), label)
            ws.row_dimensions[row_number].height = 24

        def style(colour):
            return _style(ws, fill=PatternFill("solid", fgColor=colour),
                          alignment=Alignment(vertical="center", wrap_text=True),
                          border=BORDER, font=Font(size=10, color="172F49"))

        heading(2, ("Assessment", "Check", "VLAN", "Switches and ports", "Evidence", "Why it matters for AV", "Next check"))
        colours = {FAULT: style("FDE1D9"), UNKNOWN: style(COLOUR_WARNING), OBS: style("E3F4F1")}
        for finding in report.findings:
            if finding.sheet in (title, "Both"):
                _av_row(ws, finding.values, colours[finding.level], widths)
        if ws.max_row == 2:
            ws.merge_cells("A3:G3")
            _set_literal_text(ws["A3"], "No findings for this check. See the inventory for unknown values.")
        start = ws.max_row + 2
        heading(start, headers)
        link = ws["B1"]
        link.value, link.hyperlink, link.style = "Go to inventory", f"#'{title}'!A{start}", "Hyperlink"
        styles = [style("F0F5FA"), style("FFFFFF")]
        for index, record in enumerate(inventory):
            _av_row(ws, record, styles[index % 2], widths)
        ws.freeze_panes = "D2"
        ws.auto_filter.ref = f"A{start}:{get_column_letter(len(headers))}{ws.max_row}"


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def export(
    all_data: list[ParsedSwitchData] | Poll,
    output_path: Path,
    arp_table: ArpTable | None = None,
    include_raw_outputs: bool = False,
    port_baseline: Poll | None = None,
) -> Path:
    """Write all parsed switch data to an Excel workbook and return the path.

    Each switch tab lists the configured voice VLAN per port and the learned
    VLAN and IP assignment per MAC. Assignments default to Unknown. With
    `arp_table`, the IP address and Hostname columns use ARP and DHCP data.
    Pass a Poll to include its AV scope. Raw CLI sheets are only available
    for ordinary polls and only when explicitly requested."""
    poll = all_data if isinstance(all_data, Poll) else None
    if poll is not None:
        all_data = poll.switches
    has_av = bool(poll and poll.av_vlans)
    if include_raw_outputs and (has_av or any(data.av.vendor for data in all_data)):
        raise ValueError("AV reports cannot include raw CLI output.")
    wb = Workbook()
    # Reserve the navigation destination before allocating device sheet names.
    wb.active.title = "Summary"

    if has_av:
        _write_av_sheets(wb, poll)
    has_power = any(data.power.requested for data in all_data)
    if has_power:
        _write_power_sheet(wb, all_data)
    diagnostics = _write_diagnostic_sheets(wb, poll or Poll(all_data), port_baseline)
    if any(s.fibre.requested for s in all_data):
        diagnostics.append(_write_fibre_sheet(wb, poll or Poll(all_data)))
    sheet_links: list[dict[str, str | None]] = []
    for data in all_data:
        main_sheet = _write_interfaces_sheet(wb, data, arp_table=arp_table)
        lag_sheet = None
        raw_sheet = None
        if data.lags:
            lag_sheet = _write_lags_sheet(wb, data)
        if include_raw_outputs and data.raw_outputs:
            raw_sheet = _write_raw_outputs_sheet(wb, data)
        sheet_links.append({"main": main_sheet, "raw": raw_sheet, "lag": lag_sheet})

    _write_summary_sheet(wb, all_data, sheet_links, poll.unpolled if poll else ())
    for col, title in enumerate(diagnostics, (15 if has_av else 13) + int(has_power)):
        summary = wb["Summary"]
        _header_style(summary.cell(1, col), title)
        summary.column_dimensions[get_column_letter(col)].width = 21
        for row in range(2, len(all_data) + 2):
            _add_sheet_link(summary.cell(row, col), title)
    if has_power:
        col = 15 if has_av else 13
        summary = wb["Summary"]
        _header_style(summary.cell(1, col), "PoE")
        for row in range(2, len(all_data) + 2):
            _add_sheet_link(summary.cell(row, col), "PoE")
    if has_av:
        summary = wb["Summary"]
        for row, switch in enumerate(all_data, 2):
            if switch.av.gaps:
                notes = summary.cell(row, 12)
                message = "AV evidence incomplete. See findings."
                _set_literal_text(notes, " ".join(filter(None, (notes.value, message))))
                notes.alignment = Alignment(wrap_text=True, vertical="center")
                summary.row_dimensions[row].height = 36
                notes.fill = PatternFill("solid", fgColor=COLOUR_WARNING)
        for col, title in enumerate(("IGMP", "QoS"), 13):
            _header_style(summary.cell(1, col), title)
            for row in range(2, len(all_data) + 2):
                _add_sheet_link(summary.cell(row, col), title)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with pending_output(output_path) as stream:
        wb.save(stream)
    return output_path
