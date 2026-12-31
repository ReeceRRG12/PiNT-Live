"""Everything the last poll found: totals, one searchable table and the selected port in full."""

from __future__ import annotations

import re
from collections import Counter

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QGridLayout, QSizePolicy, QStackedWidget, QWidget

from pint_live.arp import normalise_mac
from pint_live.av.report import FAULT, analyse
from pint_live.ui.av import AvFindings
from pint_live.ui.fibre import FibreHealth, port_fibre
from pint_live.ui.power import PowerPlan, port_power
from pint_live.models import LagEntry, ParsedSwitchData
from pint_live.port_rows import DISABLED, DOWN, UNKNOWN_LINK, UP, PortRow, link_state, port_rows
from pint_live.switch_map import Switch
from pint_live.ui import theme
from pint_live.ui.suspect_ports import SuspectPorts
from pint_live.ui.table import Cell, Column, Group, Table
from pint_live.ui.widgets import (
    MEDIUM, SEMIBOLD, Banner, Button, Card, Details, ElidedLabel, EmptyState, Label, MenuButton,
    Meter, SearchField, Segmented, column, facts, menu, row, rule, section,
)
from pint_live.ui.wording import count

EXPORT_SCOPE = (
    "Excel includes all collected switches and ports, even rows hidden by filters. "
    "Matching IP addresses and hostnames from ARP or DHCP imports are included. "
    "The workbook is unencrypted. Review it before sharing."
)

COLUMNS = [
    Column("Port", 92, 118, share=1),
    Column("Link", 100, 106),
    Column("Speed", 58, 74, drop=1),
    Column("Untagged VLAN", 118, 142, share=2),
    Column("Tagged VLANs", 108, 128, share=2, drop=2),
    Column("MAC address", 152, 180, share=1),
    Column("IP address", 146, 172, share=1, drop=3),
    Column("Hostname", 94, 132, share=2, drop=4),
    Column("Neighbour", 100, 156, share=2, drop=5),
    Column("Description", 96, 160, share=3, drop=6),
]
_ADDRESS_COLUMNS = {6, 7}
_ASSIGNED = {"DHCP lease": "Lease", "DHCP reserved": "Reserved", "Static": "Static"}
_ALL = "all"
_VLAN = re.compile(r"(\d+) \(([^()]*)\)")
_VLAN_ID = re.compile(r"\d+(?: \([^()]*\))?")


def switch_name(switch: ParsedSwitchData) -> str:
    return switch.hostname or switch.host


def lag_name(lag: LagEntry) -> str:
    return f"LAG {lag.lag_id}" + (f" {lag.name}" if lag.name else "")



# ── The table ──────────────────────────────────────────────────────────────

def link_cell(link: str) -> Cell:
    state = link_state(link)
    tone, dot = {
        UP: ("success", ""), DOWN: ("muted", "danger"),
        DISABLED: ("faint", "scroll"), UNKNOWN_LINK: ("muted", "warning"),
    }[state]
    return Cell(link.strip() or "Unknown", tone=tone, dot=dot, pill=True)


def _tagged(vlans: str) -> Cell:
    """One VLAN with its name, or for several the first few numbers and how many more."""
    parts = vlans.split(", ")
    if len(parts) == 1 or not all(_VLAN_ID.fullmatch(part) for part in parts):
        return _vlan(vlans)
    ids = [part.split(" ")[0] for part in parts]
    shown = len(ids)
    while shown > 1 and len(", ".join(ids[:shown])) > (14 if shown == len(ids) else 10):
        shown -= 1
    return Cell(", ".join(ids[:shown]), badge=f"+{len(ids) - shown}" if shown < len(ids) else "", every=ids)


def _vlan(text: str) -> Cell:
    named = _VLAN.fullmatch(text)
    return Cell(named[1], named[2]) if named else Cell(text)


def _more(items: list) -> str:
    return f"+{len(items) - 1}" if len(items) > 1 else ""


