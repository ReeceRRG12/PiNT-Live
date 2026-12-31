"""Choose two inventory ports and inspect their VLAN evidence without a new poll."""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QSizePolicy, QWidget

from pint_live.ui.dialogs import Form
from pint_live.ui.table import Cell, Column, Table
from pint_live.ui.widgets import (
    Button, ElidedLabel, Field, Label, SearchField, column, row, rule, scrolling,
)
from pint_live.vlan_trace import NATIVE_MISMATCH, Point, choices, trace


class PortPicker(Form):
    def __init__(self, window, ports, title, selected):
        self.search = SearchField("Switch, address or port", "Find a port")
        self.ports = [(p, p.title.casefold()) for p in ports]
        self.table = Table([Column("Switch", 160, 310, share=1), Column("Port", 110, 145, share=1)],
                           lambda p: [Cell(p.node.title), Cell(p.port)], title)
        self.table.setFixedHeight(min(420, window.height() - 260))
        super().__init__(window, title, "", self.search, self.table, width=min(660, window.width() - 48),
                         action="Choose port")
        self.table.picked.connect(lambda p: self.accept_button.setEnabled(p is not None))
        self.table.opened.connect(self.close_with)
        self.search.textChanged.connect(self._filter)
        self._filter("")
        if selected in ports:
            self.table.select(ports[ports.index(selected)])

    def _filter(self, text):
        words = text.casefold().split()
        ports = [p for p, label in self.ports if all(w in label for w in words)]
        self.table.show_items(ports)
        if ports:
            self.table.select(ports[0])

    def accept(self):
        selected = self.table.selection()
        if len(selected) == 1:
            self.close_with(selected[0])


def _cells(step):
    a, b = step.outgoing, step.incoming
    tone = "danger" if step.fault else "warning" if step.gap else "text"
    membership = " → ".join(e.membership for e in (step.near, step.far) if e)
    return [Cell(step.label, strong=True), Cell(a.label if a else ""), Cell(b.label if b else ""),
            Cell(membership), Cell(step.status, strong=bool(step.fault), tone=tone)]


