"""Excel workbook exporter using openpyxl."""

from collections import Counter
from pathlib import Path
import re

from openpyxl import Workbook
from openpyxl.cell.cell import Cell, ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from pint_live.arp    import ArpTable
from pint_live.models import MacEntry, ParsedSwitchData
from pint_live.port_rows import DISABLED, DOWN, UP, link_state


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


def _append_literal_row(ws, values, *styles) -> None:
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
    return PatternFill("solid", fgColor=COLOUR_DOWN)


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
    num_cols = len(headers)

    # --- Summary backlink + title row ---
    _add_summary_link(ws)
    col_span = f"A2:{get_column_letter(num_cols)}2"
    ws.merge_cells(col_span)
    title_cell = ws["A2"]
    polled = data.polled_at.strftime("%Y-%m-%d %H:%M") if data.polled_at else "Unknown"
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
        for *addresses, vlans in _split_to_fit(*address_columns, mac_vlans):
            _append_literal_row(ws, [
                intf.port,
                intf.link,
                intf.state,
                intf.duplex,
                intf.speed,
                intf.untagged_vlan,
                intf.tagged_vlans,
                *(", ".join(values) for values in addresses),
                ", ".join(n.protocol for n in neighbors),
                ", ".join(n.device_id for n in neighbors),
                ", ".join(n.management_ip for n in neighbors),
                ", ".join(n.remote_port for n in neighbors),
                ", ".join(n.platform for n in neighbors),
                intf.description,
                ", ".join(vlans),
                intf.voice_vlan,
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
        member_health = f"{up_count}/{known_count}" if known_count else "Unknown"
        _append_literal_row(ws, [
            lag.lag_id,
            lag.name,
            lag.mode,
            "Deployed" if lag.deployed else "Configured",
            lag.interface,
            lag.trunk_type,
            lag.lacp_key,
            ", ".join(lag.members),
            member_health,
            lag.untagged_vlan,
            lag.tagged_vlans,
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

def _write_summary_sheet(
    wb: Workbook,
    all_data: list[ParsedSwitchData],
    sheet_links: list[dict[str, str | None]],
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
        counts = Counter(link_state(i.link) for i in data.interfaces)
        _append_literal_row(ws, [
            data.hostname or data.host,
            data.host,
            data.model,
            data.firmware,
            len(data.interfaces),
            counts[UP],
            counts[DOWN],
            counts[DISABLED],
            "",
            "",
            "",
            f"Incomplete: {'; '.join(data.warnings)}" if data.warnings else "",
        ], style)
        _add_sheet_link(ws.cell(row=row_idx, column=9), links["main"])
        _add_sheet_link(ws.cell(row=row_idx, column=10), links["raw"])
        _add_sheet_link(ws.cell(row=row_idx, column=11), links["lag"])

    _set_col_widths(ws, widths)
    ws.freeze_panes = "A2"


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def export(
    all_data: list[ParsedSwitchData],
    output_path: Path,
    arp_table: ArpTable | None = None,
    include_raw_outputs: bool = False,
) -> Path:
    """Write all parsed switch data to an Excel workbook and return the path.

    Each switch tab lists the configured voice VLAN per port and the learned
    VLAN and IP assignment per MAC. Assignments default to Unknown. With
    `arp_table`, the IP address and Hostname columns use ARP and DHCP data.
    Raw CLI sheets are only written when explicitly requested."""
    wb = Workbook()
    # Reserve the navigation destination before allocating device sheet names.
    wb.active.title = "Summary"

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

    _write_summary_sheet(wb, all_data, sheet_links)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    return output_path
