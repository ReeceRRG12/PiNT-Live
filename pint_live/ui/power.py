"""Explore one power budget at a time, using only the open poll."""

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget

from pint_live.av.topology import name
from pint_live.poe import PowerPool, headroom, mw, remaining, watts
from pint_live.ui.dialogs import Form
from pint_live.ui.table import Cell, Column, Table
from pint_live.ui.widgets import (
    SEMIBOLD, Field, Label, Stepper, Toggle, column, facts, row, rule, scrolling,
)


def port_power(row):
    """Only physical ports with an unambiguous name can carry a reading."""
    if not row or row.lag or not row.switch.power.requested:
        return []
    port = row.switch.power_ports.get(row.entry.port)
    if not port:
        return [("PoE", "Unknown")]
    return [
        ("PoE", "Power denied" if port.denied else port.status),
        ("Pool", port.pool), ("Draw", watts(port.draw)), ("Allocated", watts(port.allocated)),
        ("Port limit", watts(port.limit) if port.limit is not None else ""),
        ("Evidence", port.note),
    ]


def _cells(item):
    switch, pool = item
    available, _ = headroom(pool)
    return [
        Cell(name(switch), strong=True), Cell(pool.name), Cell(watts(pool.budget)),
        Cell(watts(pool.draw)), Cell(watts(pool.allocated)), Cell(watts(pool.free)),
        Cell(watts(available), strong=True, tone="warning" if available is None else "text"),
    ]


class PowerPlan(Form):
    def __init__(self, window, switches):
        self.table = Table([
            Column("Switch", 140, 250, share=1), Column("Pool", 90, 106),
            Column("Budget", 80, 98), Column("Draw", 76, 94), Column("Allocated", 88, 108),
            Column("Free", 74, 96), Column("Headroom", 94, 120),
        ], _cells, "PoE budgets")
        self.detail = scrolling(QWidget())
        self.devices = Stepper(1, 0, 999, "Additional devices")
        self.watts = Field("Watts", "Watts per device")
        self.watts.setMaxLength(10)
        self.watts.setFixedWidth(86)
        self.watts.setText("15")
        self.loss = Toggle("Lose one power supply")
        self.loss_label = Label("Lose one supply")
        self.supply = Label(size=12, tone="muted", wrap=True)
        self.balance = Label(size=17, weight=SEMIBOLD, wrap=True)
        self.basis = Label(tone="muted", wrap=True)
        self.area = QWidget()
        layout = column(
            self.table, self.detail, rule(),
            row(Label("Additional devices"), self.devices, 8, Label("Watts each"), self.watts,
                None, self.loss_label, self.loss, spacing=8),
            self.balance, self.basis, self.supply,
            Label("Estimate for one pool only. Check per-port limits and spare sockets separately.",
                  12, tone="muted", wrap=True),
            spacing=10,
        )
        layout.setStretch(0, 5)
        layout.setStretch(1, 4)
        self.area.setLayout(layout)
        self.area.setFixedHeight(min(600, window.height() - 180))
        super().__init__(window, "PoE headroom", "", self.area,
                         width=min(1000, window.width() - 48), action="Done", cancel="")
        self.pool = PowerPool("Unknown", "")
        self.devices.changed.connect(self._calculate)
        self.watts.textChanged.connect(self._calculate)
        self.loss.toggled.connect(self._calculate)
        self.table.picked.connect(self._inspect)
        items = [(s, p) for s in switches for p in s.power.pools or [PowerPool("Unknown", "")]]
        self.table.show_items(items)
        if items:
            self.table.select(items[0])

    def resizeEvent(self, event):
        self.panel.setFixedWidth(min(1000, self.width() - 48))
        self.area.setFixedHeight(min(600, self.height() - 180))
        super().resizeEvent(event)
        QTimer.singleShot(0, self.table, lambda: self.table.scrollTo(self.table.currentIndex()))

    def _inspect(self, item):
        self.loss.setChecked(False)
        body = QWidget()
        body.setObjectName("scroll")
        if item:
            switch, pool = item
            power = switch.power
            self.pool = pool
            notes = [pool.note, *power.notes]
            if pool.used is not None:
                notes.append(f"Switch reports {watts(pool.used)} used without distinguishing draw from allocation.")
            if not power.requested:
                notes.append("No PoE reading in this poll.")
            data = facts([
                ("Switch", f"{name(switch)} · {pool.name}"),
                ("Denied on switch", power.denied),
                ("Source units", pool.unit),
                ("Readings", power.history),
                ("Notes", " ".join(filter(None, notes))),
            ])
        else:
            self.pool = PowerPool("Unknown", "")
            data = Label("Select a power pool to plan additional devices.", tone="muted")
        body.setLayout(column(data, None, margins=(2, 4, 12, 4)))
        self.detail.setWidget(body)
        self.detail.verticalScrollBar().setValue(0)
        supported = headroom(self.pool, True)[0] is not None
        self.loss.setVisible(supported)
        self.loss_label.setVisible(supported)
        self.supply.setText(
            f"Reported single-supply failover budget of {watts(self.pool.failover)}."
            if supported else "Supply loss unavailable without a known failover budget and allocation.")
        self._calculate()

    def _calculate(self):
        power = mw(self.watts.text().replace(",", "."), "W")
        loss = self.loss.isChecked()
        count = self.devices.value
        available, method = headroom(self.pool, loss)
        if available is None:
            message, explanation, tone = "Headroom unknown", method, "muted"
        elif not power:
            message, explanation, tone = "Enter positive watts", "Use up to three decimal places.", "warning"
        else:
            left = remaining(self.pool, count, power, loss)
            message = f"{watts(-left)} short" if left < 0 else f"{watts(left)} left"
            tone = "danger" if left < 0 else "text"
            budget = self.pool.failover if loss else self.pool.budget
            if budget is not None and self.pool.allocated is not None:
                source = "failover budget" if loss else "budget"
                balance = (f"{watts(available)} unallocated" if available >= 0
                           else f"{watts(-available)} already over budget")
                start = f"{watts(budget)} {source} − {watts(self.pool.allocated)} allocated = {balance}."
            else:
                start = f"Using the switch’s reported free power of {watts(available)}."
            explanation = f"{start}  {count} × {watts(power)} reserves {watts(count * power)}. Draw is shown separately."
        self.balance.setText(message)
        self.balance.set_tone(tone)
        self.basis.setText(explanation)
