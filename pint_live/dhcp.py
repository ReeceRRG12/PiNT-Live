"""Import tabular DHCP exports as MAC/IP/hostname and assignment evidence.

Supports CSV, TSV, DHCP console text exports and the active sheet of XLSX
workbooks. Native DHCP backups and PowerShell XML exports are not tabular files.
"""

from __future__ import annotations

import csv
import io
import ipaddress
import re
from pathlib import Path

from openpyxl import load_workbook

from pint_live.arp import ArpEntry, ArpTable, mac_cell_text, normalise_assignment


class DhcpLoadError(Exception):
    """Raised when a DHCP export cannot supply usable address mappings."""


_EXPORT_HINT = (
    "Use the DHCP console's Address Leases > Export List, which includes reservations, "
    "a PowerShell Export-Csv file, or an Excel table with IP and MAC/ClientId columns. "
    "Native DHCP backups, netsh exports and XML are not supported."
)
_HEADERS = {
    "ip": {"ip", "ipaddress", "clientipaddress", "address", "leasedaddress"},
    "mac": {"mac", "macaddress", "hardwareaddress", "hwaddress", "hwaddr",
            "uniqueid", "uniqueidentifier", "clienthardwareaddress"},
    "client_id": {"clientid", "clientidentifier"},
    "hostname": {"hostname", "host", "name", "device", "devicename", "clientname"},
    "assignment": {"ipassignment", "ipassignmenttype", "assignment", "assignmenttype"},
    "type": {"type", "leasetype", "addresstype", "bindingtype"},
    "state": {"addressstate", "state", "status", "leasestate", "leasestatus"},
    "reserved": {"reserved", "reservation", "isreserved", "isreservation"},
    "expiry": {"leaseexpiration", "leaseexpirytime", "leaseexpiry", "expires", "expiration"},
}
_INACTIVE_STATES = {"expired", "declined", "inactive", "free", "released", "disabled", "offered"}
_LEASE_STATES = {"active", "bound"}
_RESERVATION_STATES = {"activereservation", "inactivereservation", "reservationactive",
                       "reservationinactive", "reserved", "reservation"}


def _key(value) -> str:
    text = str(value).strip().lower()
    return re.sub(r"[^a-z0-9]", "", text) or ("?" if text else "")


def _value(row, columns: dict[str, int], name: str):
    index = columns.get(name)
    return None if index is None or index >= len(row) else row[index]


def _cell(row, columns: dict[str, int], name: str) -> str:
    value = _value(row, columns, name)
    return "" if value is None else str(value).strip()


def _mac(value, *, client_id: bool = False) -> str:
    """Accept MACs and Ethernet (01 + MAC) client IDs, never arbitrary DUIDs."""
    value = mac_cell_text(value)
    compact = re.sub(r"[:.\-\s]", "", value).lower()
    if client_id and len(compact) == 14 and compact.startswith("01"):
        compact = compact[2:]
    return compact if len(compact) == 12 else ""


def _assignment(row, columns: dict[str, int], default: str) -> tuple[str, bool, bool]:
    """Return assignment, whether to skip the row, and explicit uncertainty."""
    evidence: set[str] = set()
    uncertain = False
    explicit = _cell(row, columns, "assignment")
    if explicit:
        evidence.add(normalise_assignment(explicit))

    entry_type = _key(_cell(row, columns, "type"))
    # Windows DHCP Type means protocol support, not how the IP is assigned.
    if entry_type and entry_type not in {"dhcp", "bootp", "both", "dhcpbootp"}:
        # A generic 'static' DHCP binding is ambiguous across vendors. Only an
        # explicit IP assignment column may assert a manually configured IP.
        typed = normalise_assignment(entry_type)
        evidence.add(typed if typed != "Static" else "Unknown")

    state = _key(_cell(row, columns, "state"))
    if state in _RESERVATION_STATES:
        evidence.add("DHCP reserved")
    elif state and state not in _INACTIVE_STATES | _LEASE_STATES:
        uncertain = True

    expiry = _key(_cell(row, columns, "expiry"))
    if expiry in _RESERVATION_STATES:
        evidence.add("DHCP reserved")

    reserved = _key(_cell(row, columns, "reserved"))
    reserved_false = reserved in {"false", "no", "0", "n"}
    if reserved in {"true", "yes", "1", "y", "reserved", "reservation"}:
        evidence.add("DHCP reserved")
    elif reserved and not reserved_false:
        uncertain = True

    # A reservation can be inactive but remains an intentional MAC/IP binding.
    is_reservation = "DHCP reserved" in evidence or (
        not evidence and not reserved_false and default == "DHCP reserved"
    )
    inactive = state in _INACTIVE_STATES or expiry in _INACTIVE_STATES
    if inactive and not is_reservation:
        return "Unknown", True, False
    if reserved_false and ("DHCP reserved" in evidence or (not evidence and default == "DHCP reserved")):
        uncertain = True
    if "Static" in evidence and evidence & {"DHCP lease", "DHCP reserved"}:
        uncertain = True
    if uncertain or "Unknown" in evidence:
        return "Unknown", False, True
    if "DHCP reserved" in evidence:
        return "DHCP reserved", False, False
    if evidence:
        return next(iter(evidence)), False, False
    return default, False, False


