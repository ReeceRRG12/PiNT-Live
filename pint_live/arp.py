"""ARP list support — load an IP/MAC/Hostname table from an Excel workbook
and resolve switch-port MACs to their IPs and hostnames.

Excel format expected:
  • First row contains headers
  • Columns named (ignoring case, spaces and punctuation): IP / IP Address,
    MAC / MAC Address / Hardware Addr, Hostname (optional)
  • Optional IP assignment / IP assignment type column supplies explicit evidence
  • Any extra columns are ignored
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from ipaddress import ip_address
from pathlib import Path

from openpyxl import load_workbook


# ── MAC normalization ──────────────────────────────────────────────────────

_HEX_RE = re.compile(r"[0-9a-fA-F]")


def normalise_mac(mac: str) -> str:
    """Reduce any MAC representation to bare lowercase hex (12 chars)
    so dotted, colon-, and dash-separated forms compare equal.
    Returns "" if the input doesn't contain exactly 12 hex digits."""
    if not mac:
        return ""
    hex_only = "".join(_HEX_RE.findall(mac)).lower()
    return hex_only if len(hex_only) == 12 else ""


def mac_cell_text(value) -> str:
    """Read a MAC from a worksheet cell.

    Excel stores one made only of digits as a number and drops its leading zeros.
    """
    if isinstance(value, (int, float)):
        if 1_000_000 <= value < 10**12 and value == int(value):
            return f"{int(value):012d}"
        return ""
    text = "" if value is None else str(value).strip()
    # Punctuation stripping must not turn a negative or fractional number
    # into an address. Dotted MACs have two separators, not a decimal point.
    if not re.fullmatch(r"[0-9a-fA-F:.\-\s]+", text) or text.startswith("-") or re.fullmatch(r"\d+\.\d+", text):
        return ""
    return text


# ── Header matching ────────────────────────────────────────────────────────

# Compared without spaces or punctuation. The longer names are what Cisco, Windows
# and Linux print above their own ARP tables.
_IP_HEADERS       = {"ip", "ipaddress", "address", "internetaddress"}
_MAC_HEADERS      = {"mac", "macaddress", "hardwareaddress", "hardwareaddr", "hwaddress", "hwaddr",
                     "physicaladdress"}
_HOSTNAME_HEADERS = {"hostname", "host", "name", "device", "devicename"}
_ASSIGNMENT_HEADERS = {"ipassignment", "ipassignmenttype"}


def normalise_assignment(value: str) -> str:
    """Normalise explicit IP assignment evidence, never ARP entry types."""
    key = re.sub(r"[^a-z0-9]", "", str(value).lower())
    return {
        "static": "Static",
        "dhcplease": "DHCP lease",
        "lease": "DHCP lease",
        "dynamic": "DHCP lease",
        "dhcpreserved": "DHCP reserved",
        "dhcpreservation": "DHCP reserved",
        "reserved": "DHCP reserved",
        "reservation": "DHCP reserved",
    }.get(key, "Unknown")


def _classify_header(value) -> str | None:
    if value is None:
        return None
    key = re.sub(r"[^a-z0-9]", "", str(value).lower())
    if key in _IP_HEADERS:
        return "ip"
    if key in _MAC_HEADERS:
        return "mac"
    if key in _HOSTNAME_HEADERS:
        return "hostname"
    if key in _ASSIGNMENT_HEADERS:
        return "assignment"
    return None


# ── ARP table model ────────────────────────────────────────────────────────

@dataclass
class ArpEntry:
    ip: str
    mac: str          # normalised (lowercase hex, no separators)
    hostname: str = ""
    ip_assignment: str = "Unknown"
    assignment_uncertain: bool = False