class VlanTrace(Form):
    def __init__(self, window, graph, selected=None, previous=None):
        self.graph = graph
        self.ports = choices(graph)
        self.points = [next((p for p in self.ports if selected and p.node.record is selected.switch
                             and p.port == selected.entry.port), None), None]
        self.request = self.result = self.current = None
        self.pick = [Button(on_click=lambda i=i: self._choose(i)) for i in range(2)]
        for button in self.pick:
            button.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.vlan = Field("1 to 4094", "VLAN ID")
        self.vlan.setFixedWidth(106)
        self.go = Button("Trace", kind="primary", on_click=self.calculate)
        inputs = row(Label("From"), self.pick[0], Label("To"), self.pick[1], Label("VLAN"), self.vlan, self.go)
        inputs.setStretch(1, 1)
        inputs.setStretch(3, 1)
        self.summary = Label("", wrap=True)
        self.path = ElidedLabel()
        self.back = Button("Previous", on_click=lambda: self._show(self.index - 1))
        self.next = Button("Next", on_click=lambda: self._show(self.index + 1))
        self.count = Label()
        routes = row(self.path, self.back, self.count, self.next)
        routes.setStretch(0, 1)
        self.table = Table([Column("Step", 68, 76), Column("Outgoing port", 120, 210, share=1),
                            Column("Incoming port", 120, 210, share=1), Column("Membership", 132, 167),
                            Column("Evidence", 170, 235, share=2)], _cells, "VLAN trace steps")
        self.source = ElidedLabel(size=12, tone="muted")
        self.near = Button("Show outgoing", tip_text="Show the outgoing port on the map",
                           on_click=lambda: self.close_with(self.current.outgoing))
        self.far = Button("Show incoming", tip_text="Show the incoming port on the map",
                          on_click=lambda: self.close_with(self.current.incoming))
        actions = row(self.source, self.near, self.far)
        actions.setStretch(0, 1)
        self.details = [Label("", 12, wrap=True, selectable=True) for _ in range(2)]
        for label in self.details:
            label.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.panes = [scrolling(label) for label in self.details]
        layout = column(inputs, self.summary, routes, self.table, rule(), actions, row(*self.panes), spacing=6)
        layout.setStretch(3, 3)
        layout.setStretch(6, 2)
        self.area = QWidget()
        self.area.setLayout(layout)
        self.area.setFixedHeight(min(700, window.height() - 180))
        super().__init__(window, "Trace a VLAN", "", self.area, width=min(1240, window.width() - 48),
                         action="Done", cancel="")
        self.table.picked.connect(self._inspect)
        self.vlan.textChanged.connect(self._clear)
        self.vlan.installEventFilter(self)
        self._clear()
        if previous:
            start, finish, vlan, index = previous
            self.points = [self._here(start), self._here(finish)]
            self.vlan.setText(vlan)
            self.calculate()
            if index:
                self._show(index)
        self._buttons()

    def _here(self, point):
        """The same port on this map. A retry can finish behind an open trace and draw a new one."""
        same = [p for p in self.ports if p.title == point.title]
        return next((p for p in same if p.node.record is point.node.record), same[0] if len(same) == 1 else None)

    def eventFilter(self, watched, event):
        if watched is not self.vlan:
            return super().eventFilter(watched, event)
        if event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.calculate()
            return True
        # Sheet follows window resize events, never the input field's size.
        return False

    def resizeEvent(self, event):
        self.panel.setFixedWidth(min(1240, self.width() - 48))
        self.area.setFixedHeight(min(700, self.height() - 180))
        super().resizeEvent(event)
        self._buttons()

    def _buttons(self):
        for button, point, side in zip(self.pick, self.points, ("From", "To")):
            text = point.label if point else "Choose port…"
            button.setText(QFontMetrics(button.font()).elidedText(
                text, Qt.ElideMiddle, max(100, button.width() - 36)).replace("&", "&&"))
            button.setAccessibleName(f"{side} · {point.title if point else text}")
            button.setToolTip(button.accessibleName())

    def _choose(self, i):
        form = PortPicker(self.window(), self.ports, "Starting port" if i == 0 else "Destination port",
                          self.points[i])
        picked = form.run(form.search)
        if isinstance(picked, Point):
            self.points[i] = picked
            self._clear()
            self._buttons()

    def _clear(self, *_):
        self.request = self.result = None
        self.summary.set_tone("muted")
        self.summary.setText("Choose two ports and a VLAN. The trace uses only this poll and cannot prove delivery.")
        self.path.setText("")
        self.table.show_items([])
        self._inspect(None)
        for control in (self.back, self.count, self.next):
            control.hide()

    def calculate(self):
        self._clear()
        self.summary.set_tone("warning")
        if not all(self.points):
            self.summary.setText("Choose both ports from the loaded poll.")
            return
        try:
            self.result = trace(self.graph, *self.points, self.vlan.text())
        except ValueError as error:
            self.summary.setText(str(error))
            return
        if len(self.result.paths) == 1 and self.result.paths[0].reached and not self.result.limited:
            self.summary.set_tone("text")
        self.summary.setText(self.result.summary)
        self._show(0)

    def _show(self, i):
        if not self.result or not 0 <= i < len(self.result.paths):
            return
        self.index = i
        self.request = (*self.points, self.vlan.text(), i)
        current = self.result.paths[i]
        self.path.setText(current.summary)
        self.path.set_tone("danger" if current.first_issue else "text")
        total = len(self.result.paths)
        self.count.setText(f"{i + 1} of {total}")
        for control in (self.back, self.count, self.next):
            control.setVisible(total > 1)
        self.back.setEnabled(i > 0)
        self.next.setEnabled(i + 1 < total)
        self.table.show_items(current.steps)
        attention = current.first_issue or next((s for s in current.steps if s.gap), None)
        self.table.select(attention or current.last_verified or current.steps[0])

    def _inspect(self, step):
        self.current = step
        message = f"{step.source} · {step.status}" if step else ""
        if step and NATIVE_MISMATCH in step.fault:
            message += f" · {step.near.native} vs {step.far.native}"
        self.source.setText(message)
        self.near.setEnabled(bool(step and step.outgoing))
        self.far.setEnabled(bool(step and step.incoming))
        for i, (label, pane) in enumerate(zip(self.details, self.panes)):
            point = (step.incoming if i else step.outgoing) if step else None
            data = (step.far if i else step.near) if step else None
            label.setText(f"{point.title} · {data.membership} · {data.state}\n{data.detail}" if data else "")
            pane.verticalScrollBar().setValue(0)