def _table_from_rows(rows, path: Path, default: str) -> ArpTable:
    rows = iter(rows)
    header = next((row for row in rows if any(value not in (None, "") for value in row)), None)
    if header is None:
        raise DhcpLoadError(f"DHCP export is empty. {_EXPORT_HINT}")
    columns: dict[str, int] = {}
    for index, value in enumerate(header):
        key = _key(value)
        for kind, aliases in _HEADERS.items():
            if key in aliases and kind not in columns:
                columns[kind] = index
                break
    if "ip" not in columns or not ({"mac", "client_id"} & columns.keys()):
        raise DhcpLoadError(f"DHCP export must contain IP and MAC/ClientId columns. {_EXPORT_HINT}")

    entries = []
    for row in rows:
        if any(value not in (None, "") for value in row[len(header):]):
            raise DhcpLoadError("More values than headings. Check the separators and quotes in the export.")
        ip = _cell(row, columns, "ip")
        try:
            ip = str(ipaddress.ip_address(ip))
        except ValueError:
            continue
        # Unique ID in DHCP console exports can also contain the Ethernet prefix.
        mac = _mac(_value(row, columns, "mac"), client_id=True)
        if not mac:
            mac = _mac(_value(row, columns, "client_id"), client_id=True)
        if not mac:
            continue
        assignment, skip, uncertain = _assignment(row, columns, default)
        if not skip:
            entries.append(ArpEntry(ip, mac, _cell(row, columns, "hostname"), assignment, uncertain))
    if not entries:
        raise DhcpLoadError(
            "No usable DHCP mappings found. Check for valid IP addresses and MAC-based "
            "client IDs; expired, declined and other inactive ordinary leases are skipped."
        )
    return ArpTable(source_paths=[path], entries=entries)


def _text_rows(path: Path):
    data = path.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252")
    if any(ord(char) < 32 and char not in "\t\r\n" for char in text):
        raise DhcpLoadError(f"This file is not a tabular text export. {_EXPORT_HINT}")
    # Windows PowerShell may write a #TYPE preamble before the CSV header.
    lines = text.splitlines(keepends=True)
    while lines and (not lines[0].strip() or lines[0].lstrip().upper().startswith("#TYPE ")):
        lines.pop(0)
    text = "".join(lines)
    if not text.strip():
        raise DhcpLoadError(f"DHCP export is empty. {_EXPORT_HINT}")
    # A delimiter that occurs only inside a hostname must not override
    # an unambiguous header, including with CR-only record separators.
    header = lines[0].rstrip("\r\n")
    separators = "".join(s for s in ",;\t" if s in header)
    try:
        # Use the body to recognise quote style and spaces after separators.
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=separators if len(separators) == 1 else ",;\t")
    except csv.Error:
        try:
            dialect = csv.Sniffer().sniff(header, delimiters=",;\t")
        except csv.Error:
            raise DhcpLoadError(f"Could not recognise a comma, semicolon or tab-separated export. {_EXPORT_HINT}")
    return csv.reader(io.StringIO(text, newline=""), dialect=dialect, doublequote=True, strict=True)


def load_dhcp_file(path: Path, *, default_assignment: str = "DHCP lease") -> ArpTable:
    """Load one tabular export, using the selected export kind for untyped rows.

    Explicit unfamiliar or conflicting classifications remain Unknown. This is a
    snapshot import: expiry timestamps are retained neither as data nor as proof
    of current lease validity; explicit inactive lease states are filtered out.
    """
    path = Path(path)
    if default_assignment not in {"DHCP lease", "DHCP reserved"}:
        raise DhcpLoadError("Choose DHCP leases or DHCP reservations as the export kind.")
    workbook = None
    try:
        if path.suffix.lower() == ".xlsx":
            workbook = load_workbook(path, read_only=True, data_only=True)
            ws = workbook.active
            if ws is None:
                raise DhcpLoadError("Workbook has no active worksheet.")
            # As for ARP, the recorded range can omit leases or their assignment columns.
            ws.reset_dimensions()
            rows = ws.iter_rows(values_only=True)
        elif path.suffix.lower() in {".csv", ".tsv", ".txt"}:
            rows = _text_rows(path)
        else:
            raise DhcpLoadError(f"Unsupported DHCP file type. {_EXPORT_HINT}")
        return _table_from_rows(rows, path, default_assignment)
    except DhcpLoadError:
        raise
    except Exception as exc:
        raise DhcpLoadError(f"Could not read DHCP export: {exc}") from exc
    finally:
        if workbook is not None:
            workbook.close()


def load_dhcp_many(paths, *, default_assignment: str = "DHCP lease") -> tuple[ArpTable, list[tuple[Path, str]]]:
    """Merge successful imports and report errors without losing other files."""
    merged = ArpTable()
    errors = []
    for raw_path in paths:
        path = Path(raw_path)
        try:
            table = load_dhcp_file(path, default_assignment=default_assignment)
        except DhcpLoadError as exc:
            errors.append((path, str(exc)))
            continue
        merged.extend(table)
    return merged, errors
