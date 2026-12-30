"""Explore the selected multicast group without leaving the loaded switch map."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from pint_live.av.multicast import MulticastIndex
from pint_live.ui.dialogs import Form
from pint_live.ui.table import Cell, Column, Table
from pint_live.ui.widgets import SEMIBOLD, Button, ElidedLabel, Label, SearchField, column, row, rule, scrolling
from pint_live.ui.wording import count


def _source(item):
    return ", ".join(value or "Unspecified" for value in item.sources)


def _cells(item):
    state = item.reading.igmp
    tone = "warning" if item.issue or item.role == "Unclassified" else "text"
    return [
        Cell(item.node.label, strong=True), Cell(item.role, tone="accent" if item.role == "Member" else "muted"),
        Cell(item.reported, tone=tone), Cell(_source(item)),
        Cell((state.active if state else "") or "Unknown"), Cell((state.observed if state else "") or "Unknown"),
    ]


def _details(item):
    reading = item.reading
    node, state = item.node, reading.igmp
    switch = node.record
    time = None if node.unknown else switch.polled_at
    stamp = time.isoformat(sep=" ", timespec="seconds") if time else "Unknown"
    vendor = "" if node.unknown else switch.av.vendor
    parts = ["  ·  ".join(filter(None, (node.title, vendor, f"Switch poll {stamp}")))]
    values = [item.role, item.reported, item.issue]
    if item.bundle:
        values.append(f"Bundle {item.bundle}")
    if item.sources:
        values.append(f"Source {_source(item)}")
    if item.role != "Coverage":
        values.append(reading.coverage)
    parts.append("  ·  ".join(filter(None, values)))
    if state:
        parts.append(f"Active querier {state.active or 'unknown'}  ·  Snooping {state.observed or 'unknown'}"
                     f"  ·  Observed router ports {state.observed_routers or 'unknown'}")
        if state.snooping or state.routers:
            parts.append(f"Configured snooping {state.snooping or 'unknown'}"
                         f"  ·  Configured router ports {state.routers or 'unknown'}")
    parts.extend(reading.gaps)
    return "\n".join(parts)


def _scope_cells(scope):
    return [Cell(scope.vlan or "?"), Cell(scope.address or "Coverage", strong=bool(scope.address))]


class MulticastGroups(Form):
    def __init__(self, window, graph, vlans, previous=None):
        self.index = MulticastIndex(graph, vlans)
        self.scope = self.current = None
        if self.index.ordinary:
            super().__init__(window, "Multicast groups", "This ordinary poll has no AV evidence.",
                             Label("Open a saved AV poll to inspect IGMP groups. "
                                   "An ordinary poll cannot tell you whether there were any members.", wrap=True),
                             width=470, action="Done", cancel="")
            return
        self.search = SearchField("VLAN, group or source", "Search multicast groups")
        self.groups = Table([Column("VLAN", 54, 64), Column("Group", 138, 158, share=1)],
                            _scope_cells, "Groups and VLAN coverage")
        self.groups.setFixedWidth(232)
        self.search.setFixedWidth(232)
        self.subtitle = ElidedLabel(weight=SEMIBOLD)
        self.table = Table([
            Column("Switch", 83, 130, share=1), Column("Role", 87, 115), Column("Port or status", 120, 172, share=2),
            Column("Source", 102, 128), Column("Active querier", 118, 128), Column("Snooping", 90, 99),
        ], _cells, "Multicast evidence on each switch")
        self.detail = Label("", 12, wrap=True, selectable=True)
        self.detail.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.pane = scrolling(self.detail)
        self.jump = Button("Show port", on_click=lambda: self._jump(self.current))
        heading = row(self.search, self.subtitle, self.jump, spacing=12)
        heading.setStretch(1, 1)
        body = row(self.groups, self.table, spacing=12)
        body.setStretch(1, 1)
        self.note = Label("Membership is a snapshot. A port can serve several listeners. "
                          "These reports cannot confirm stream delivery.", 12, tone="muted", wrap=True)
        layout = column(heading, body, rule(), self.pane, self.note, spacing=8)
        layout.setStretch(1, 3)
        layout.setStretch(3, 1)
        self.area = QWidget()
        self.area.setLayout(layout)
        self.area.setFixedHeight(min(660, window.height() - 180))
        super().__init__(window, "Multicast groups", "", self.area, width=min(1220, window.width() - 48),
                         action="Done", cancel="")
        self.groups.picked.connect(self._show)
        self.groups.opened.connect(lambda _: self.table.setFocus())
        self.table.picked.connect(self._inspect)
        self.table.opened.connect(self._jump)
        self.search.textChanged.connect(self._filter)
        self._filter("")
        if previous in self.index.scopes:
            self.groups.select(self.index.scopes[self.index.scopes.index(previous)])
        if self.index.limited:
            self.note.set_tone("warning")
            self.note.setText("Index limit reached. Some reports are missing from this view. "
                              "Membership cannot confirm stream delivery.")

    def resizeEvent(self, event):
        if not self.index.ordinary:
            self.panel.setFixedWidth(min(1220, self.width() - 48))
            self.area.setFixedHeight(min(660, self.height() - 180))
        super().resizeEvent(event)

    def keyPressEvent(self, event):
        if not self.index.ordinary and event.key() in (Qt.Key_Return, Qt.Key_Enter) and self.search.hasFocus():
            self.groups.setFocus()
            return
        super().keyPressEvent(event)

    def _filter(self, text):
        words = text.casefold().split()
        matches = []
        for key in self.index.scopes:
            value = f"vlan {key.vlan} {key.address or 'coverage'}"
            if words:
                value += " " + " ".join(_source(r) for r in self.index.groups.get(key, ())).casefold()
            if all(w in value for w in words):
                matches.append(key)
        self.groups.show_items(matches)
        if matches:
            self.groups.select(matches[0])
        else:
            self._show(None)

    def _show(self, scope):
        self.scope = scope
        items = self.index.rows(scope) if scope else []
        self.table.show_items(items)
        if scope:
            label = f"VLAN {scope.vlan}" if scope.vlan else "VLAN unknown"
            if scope.address:
                total = sum(r.role == "Member" for r in items)
                detail = count(total, "reported member port") if total else "Member ports unknown"
                label += f"  ·  {scope.address}  ·  {detail}"
            else:
                label += "  ·  Coverage"
            if scope.vlan and scope.vlan not in self.index.requested:
                label += "  ·  Outside AV scope"
            self.subtitle.setText(label)
        else:
            self.subtitle.setText("Select a group" if self.groups.items else "No matching groups or VLANs")
        if items:
            self.table.select(items[0])
        else:
            self._inspect(None)

    def _inspect(self, item):
        self.current = item
        self.jump.setEnabled(item is not None)
        self.jump.setText("Show port" if item and item.target else "Show switch")
        self.detail.setText(_details(item) if item else "")
        self.pane.verticalScrollBar().setValue(0)

    def _jump(self, item):
        if item:
            self.close_with(item)