@dataclass
class ArpTable:
    source_paths: list[Path] = field(default_factory=list)
    entries: list[ArpEntry] = field(default_factory=list)
    _by_mac: dict[str, ArpEntry] = field(default_factory=dict, repr=False)

    observations: list[ArpEntry] = field(default_factory=list, init=False, repr=False, compare=False)
    _assignment_reset: set[str] = field(default_factory=set, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        self.observations = list(self.entries)
        self._by_mac = {}
        self._merge_entries(self.entries)
        self.source_paths = list(dict.fromkeys(self.source_paths))

    def __len__(self) -> int:
        return len(self.entries)

    @property
    def file_count(self) -> int:
        return len(self.source_paths)

    def extend(self, other: "ArpTable") -> None:
        """Merge another ArpTable into this one. Later entries overwrite
        earlier ones on MAC collision, but a blank hostname never overwrites
        a populated one. Assignment evidence is retained only for the same IP;
        a reservation takes precedence over an ordinary lease for that binding."""
        self.observations.extend(other.observations)
        self._merge_entries(other.entries, other._assignment_reset)
        self.source_paths = list(dict.fromkeys(self.source_paths + other.source_paths))

    def _merge_entries(self, entries: list[ArpEntry], changes=()) -> None:
        # A batch may change IP or explicitly supersede an earlier reservation.
        self._assignment_reset.update(changes)
        for entry in entries:
            mac = normalise_mac(entry.mac)
            if not mac:
                continue
            existing = self._by_mac.get(mac)
            hostname = entry.hostname or (existing.hostname if existing else "")
            assignment = normalise_assignment(entry.ip_assignment)
            uncertain = entry.assignment_uncertain
            if uncertain or assignment == "Static":
                self._assignment_reset.add(mac)
            if existing and existing.ip != entry.ip:
                self._assignment_reset.add(mac)
            elif existing and mac not in changes:
                if assignment == "Unknown" and not uncertain:
                    assignment = existing.ip_assignment
                    uncertain = existing.assignment_uncertain
                elif (assignment == "DHCP lease"
                      and existing.ip_assignment == "DHCP reserved"):
                    assignment = "DHCP reserved"
            # Copy values so merging never mutates a source table's entries.
            self._by_mac[mac] = ArpEntry(
                ip=entry.ip, mac=mac, hostname=hostname, ip_assignment=assignment,
                assignment_uncertain=uncertain,
            )
        self.entries = list(self._by_mac.values())

    def lookup(self, mac: str) -> ArpEntry | None:
        return self._by_mac.get(normalise_mac(mac))

    def resolve_ips(self, macs: list[str]) -> list[str]:
        """Return one IP per input MAC, in the same order. Unmatched MACs
        produce empty strings, which are kept so position is preserved."""
        out = []
        for m in macs:
            entry = self.lookup(m)
            out.append(entry.ip if entry else "")
        return out

    def resolve_hostnames(self, macs: list[str]) -> list[str]:
        out = []
        for m in macs:
            entry = self.lookup(m)
            out.append(entry.hostname if entry else "")
        return out

    def resolve_assignments(self, macs: list[str]) -> list[str]:
        """Return one assignment per MAC, including Unknown for unmatched MACs."""
        return [entry.ip_assignment if (entry := self.lookup(mac)) else "Unknown"
                for mac in macs]


# ── Loader ─────────────────────────────────────────────────────────────────

class ArpLoadError(Exception):
    """Raised when the Excel file can't be parsed as an ARP list."""


def load_arp_xlsx(path: Path) -> ArpTable:
    """Load an ARP list from an .xlsx workbook. Reads the active sheet.

    Detects which columns hold IP, MAC, and Hostname from the header row.
    Raises ArpLoadError if the required IP and MAC columns can't be found."""
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:
        raise ArpLoadError(f"Could not open workbook: {exc}") from exc

    try:
        ws = wb.active
        if ws is None:
            raise ArpLoadError("Workbook has no active worksheet.")
        # Some exports understate the used range. Stream all stored rows and columns.
        ws.reset_dimensions()
        rows = ws.iter_rows(values_only=True)
        header = next(rows, None)
        if header is None:
            raise ArpLoadError("Workbook is empty.")

        col_map: dict[str, int] = {}
        for idx, value in enumerate(header):
            kind = _classify_header(value)
            if kind and kind not in col_map:
                col_map[kind] = idx

        if "ip" not in col_map or "mac" not in col_map:
            raise ArpLoadError(
                "ARP file must have IP and MAC columns. "
                f"Found headers: {[h for h in header if h is not None]}"
            )

        ip_idx       = col_map["ip"]
        mac_idx      = col_map["mac"]
        hostname_idx = col_map.get("hostname")
        assignment_idx = col_map.get("assignment")

        entries: list[ArpEntry] = []
        for row in rows:
            if not row:
                continue
            try:
                ip = str(ip_address(_cell_str(row, ip_idx)))
            except ValueError:
                continue
            mac = normalise_mac(mac_cell_text(row[mac_idx]) if mac_idx < len(row) else "")
            if not ip or not mac:
                continue
            hostname = _cell_str(row, hostname_idx) if hostname_idx is not None else ""
            assignment_text = (_cell_str(row, assignment_idx)
                               if assignment_idx is not None else "")
            assignment = normalise_assignment(assignment_text)
            entries.append(ArpEntry(ip=ip, mac=mac, hostname=hostname,
                                    ip_assignment=assignment,
                                    assignment_uncertain=bool(assignment_text) and assignment == "Unknown"))

        return ArpTable(source_paths=[Path(path)], entries=entries)
    except ArpLoadError:
        raise
    except Exception as exc:
        # Read-only workbooks parse rows lazily; corruption can surface here,
        # after load_workbook succeeded. Keep failures isolated per file.
        raise ArpLoadError(f"Could not read workbook: {exc}") from exc
    finally:
        wb.close()


def load_arp_xlsx_many(paths) -> tuple[ArpTable, list[tuple[Path, str]]]:
    """Load and merge multiple ARP workbooks. Returns the merged ArpTable
    and a list of (path, error_message) for any files that failed to load.
    A single bad file does not stop the others from being loaded."""
    merged = ArpTable()
    errors: list[tuple[Path, str]] = []
    for raw_path in paths:
        path = Path(raw_path)
        try:
            table = load_arp_xlsx(path)
        except ArpLoadError as exc:
            errors.append((path, str(exc)))
            continue
        merged.extend(table)
    return merged, errors


def _cell_str(row, idx: int) -> str:
    if idx >= len(row):
        return ""
    value = row[idx]
    if value is None:
        return ""
    return str(value).strip()