def port_cells(port: PortRow, query: str) -> list[Cell]:
    entry = port.entry
    macs = port.macs_for(query)
    devices = [port.device(mac) for mac in macs]
    device = devices[0] if devices else None
    neighbours = list(dict.fromkeys(item.device_id or item.management_ip for item in port.neighbours))
    ports = {item.remote_port for item in port.neighbours}
    remote = next(iter(ports)) if len(neighbours) == len(ports) == 1 else ""
    speed = "" if entry.speed in ("", "None") else entry.speed
    tags = _tagged(entry.tagged_vlans)
    voice_id = (entry.voice_vlan or "").partition(" ")[0]
    if voice_id.isdecimal() and not entry.tagged_vlans:
        tags = Cell(voice_id, "Voice")
    return [
        Cell(entry.port, _belongs(port), strong=True),
        link_cell(entry.link),
        Cell(speed, "Half" if entry.duplex.casefold().startswith("half") else ""),
        _vlan(entry.untagged_vlan),
        tags,
        Cell(macs[0] if macs else "", badge=_more(macs), mono=True, every=_several(macs)),
        Cell(device.ip if device else "", _ASSIGNED.get(device.ip_assignment, "") if device else "",
             every=_several([item.ip if item else "" for item in devices])),
        Cell(device.hostname if device else "", every=_several([item.hostname if item else "" for item in devices])),
        Cell(neighbours[0] if neighbours else "", remote, _more(neighbours), every=_several(neighbours)),
        Cell(entry.description, tone="muted"),
    ]


def _several(values: list[str]) -> list[str]:
    return values if len(values) > 1 and any(values) else []


def _belongs(port: PortRow) -> str:
    if port.lag is not None:
        return lag_name(port.lag)
    return f"LAG {port.member_of.lag_id}" if port.member_of is not None else ""


def faceplate(switch: ParsedSwitchData) -> list[list[str]]:
    """A colour for each port, in blocks that share a unit and module."""
    colours = {UP: "success", DOWN: "scroll", DISABLED: "border", UNKNOWN_LINK: "warning"}
    blocks: dict[str, list[str]] = {}
    for entry in switch.physical_ports:
        blocks.setdefault(re.sub(r"\d+$", "", entry.port), []).append(colours[link_state(entry.link)])
    return list(blocks.values())


# ── Parts of the page ──────────────────────────────────────────────────────

class Stat(Card):
    """A total, with a note beside it and for some a bar showing its make-up."""

    def __init__(self, name: str, *, meter: bool = False):
        self.number = Label("0", 26, SEMIBOLD)
        self.note = Label(size=12, tone="muted")
        self.note.setContentsMargins(0, 0, 0, 4)        # onto the number's baseline
        self.meter = Meter() if meter else None
        line = row(self.number, self.note, spacing=9)
        line.setAlignment(self.note, Qt.AlignBottom)
        if meter:
            line.addSpacing(4)
            line.addWidget(self.meter, 1)
        else:
            line.addStretch(1)
        super().__init__(column(Label(name, 12, MEDIUM, "muted"), line, spacing=1, margins=(14, 11, 14, 9)))


def port_details(port: PortRow, query: str, most: int = 200) -> list:
    """The selected port with nothing shortened."""
    entry = port.entry
    parts = [facts([
        ("Link", entry.link.strip() or "Unknown"), ("State", entry.state if entry.state != "None" else ""),
        ("Speed", " ".join(part for part in (entry.speed, entry.duplex) if part and part != "None")),
        ("Description", entry.description),
    ])]
    if power := port_power(port):
        parts.append(section("Power over Ethernet", facts(power)))
    if fibre := port_fibre(port):
        parts.append(section("Fibre health", facts(fibre)))
    lag = port.lag or port.member_of
    if lag is not None:
        members = [f"{name} ({lag.member_states[name]})" if name in lag.member_states else name
                   for name in [*lag.members, *lag.outside]]
        parts.append(section(lag_name(lag), facts([("Type", lag.mode), ("Members", ", ".join(members))])))
    vlans = [("Untagged", entry.untagged_vlan), ("Tagged", entry.tagged_vlans.replace(", ", "\n"))]
    if entry.voice_vlan:
        vlans.append(("Voice", entry.voice_vlan))
    if any(value for _, value in vlans):
        parts.append(section("VLANs", facts(vlans)))
    for neighbour in port.neighbours:
        parts.append(section(f"Neighbour, from {neighbour.protocol}", facts([
            ("Device", neighbour.device_id), ("Advertised IP", neighbour.management_ip),
            ("Its port", neighbour.remote_port), ("Platform", neighbour.platform),
            ("Role", neighbour.capabilities), ("Port source", neighbour.port_source),
            ("Port ID", neighbour.port_id), ("Port description", neighbour.port_description),
            ("Evidence", neighbour.evidence_note),
            ("LLDP-MED", "Advertised by neighbour" if neighbour.med_advertisement else ""),
            ("Device type", neighbour.med_device), ("Policy", neighbour.med_policy),
            ("Power", neighbour.med_power),
        ])))
    if port.macs:
        devices = column(spacing=10)
        for mac in port.macs_for(query)[:most]:
            vlans = port.devices[mac]
            line = row(Label(mac, 12, mono=True, selectable=True), None, spacing=8)
            if len(vlans) == 1:
                line.addWidget(Label(f"VLAN {vlans[0]}", 12, tone="muted"))
            devices.addLayout(line)
            if len(vlans) > 1:          # a router or another switch can be in many
                devices.addSpacing(-7)
                devices.addWidget(Label(f"VLANs {', '.join(vlans)}", 12, tone="muted", wrap=True, selectable=True))
            device = port.device(mac)
            if device is not None:
                devices.addSpacing(-7)
                devices.addWidget(Label(
                    "  ·  ".join(part for part in (device.ip, device.hostname, device.ip_assignment) if part),
                    12, tone="muted", wrap=True, selectable=True))
        if len(port.devices) > most:
            devices.addWidget(Label(f"and {len(port.devices) - most:,} more, all in the Excel export", 12, tone="muted"))
        parts.append(section(count(len(port.devices), "MAC address", "MAC addresses"), devices))
    return parts


