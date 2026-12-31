"""Offline device search with exact links to the inventory and map."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from pint_live.av.topology import name
from pint_live.device_finder import DeviceIndex
from pint_live.ui.dialogs import Form
from pint_live.ui.table import Cell, Column, Table
from pint_live.ui.widgets import Button, Label, SearchField, column, row, rule, scrolling


def _cells(s):
    return [Cell(s.reason, strong=s.likely), Cell(name(s.switch)), Cell(s.entry.port),
            Cell(s.entry.vlan or "Unknown"), Cell(s.entry.mac), Cell(s.address), Cell(s.time)]


class FindDevice(Form):
    def __init__(self, window, space):
        self.index = DeviceIndex(space.poll, space.addresses)
        self.search = SearchField("MAC, IP address or hostname", "Find a device")
        self.summary = Label("", wrap=True)
        self.details = Label("", wrap=True, selectable=True)
        self.port = Button("Show port", on_click=lambda: self.close_with(("port", self.current)))
        self.map = Button("Show on map", on_click=lambda: self.close_with(("map", self.current)))
        self.imports = Button("Address data", on_click=lambda: self.close_with(("addresses", None)))
        self.table = Table([Column("Evidence", 160, 210, share=1), Column("Switch", 130, 180, share=1),
                            Column("Port", 70, 102), Column("VLAN", 60, 65),
                            Column("MAC", 135, 158), Column("Address data", 140, 200, drop=2),
                            Column("Polled at", 160, 215, drop=1)], _cells, "Device sightings")
        self.table.set_compact(True)
        self.area = QWidget()
        missing = ", ".join(s.host for s in space.unpolled[:3])
        if len(space.unpolled) > 3:
            missing += f" and {len(space.unpolled) - 3} more"
        note = "Saved poll · historical evidence. " if space.opened else "At poll time only. "
        note += ("Imported addresses can be out of date." if space.addresses else
                 "Import ARP or DHCP data to match IPs and names. Imports are separate from saved polls.")
        if missing:
            note += " Incomplete coverage. Unpolled switches: " + missing
        detail_area = scrolling(self.details)
        detail_area.setFixedHeight(64)
        self.details.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        layout = column(row(self.search, self.imports, self.port, self.map), Label(note, wrap=True),
                        self.summary, self.table, rule(), detail_area, spacing=10)
        layout.setStretch(3, 1)
        self.area.setLayout(layout)
        self.area.setFixedHeight(min(600, window.height() - 180))
        super().__init__(window, "Find a device", "", self.area, width=min(1240, window.width() - 48),
                         action="Done", cancel="")
        self.search.textChanged.connect(self.refresh)
        self.table.picked.connect(self.inspect)
        self.refresh()

    def resizeEvent(self, event):
        self.panel.setFixedWidth(min(1240, self.width() - 48))
        self.area.setFixedHeight(min(600, self.height() - 180))
        super().resizeEvent(event)

    def keyPressEvent(self, event):
        if self.search.hasFocus() and event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if self.current:
                self.table.setFocus()
            return
        super().keyPressEvent(event)

    def refresh(self, *_):
        items, summary = self.index.search(self.search.text())
        self.summary.setText(summary)
        self.table.show_items(items)
        if items:
            self.table.select(items[0])
        else:
            self.inspect(None)

    def inspect(self, sight):
        self.current = sight
        self.port.setEnabled(bool(sight and sight.port))
        self.map.setEnabled(self.port.isEnabled())
        self.details.setText("" if not sight else
                             f"{name(sight.switch)} / {sight.entry.port} · VLAN {sight.entry.vlan or 'Unknown'}"
                             f" · {sight.entry.mac} · {sight.time}\n{sight.reason} · {sight.address}")
