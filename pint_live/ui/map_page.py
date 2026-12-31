"""Explore the loaded poll by switch, logical link or physical member."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSignalBlocker, Qt
from PySide6.QtGui import QAccessible, QAccessibleTableModelChangeEvent, QKeySequence
from PySide6.QtWidgets import (
    QFrame, QListWidget, QListWidgetItem, QSizePolicy, QTreeWidget, QTreeWidgetItem, QWidget,
)

from pint_live.av.topology import End
from pint_live.models import Poll
from pint_live.switch_map import Link, Switch, build_map
from pint_live.ui import icons, theme
from pint_live.ui.map_canvas import MapCanvas
from pint_live.ui.fibre import port_fibre
from pint_live.ui.power import port_power
from pint_live.ui.widgets import (
    SEMIBOLD, Button, Card, ElidedLabel, EmptyState, Label, SearchField, column, protected, row, rule, tip,
)
from pint_live.ui.wording import count, switches, when


def _summary(item):
    if isinstance(item, Link):
        return item.caption, "  ·  ".join(filter(None, (item.status, item.protocols)))
    if item.unknown:
        return item.title, f"Unknown  ·  {item.record.reason}"
    switch = item.record
    return item.title, "  ·  ".join(filter(None, (
        switch.model, count(len(switch.physical_ports), "port") if switch.interfaces else "No port data",
        "Incomplete" if switch.problems or switch.av.gaps or switch.power.incomplete or switch.fibre.incomplete else "",
    )))


def _search_text(item):
    yield from _summary(item)
    if isinstance(item, Link):
        ends = [item.local, item.remote]
        for node in (item.source, item.target):
            if node:
                yield node.title
        for _, report in item.reports:
            yield from (report.device_id, report.management_ip, report.local_port, report.remote_port,
                        report.platform, report.capabilities, report.port_id, report.port_description,
                        report.port_source, report.evidence_note)
            if report.med_advertisement:
                yield "LLDP-MED " + report.med_advertisement
    else:
        ends = item.ends
    for end in ends:
        if end:
            yield end.port
            for port in end.rows:
                yield port.entry.port
                yield port.entry.description
                if port.lag:
                    yield from port.lag.members


def _row(parent, text, data=None):
    item = QTreeWidgetItem(parent, [text])
    item.setToolTip(0, tip(text))
    item.port = data
    return item


def _port_detail(item, port):
    for label, evidence in port_fibre(port):
        _row(item, f"{label}  ·  {evidence}", port)
    readings = dict(port_power(port))
    if not readings:
        return
    for fields in (("PoE", "Draw"), ("Allocated", "Port limit"), ("Pool",), ("Evidence",)):
        line = "  ·  ".join(f"{field} {readings[field]}" for field in fields if readings.get(field))
        if line:
            _row(item, line, port)


def _add_end(tree, node: Switch, end: End):
    """Use actual reported state. The inventory may derive a LAG link from its members."""
    _, issue = node.lookup(end.port)
    if issue:
        root = _row(tree, f"{node.label}  /  {end.port}  ·  {issue}")
        for entry in node.record.ports_and_lags:
            if node.key(entry.port) == node.key(end.port):
                _row(root, f"{entry.port}  ·  {entry.link or 'Unknown'}")
        root.setExpanded(True)
        return root
    lag = end.rows[0].lag or end.rows[0].member_of
    parent = end.logical if lag else end.rows[0]
    state = lag.link if lag else parent.entry.link
    label = f"{node.label}  /  {end.port}  ·  {state or 'Unknown'}"
    if lag:
        label += f"  ·  {count(len(lag.members), 'member')}" if lag.members else "  ·  LAG"
    elif parent.entry.speed and parent.entry.speed != "None":
        label += f"  ·  {parent.entry.speed}"
    root = _row(tree, label, parent)
    root.logical_port = end.port
    if lag:
        ports = {node.key(p.entry.port): p for p in end.rows if not p.lag}
        for member in lag.members:
            _, issue = node.lookup(member)
            if issue:
                _row(root, f"{member}  ·  {issue}")
                continue
            port = ports.get(node.key(member))
            link = port.entry.link if port else ""
            reported = lag.member_states.get(member)
            detail = link or reported or "Unknown"
            if link and reported and reported != link:
                detail += f"  ·  LAG reports {reported}"
            child = _row(root, f"{member}  ·  {detail}", port)
            _port_detail(child, port)
        root.setExpanded(True)
    else:
        _port_detail(root, parent)
    return root


class MapPage(QWidget):
    def __init__(self, *, open_poll, show_port):
        super().__init__()
        self.setObjectName("page")
        self._show_port = show_port
        self.subtitle = ElidedLabel(tone="muted")
        self.open_button = Button("Open", "open", on_click=open_poll, tip_text="Open a saved poll")
        self.trace_button = Button("Trace a VLAN", on_click=self._trace)
        self.groups_button = Button("Multicast groups", on_click=self._groups)
        header = row(column(Label("Map", 22, SEMIBOLD), self.subtitle, spacing=2),
                     self.groups_button, self.trace_button, self.open_button)
        header.setStretch(0, 1)
        self.empty = EmptyState("map", "No poll to map yet",
                                "Poll switches or open a saved poll. The map uses only the neighbour reports already collected.")
        self.search = SearchField("Search switches, addresses, ports or protocols", "Search the switch map")
        self.search.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.search.searched.connect(self._search)
        self.search.returnPressed.connect(self._find)
        self.canvas = MapCanvas()
        self.canvas.picked.connect(self._pick)
        self.fit_button = Button("Fit", on_click=self.canvas.fit, tip_text="Fit the whole map")
        self.zoom_out = Button(icon="minus", on_click=lambda: self.canvas.zoom(0.8), tip_text="Zoom out")
        self.zoom_in = Button(icon="plus", on_click=lambda: self.canvas.zoom(1.25), tip_text="Zoom in")
        for button in (self.zoom_in, self.zoom_out):
            button.setFixedWidth(36)
        tools = row(self.search, self.zoom_out, self.zoom_in, self.fit_button)
        self.hint = ElidedLabel(size=12, tone="muted")
        canvas = Card(column(
            self.canvas, rule(), row(self.hint, margins=(12, 8, 12, 8)), spacing=0, margins=(5, 5, 5, 2)))
        canvas.layout().setStretch(0, 1)

        self.main = QListWidget()
        self.main.setAccessibleName("Links, unresolved reports and switches")
        self.main.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.main.currentRowChanged.connect(self._inspect)
        self.main.itemActivated.connect(lambda _: self.details.setFocus())
        self.details = QTreeWidget()
        self.details.setAccessibleName("Port details and neighbour reports")
        self.details.setHeaderHidden(True)
        self.details.setIndentation(16)
        self.details.setExpandsOnDoubleClick(False)
        self.details.currentItemChanged.connect(self._enable_open)
        self.details.itemActivated.connect(self._activate)
        for view in (self.main, self.details):
            view.installEventFilter(self)
            view.setFrameShape(QFrame.NoFrame)
            view.setMinimumHeight(60)
            view.setTextElideMode(Qt.ElideRight)
        self.results_button = Button("Show in Results", "results", on_click=self._open_port)
        self.heading = ElidedLabel(size=14, weight=SEMIBOLD)
        self.context = ElidedLabel(size=12, tone="muted")
        self.matches = ElidedLabel(size=12, tone="muted")
        side = Card(column(
            row(Label("Links and switches", 14, SEMIBOLD), self.matches, margins=(10, 8, 8, 2)),
            self.main, rule(),
            column(self.heading, self.context, spacing=3, margins=(10, 5, 10, 2)),
            self.details, row(self.results_button, None, margins=(8, 2, 8, 6)),
            spacing=6, margins=(6, 6, 6, 6)))
        side.layout().setStretch(1, 5)
        side.layout().setStretch(4, 6)
        side.setMinimumWidth(292)
        side.setMaximumWidth(450)
        body = row(canvas, side, spacing=12)
        body.setStretch(0, 3)
        body.setStretch(1, 2)
        self.full = QWidget()
        self.full.setLayout(column(tools, body, spacing=12))
        layout = column(header, self.empty, self.full, spacing=14, margins=theme.PAGE)
        layout.setStretch(1, 1)
        layout.setStretch(2, 1)
        self.setLayout(layout)
        self.retheme()
        self.set_poll(Poll([]))

    def retheme(self):
        colours = theme.current()
        for view, kind, padding in ((self.main, "QListWidget", 7), (self.details, "QTreeWidget", 4)):
            view.setStyleSheet(f"""
                {kind} {{ background: transparent; border: 1px solid transparent; border-radius: 7px; }}
                {kind}:focus {{ border-color: {colours.scroll}; }}
                {kind}::item {{ padding: {padding}px 6px; border-radius: {6 if view is self.main else 0}px; }}
                {kind}::item:hover {{ background: {colours.hover}; }}
                {kind}::item:selected {{ background: {colours.selection}; color: {colours.text}; }}
            """)

        self._marks = {}
        for i in range(self.main.count()):
            self._mark(self.main.item(i), self._shown[i])

    def _mark(self, entry, item):
        if isinstance(item, Link):
            symbol = "map" if item.drawable else "info"
            tone = "accent" if item.status == "Reciprocal" else "warning"
        else:
            symbol, tone = "switches", "warning" if item.unknown else "muted"
        if (symbol, tone) not in self._marks:
            self._marks[symbol, tone] = icons.icon(symbol, tone, 16)
        entry.setIcon(self._marks[symbol, tone])

    def set_poll(self, poll):
        self.search.reset()
        self.graph = build_map(poll)
        self._trace_request = None
        self._group_scope = None
        self._av_vlans = tuple(poll.av_vlans)
        self.groups_button.setEnabled(bool(poll.switches))
        self.trace_button.setEnabled(sum(len(e.rows) for node in self.graph.switches for e in node.ends) >= 2)
        self.canvas.set_graph(self.graph)
        have = bool(self.graph.switches)
        self.full.setVisible(have)
        self.empty.setVisible(not have)
        lines = sum(link.drawable for link in self.graph.links)
        info = [switches(len(self.graph.switches)), count(lines, "mapped link") if lines else "No matched links"]
        if unresolved := sum(not (link.drawable or link.beyond) for link in self.graph.links):
            info.append(f"{unresolved} unresolved")
        if poll.unpolled:
            info.append(f"{len(poll.unpolled)} not read")
        if poll.switches and all(s.polled_at for s in poll.switches):
            info.append(when(poll.taken_at))
        self.subtitle.setText("  ·  ".join(info) if have else "Neighbour evidence from this poll")
        self.hint.setText("Solid · reciprocal     Dashed · partial or one-sided     Drag to pan"
                          if lines else "No matched links. A missing report cannot rule out a cable.")
        self._index = {item: "\n".join(_search_text(item)).casefold()
                       for item in [*self.graph.links, *self.graph.switches]}
        self._filter("")

    def _search(self, query):
        if query != self._query:
            self._filter(query)

    def _filter(self, query):
        self._query = query
        words = query.casefold().split()
        self._shown = [item for item, text in self._index.items() if all(w in text for w in words)]
        self.matches.setText(f"{len(self._shown)} found" if query else "")
        # Qt can select intermediate rows during clear(), including rows
        # from the previous poll that no longer exist in the new list.
        with QSignalBlocker(self.main):
            self.main.clear()
            for obj in self._shown:
                title, subtitle = _summary(obj)
                entry = QListWidgetItem(f"{title}\n{subtitle}", self.main)
                self._mark(entry, obj)
                entry.setToolTip(tip(entry.text()))
            self.main.setCurrentRow(0 if self._shown else -1)
        self._inspect(self.main.currentRow())

    def _groups(self):
        from pint_live.av.multicast import Row
        from pint_live.ui.multicast import MulticastGroups

        graph = self.graph
        form = MulticastGroups(self.window(), graph, self._av_vlans, self._group_scope)
        chosen = form.run(form.accept_button if form.index.ordinary else form.search)
        if graph is not self.graph:
            return
        self._group_scope = form.scope
        if isinstance(chosen, Row):
            if chosen.target:
                self.show_port(chosen.node.record, chosen.target)
            else:
                self._pick(chosen.node)
                self.details.setCurrentItem(None)

    def _trace(self):
        from pint_live.ui.vlan_trace import VlanTrace
        from pint_live.vlan_trace import Point

        item = self.details.currentItem()
        form = VlanTrace(self.window(), self.graph, item.port if item else None, self._trace_request)
        chosen = form.run(form.vlan if all(form.points) else form.pick[0])
        self._trace_request = form.request
        if isinstance(chosen, Point):
            self.show_port(chosen.node.record, chosen.port)

    def show_port(self, switch, port):
        for node in self.graph.switches:
            if node.record is not switch:
                continue
            self._pick(node)
            for i in range(self.details.topLevelItemCount()):
                root = self.details.topLevelItem(i)
                for item in [root, *(root.child(j) for j in range(root.childCount()))]:
                    if ((item.port and item.port.entry.port == port)
                            or getattr(item, "logical_port", None) == port):
                        root.setExpanded(True)
                        self.details.setCurrentItem(item)
                        self.details.scrollToItem(item)
                        self.details.setFocus()
                        return

    def _find(self):
        self._search(self.search.text().strip())
        self.main.setFocus()

    def _pick(self, item):
        if item not in self._shown:
            self.search.reset()
            self._filter("")
        self.main.setCurrentRow(self._shown.index(item))
        self.main.setFocus()

    def _inspect(self, index):
        choice = self._shown[index] if index >= 0 else None
        self.canvas.select(choice)
        self.details.clear()
        self.results_button.setEnabled(False)
        if choice is None:
            self.heading.setText("No matches")
            self.context.setText("Try a switch name, port or protocol.")
            return
        title, subtitle = _summary(choice)
        self.heading.setText(title)
        self.context.setText(subtitle)
        if isinstance(choice, Switch):
            if choice.unknown:
                _row(self.details, f"Unknown · {choice.record.reason}")
            elif not choice.ends:
                _row(self.details, "No port inventory available")
            shown = set()
            for end in choice.ends:
                key = choice.key(end.port)
                if key not in shown:
                    _add_end(self.details, choice, end)
                    shown.add(key)
        else:
            for node, end in ((choice.source, choice.local), (choice.target, choice.remote)):
                if end:
                    _add_end(self.details, node, end)
                elif node and node.unknown:
                    _row(self.details, f"{node.title} · Unknown · {node.record.reason}")
                elif node:
                    _row(self.details, f"{node.title} · Port unresolved")
            evidence = _row(self.details, count(len(choice.reports), "neighbour report"))
            for sender, report in choice.reports:
                peer = " ".join(filter(None, (report.device_id, report.management_ip))) or "Unknown"
                confirmed = choice.remote and report.describes_port
                details = " · ".join(filter(None, (
                    report.port_source, f"ID {report.port_id}" if report.port_id else "",
                    f"Description {report.port_description}" if report.port_description else "",
                    report.platform, report.capabilities,
                    "Port confirmed on the polled switch" if confirmed else report.evidence_note)))
                summary = f"{report.protocol} · {sender.label} {report.local_port or '?'} → {peer} {report.remote_port or '?'}"
                item = _row(evidence, f"{summary} · {details}" if details else summary)
                if report.med_advertisement:
                    _row(item, f"LLDP-MED advertised · {report.med_advertisement}")
                    item.setExpanded(True)
            evidence.setExpanded(True)
        # Cocoa accessibility queries the visible row count on selection.
        # Finish Qt's pending tree layout before announcing the first row.
        self.details.doItemsLayout()
        if QAccessible.isActive():
            reset = QAccessibleTableModelChangeEvent.ModelChangeType.ModelReset
            QAccessible.updateAccessibility(QAccessibleTableModelChangeEvent(self.details, reset))
        self.details.setCurrentItem(self.details.topLevelItem(0))

    def _enable_open(self, item):
        self.results_button.setEnabled(bool(item and item.port))

    def eventFilter(self, obj, event):
        if event.type() == QEvent.KeyPress and event.matches(QKeySequence.Copy) and protected(self):
            if not self.window().confirm_plain_copy():
                return True
        # Return can request editing instead of activation on macOS.
        if event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if obj is self.main:
                self.details.setFocus()
            elif obj is self.details and self.details.currentItem():
                self._activate(self.details.currentItem())
            return True
        return super().eventFilter(obj, event)

    def _activate(self, item):
        if item.port:
            self._open_port()
        elif item.childCount():
            item.setExpanded(not item.isExpanded())

    def _open_port(self):
        item = self.details.currentItem()
        if item and item.port:
            self._show_port(item.port.switch, item.port.entry.port)