class ResultsPage(QWidget):
    """Shows a Workspace's results. The window does the opening, saving and exporting."""

    def __init__(self, space, *, open_poll, save_poll, compare, export, addresses, retry, show_switches):
        super().__init__()
        self.setObjectName("page")
        self._space = space
        self._rows: list[tuple[ParsedSwitchData, list[PortRow]]] = []
        self._query = ""

        self.title = Label("Results", 22, SEMIBOLD)
        self.subtitle = ElidedLabel(tone="muted")
        self.open_button = Button("Open", "open", on_click=open_poll, tip_text="Open a saved poll")
        self.save_button = Button("Save", "save", on_click=save_poll, tip_text="Save this poll to open or compare later")
        self.compare_button = Button("Compare", "compare", on_click=compare, tip_text="Compare with a saved poll")
        exports = menu(self)
        exports.setToolTipsVisible(True)
        ordinary = exports.addAction("Excel workbook (all rows)…", lambda: export(False))
        ordinary.setToolTip(EXPORT_SCOPE)
        self.raw_action = exports.addAction("Excel workbook with raw CLI output…", lambda: export(True))
        self.raw_action.setToolTip(EXPORT_SCOPE + " Raw CLI output may also contain secrets.")
        self.export_button = MenuButton("Export", "export", "primary", exports)
        self.export_button.set_tip(EXPORT_SCOPE)
        self.export_button.setAccessibleDescription(EXPORT_SCOPE)
        header = row(
            column(self.title, self.subtitle, spacing=2), self.open_button, self.save_button,
            self.compare_button, self.export_button,
        )
        header.setStretch(0, 1)

        self.banner = Banner()
        self.show_button = self.banner.add(Button("Show", on_click=show_switches))
        self.retry_button = self.banner.add(Button("Retry", on_click=retry))
        dismiss = self.banner.add(Button(icon="close", kind="icon", on_click=self.banner.hide, tip_text="Dismiss", icon_size=15))
        dismiss.setFixedWidth(32)

        self.stats = {
            "switches": Stat("Switches"), "ports": Stat("Ports"),
            "up": Stat("Links up", meter=True), "macs": Stat("MAC addresses"),
        }
        self._stat_row = QWidget()
        self._stat_row.setLayout(row(*self.stats.values(), spacing=12))

        self.search = SearchField("Search ports, MACs, IPs, VLANs, neighbours or descriptions", "Search results")
        self.search.setMinimumWidth(180)
        self.search.searched.connect(self._search)
        self.filter = Segmented([
            (_ALL, "All"), (UP, "Up"), (DOWN, "Down"), (DISABLED, "Disabled"), (UNKNOWN_LINK, "Unknown"),
        ], _ALL, "Link state")
        self.filter.changed.connect(lambda _: self._fill())
        self.addresses_button = Button("Address data", "addresses", on_click=addresses, tip_text="Match MACs to IPs and hostnames from ARP or DHCP exports")
        self.fold_button = Button(icon="collapse", kind="icon", on_click=self._fold, tip_text="Collapse all switches")
        self.fold_button.setFixedWidth(32)
        self.find_button = Button("Find a device", on_click=self._find_device)
        self.find_button.setAccessibleName("Find a device")
        self._tools = QWidget()
        self._controls = (self.search, self.filter, self.find_button, self.addresses_button, self.fold_button)
        grid = QGridLayout(self._tools)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        for index, control in enumerate(self._controls):
            grid.addWidget(control, 0, index)
        grid.setColumnStretch(0, 1)
        self._wrapped = False
        self._tools.installEventFilter(self)
        self.search.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        self.table = Table(COLUMNS, lambda port: port_cells(port, self._query), "Ports")
        self.table.same = lambda port: (id(port.switch), port.entry.port)
        self.table.dimmed = lambda port: port.state != UP
        self.table.picked.connect(self._inspect)
        self.table.folded.connect(self._show_fold)
        self.details = Details(self.table.clearSelection)
        self._nothing = EmptyState("search", "No matching ports", "Try a different search, or show every link state.",
                                   Button("Clear search and filter", on_click=self.clear_filters))
        self._stack = QStackedWidget()
        self._stack.addWidget(self.table)
        self._stack.addWidget(self._nothing)
        self._shown = ElidedLabel(size=12, tone="muted")
        self.av_button = Button("AV findings", on_click=self._show_av)
        self.power_button = Button("PoE headroom", on_click=self._show_power)
        self.suspect_button = Button("Suspect ports", on_click=self._show_suspects)
        self.fibre_button = Button("Fibre health", on_click=self._show_fibre)
        self.fibre_button.setAccessibleName("Fibre health")
        footer = row(self._shown, self.suspect_button, self.fibre_button, self.power_button, self.av_button,
                     margins=(14, 7, 14, 8))
        footer.setStretch(0, 1)
        frame = Card(column(self._stack, rule(), footer, spacing=0, margins=(1, 1, 1, 0)))
        body = row(frame, self.details, spacing=12)

        self._full = QWidget()
        self._full.setLayout(column(self._stat_row, self._tools, body, spacing=14))
        self._full.layout().setStretch(2, 1)
        self._empty = EmptyState(
            "results", "No results yet",
            "Poll your switches and their ports, VLANs, MAC addresses and neighbours appear here. "
            "You can also open a poll you saved earlier.",
            Button("Go to switches", "switches", "primary", show_switches), Button("Open a saved poll…", "open", on_click=open_poll),
        )
        self._waiting = EmptyState(
            "results", "Polling your switches",
            "Results appear here when the poll finishes. If you stop it, the switches already read are kept.",
            Button("Watch progress", "switches", on_click=show_switches),
        )
        layout = column(
            header, self.banner, self._full, self._empty, self._waiting, spacing=16, margins=theme.PAGE)
        for place in (2, 3, 4):
            layout.setStretch(place, 1)
        self.setLayout(layout)
        self.show_results()

    # ── What the window calls ──────────────────────────────────────────────

    @property
    def main(self) -> QWidget:
        return self.table

    def show_results(self, *, polling: bool = False) -> None:
        """Rebuild everything after a poll, an opened file or new address data."""
        space = self._space
        switches = space.results
        self._rows = [(switch, port_rows(switch, space.addresses)) for switch in switches]
        ports = [entry for switch in switches for entry in switch.physical_ports]
        states = Counter(link_state(entry.link) for entry in ports)
        up, unknown = states[UP], states[UNKNOWN_LINK]
        self.stats["switches"].number.setText(f"{len(switches):,}")
        incomplete = sum(bool(switch.problems or switch.av.gaps or switch.power.incomplete or switch.fibre.incomplete)
                         for switch in switches)
        self.stats["switches"].note.setText(f"{incomplete} incomplete" if incomplete else "")
        self.stats["switches"].note.set_tone("warning")
        self.stats["ports"].number.setText(f"{len(ports):,}")
        lags = sum(len(switch.lags) + len(switch.interfaces) - len(switch.physical_ports) for switch in switches)
        self.stats["ports"].note.setText(f"and {count(lags, 'LAG')}" if lags else "")
        self.stats["up"].number.setText(f"{up:,}")
        percent = f"{up / len(ports):.0%}" if ports else ""
        self.stats["up"].note.setText(f"{unknown:,} unknown" if unknown else percent)
        self.stats["up"].meter.set_parts((up, "success"), (states[DOWN], "scroll"),
                                         (states[DISABLED], "border"), (unknown, "warning"))
        # Every uplink lists the devices behind it again, so count each address once.
        macs = {entry.mac for switch in switches for entry in switch.mac_table}
        self.stats["macs"].number.setText(f"{len({normalise_mac(mac) or mac for mac in macs}):,}")
        vlans = {vlan.vlan_id for switch in switches for vlan in switch.vlans}
        self.stats["macs"].note.setText(f"in {count(len(vlans), 'VLAN')}" if vlans else "")
        self.table.set_hidden(_ADDRESS_COLUMNS if space.addresses is None else set())
        self.table.keep_closed(id(switch) for switch in switches)
        self.addresses_button.setAccessibleName(
            "Address data" if space.addresses is None else count(len(space.addresses), "address", "addresses"))
        self.fibre_button.setVisible(any(s.fibre.requested for s in switches))
        self.power_button.setVisible(any(s.power.requested for s in switches))
        self.av_button.setVisible(bool(switches and space.av_vlans))
        self.findings = []
        if switches and space.av_vlans:
            self.findings = analyse(space.poll).findings
            faults = sum(f.level == FAULT for f in self.findings)
            self.av_button.setAccessibleName(f"AV findings · {count(faults, 'suspected fault')}")
        self._fit_tools()
        self._full.setVisible(bool(switches))
        self._empty.setVisible(not switches and not polling)
        self._waiting.setVisible(not switches and polling)
        self._fill()

    def show_port(self, switch: ParsedSwitchData, port: str) -> None:
        """Open the actual Results row, even after a filter, collapse or address import."""
        node = Switch(switch)
        _, issue = node.lookup(port)
        if issue:
            return
        self.clear_filters()
        for group in self.table.groups:
            if group.item is switch:
                if not self.table.is_open(group):
                    self.table.toggle(group)
                for row in group.rows:
                    if node.key(row.entry.port) == node.key(port):
                        self.table.select(row)
                        return

    def _find_device(self):
        from pint_live.ui.find_device import FindDevice

        query = ""
        while True:
            form = FindDevice(self.window(), self._space)
            form.search.setText(query)
            form.refresh()
            chosen = form.run(form.search)
            if not isinstance(chosen, tuple):
                return
            destination, sight = chosen
            if destination == "addresses":
                query = form.search.text()
                self.window().address_data()
                if not self.window().isVisible():
                    return      # Closed from that sheet. Another one would keep the app running unseen.
                continue
            if destination == "map":
                self.window().show_map_port(sight.switch, sight.port)
            else:
                self.show_port(sight.switch, sight.port)
            return

    def _show_suspects(self):
        form = SuspectPorts(self.window())
        form.run(form.table)
        self.window()._show_state()

    def _show_fibre(self):
        form = FibreHealth(self.window(), self._space.poll)
        chosen = form.run(form.table)
        if chosen and chosen is not True:
            self.show_port(chosen.switch, chosen.port)

    def _show_power(self):
        form = PowerPlan(self.window(), self._space.results)
        form.run(form.table)

    def _show_av(self):
        form = AvFindings(self.window(), self._space.poll, self.findings)
        form.run(form.table)

    def eventFilter(self, watched, event):
        # Filter widths change with the counts, even when the window doesn't resize.
        if watched is self._tools and event.type() in (QEvent.LayoutRequest, QEvent.Resize):
            grid = self._tools.layout()
            needed = sum(max(w.minimumWidth(), w.minimumSizeHint().width()) for w in self._controls)
            wrap = needed + grid.horizontalSpacing() * (len(self._controls) - 1) > self._tools.width()
            if wrap != self._wrapped:
                self._wrapped = wrap
                grid.removeWidget(self.filter)
                if wrap:
                    grid.addWidget(self.filter, 1, 0, 1, len(self._controls), Qt.AlignLeft)
                else:
                    grid.addWidget(self.filter, 0, 1)
        return super().eventFilter(watched, event)

    def _fit_tools(self) -> None:
        """Keep actions readable beside the port panel in a narrow window."""
        narrow = self.width() < 1100 and not self.details.isHidden()
        tight = narrow and (not self.av_button.isHidden() or not self.fibre_button.isHidden())
        self.fibre_button.setText("Fibre" if tight else "Fibre health")
        self.fibre_button.set_tip("Fibre health" if tight else "")
        self.power_button.setText("PoE" if tight else "PoE headroom")
        self.power_button.set_tip("PoE headroom" if tight else "")
        full = self.av_button.accessibleName()
        if full:
            compact = narrow and (not self.power_button.isHidden() or not self.fibre_button.isHidden())
            all_tools = not self.power_button.isHidden() and not self.fibre_button.isHidden()
            short = "AV" if all_tools else "AV findings"
            self.av_button.setText(short if compact else full)
            self.av_button.set_tip(full if compact else "")
        compact = self.width() < 1000
        self.search.setMinimumWidth(120 if compact else 180)
        self.find_button.setText("Find" if compact else "Find a device")
        self.find_button.set_tip("Find a device" if compact else "")
        text = "" if compact else self.addresses_button.accessibleName()
        if text != self.addresses_button.text():
            self.addresses_button.setText(text)
            self.addresses_button.retheme()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_tools()

    def set_failed(self, failed: int) -> None:
        """Offer to retry those still in the switch list."""
        self.retry_button.setText(f"Retry {failed}")
        self.retry_button.setVisible(bool(failed))

    def show_missing(self, text: str, *, show: bool) -> None:
        """List switches that are not in the results."""
        self.show_button.setVisible(show)
        self.banner.show_text(text)

    def set_subtitle(self, text: str) -> None:
        self.subtitle.setText(text)

    def clear_filters(self) -> None:
        self.search.reset()
        self.filter.set_value(_ALL)
        self._search("")

    # ── Filtering ──────────────────────────────────────────────────────────

    def _search(self, query: str) -> None:
        self._query = query
        self._fill()

    def _fill(self) -> None:
        found = [(switch, [port for port in ports if port.matches(self._query)]) for switch, ports in self._rows]
        everything = [port for _, ports in found for port in ports]
        counts = Counter(port.state for port in everything)
        self.filter.set_counts({_ALL: len(everything), UP: counts[UP], DOWN: counts[DOWN],
                                DISABLED: counts[DISABLED], UNKNOWN_LINK: counts[UNKNOWN_LINK]})
        wanted = self.filter.value
        groups = []
        for switch, ports in found:
            ports = [port for port in ports if wanted in (_ALL, port.state)]
            if ports:
                groups.append(self._group(switch, ports))
        self.table.show_groups(groups, all_open=bool(self._query))
        shown = sum(len(group.rows) for group in groups)
        total = sum(len(ports) for _, ports in self._rows)
        self._stack.setCurrentIndex(0 if groups else 1)
        self._shown.setText(
            f"{shown:,} of {total:,} ports and LAGs shown" if shown != total else count(total, "port or LAG", "ports and LAGs"))
        self.fold_button.setEnabled(not self._query)

    def _group(self, switch: ParsedSwitchData, ports: list[PortRow]) -> Group:
        states = Counter(link_state(entry.link) for entry in switch.physical_ports)
        counts = [(f"{states[UP]} up", "success"), (f"{states[DOWN]} down", "muted")]
        if states[DISABLED]:
            counts.append((f"{states[DISABLED]} disabled", "faint"))
        if states[UNKNOWN_LINK]:
            counts.append((f"{states[UNKNOWN_LINK]} unknown", "warning"))
        return Group(
            key=id(switch), title=switch_name(switch), item=switch, rows=ports, counts=counts,
            notes=[note for note in (switch.host if switch.hostname else "", switch.model, switch.firmware) if note],
            warning="; ".join(switch.problems), blocks=faceplate(switch),
        )

    def _fold(self) -> None:
        self.table.open_all(not self.table.any_open)

    def _show_fold(self) -> None:
        any_open = self.table.any_open
        self.fold_button.set_icon("collapse" if any_open else "expand")
        self.fold_button.set_tip("Collapse all switches" if any_open else "Expand all switches")

    def _inspect(self, item) -> None:
        showing = isinstance(item, PortRow)
        if showing:
            switch = item.switch
            self.details.show_parts(
                item.entry.port, f"{switch.hostname}  ·  {switch.host}" if switch.hostname else switch.host, port_details(item, self._query))
        self.details.setVisible(showing)
        self.table.set_compact(showing)
        self._fit_tools()
