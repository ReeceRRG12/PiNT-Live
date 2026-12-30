"""Explore signed optical readings without contacting either end of a link."""

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget

from pint_live.av.topology import name, port_key
from pint_live.fibre import NAMES
from pint_live.fibre_report import assessment, fibre_rows, reading
from pint_live.ui.dialogs import Form
from pint_live.ui.table import Cell, Column, Table
from pint_live.ui.widgets import (
    SEMIBOLD, Button, ElidedLabel, Label, SearchField, Select, column, facts, row, rule, scrolling, section,
)


def port_fibre(port):
    if not port or port.lag or not port.switch.fibre.optics:
        return []
    key = port_key(port.entry.port, port.switch)
    return [(f"Lane {o.lane}" if o.lane else "Optics",
             f"{assessment(o, port.switch.polled_at)} · Tx {reading(o, 'tx')} · Rx {reading(o, 'rx')}")
            for o in port.switch.fibre_ports.get(key, ())]


def _cells(item):
    o = item.optic
    colour = {"Alarm": "danger", "Warning": "warning", "Stale": "warning",
              "Within limits": "success"}.get(item.state, "text")
    return [
        Cell(item.device, strong=True),
        Cell(o.port if o else "Switch"), Cell(o.lane if o else ""),
        Cell(item.state, strong=True, tone=colour),
        Cell(reading(o, "tx")), Cell(reading(o, "rx")), Cell(reading(o, "temperature")),
        Cell(o.model if o and o.model else "Unknown"), Cell(item.peer.label if item.peer else ""),
    ]


def _metric(o, key):
    metric = o.readings[key]
    parts = [reading(o, key), metric.assessment]
    if metric.indicator:
        parts.append(f"Module flag {metric.indicator}")
    limits = [f"{label} {value}" for label, value in zip(
        ("low alarm", "low warning", "high warning", "high alarm"), metric.limits) if value is not None]
    if limits:
        parts.append(f"Limits ({metric.unit}) " + ", ".join(limits))
        if not metric.comparable:
            parts.append("Different calibration. Limits excluded.")
        elif not metric.ordered:
            parts.append("Inconsistent limits excluded.")
    else:
        parts.append("No numeric limits")
    return " · ".join(parts)


def _detail(item):
    o = item.optic
    if not o:
        return column(Label(f"{name(item.switch)}  ·  {item.state}", 15, SEMIBOLD, wrap=True),
                      facts([("Command", item.gap.command), ("Sample", item.gap.timestamp)]),
                      None, margins=(2, 4, 14, 4))
    caption = item.label + (f" · Lane {o.lane}" if o.lane else "")
    left = [Label(f"{caption}  ·  {item.state}", 15, SEMIBOLD, wrap=True, selectable=True)]
    if item.peer:
        left.append(facts([("To peer", item.direction()), ("From peer", item.direction(True)),
                           ("Peer", f"{item.peer.label} · {item.peer.state}"),
                           ("Peer sample", item.peer.optic.timestamp)]))
    left.append(Label(item.pairing, 12, tone="muted", wrap=True))
    if item.state in ("Warning", "Alarm"):
        left.append(Label("Check both ends, the modules and connectors. A low reading alone cannot "
                          "identify a damaged fibre.", tone="warning", wrap=True))
    left.append(facts([("Switch", name(item.switch)), ("Model / type", o.model or "Unknown"),
                       ("Sample", o.timestamp), ("Command", o.command),
                       ("Model source", o.model_command), ("Model time", o.model_time), ("Notes", o.note)]))
    values = [(label, _metric(o, key)) for key, label in NAMES.items() if key in o.readings]
    right = section("Module readings and limits", facts(values) if values else
                    Label("No measurements available.", tone="muted", wrap=True))
    body = row(column(*left, None, spacing=10), column(right, None), spacing=24)
    body.setStretch(0, 5)
    body.setStretch(1, 6)
    return column(body, None, margins=(2, 4, 14, 4))


class FibreHealth(Form):
    def __init__(self, window, poll):
        self.items = fibre_rows(poll)
        self.current = None
        self.search = SearchField("Switch, port or model", "Search optical evidence")
        self.filter = Select(["All readings", "Paired", *sorted({i.state for i in self.items})],
                             "All readings", "Filter optical evidence")
        self.summary = ElidedLabel(size=12, tone="muted")
        self.locate = Button("Show port", on_click=lambda: self.close_with(self.current))
        self.far = Button("Show peer", on_click=lambda: self.close_with(self.current.peer))
        self.table = Table([
            Column("Switch", 101, 130, share=1), Column("Port", 82, 100), Column("Lane", 55, 60),
            Column("Evidence", 121, 140), Column("Tx", 99, 106), Column("Rx", 99, 106),
            Column("Temperature", 110, 110, drop=2), Column("Model / type", 118, 156, share=1, drop=1),
            Column("Peer", 128, 168, share=1, drop=3),
        ], _cells, "Fibre health")
        self.table.set_compact(True)
        self.detail = scrolling(QWidget())
        self.area = QWidget()
        layout = column(row(self.search, self.filter, self.locate, self.far), self.summary,
                        self.table, rule(), self.detail, spacing=8)
        layout.setStretch(2, 5)
        layout.setStretch(4, 6)
        self.area.setLayout(layout)
        self.area.setFixedHeight(min(690, window.height() - 180))
        super().__init__(window, "Fibre health", "", self.area,
                         width=min(1240, window.width() - 48), action="Done", cancel="")
        self.search.searched.connect(self._filter)
        self.filter.changed.connect(self._filter)
        self.table.picked.connect(self._inspect)
        self._filter()

    def resizeEvent(self, event):
        self.panel.setFixedWidth(min(1240, self.width() - 48))
        self.area.setFixedHeight(min(690, self.height() - 180))
        super().resizeEvent(event)
        QTimer.singleShot(0, self.table, lambda: self.table.scrollTo(self.table.currentIndex()))

    def _filter(self, *_):
        query = self.search.text().strip().casefold()
        rows = []
        for item in self.items:
            if self.filter.value not in ("All readings", item.state) and not (
                    self.filter.value == "Paired" and item.peer):
                continue
            o = item.optic
            terms = [name(item.switch), item.state, o.port if o else "", o.model if o else ""]
            if query in " ".join(terms).casefold():
                rows.append(item)
        alerts = sum(i.state == "Alarm" for i in rows)
        self.summary.setText(f"{len(rows)} of {len(self.items)} rows   ·   Alarms {alerts}   ·   "
                             "Measured means the limit check is incomplete. Missing values stay unknown.")
        self.table.show_items(rows)
        if rows:
            self.table.select(next((r for r in rows if r.state == "Alarm"), rows[0]))
        else:
            self._inspect(None)

    def _inspect(self, item):
        self.current = item
        self.locate.setEnabled(bool(item and item.port))
        self.far.setEnabled(bool(item and item.peer))
        pane = QWidget()
        pane.setLayout(_detail(item) if item else column(Label("No matching optical evidence."), None))
        self.detail.setWidget(pane)
        self.detail.verticalScrollBar().setValue(0)
