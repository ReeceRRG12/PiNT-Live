"""Inspect the current site's physical ports. Only the two explicit SSH actions can read."""

from collections import Counter
from math import ceil
from queue import Empty, SimpleQueue
from threading import Thread
from time import monotonic

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget

from pint_live.av.topology import name, port_key
from pint_live.counter_watch import CounterWatch, MAX_PORTS, WATCH_SECONDS
from pint_live.counters import COUNTERS, counter_command
from pint_live.models import PortExpectation
from pint_live.port_history import CounterRun, MAX_RUNS, latest_changes, readings, trend
from pint_live.suspect import MAX_MBPS, STATES, assess_ports
from pint_live.ui.dialogs import Form
from pint_live.ui.table import Cell, Column, Table
from pint_live.ui.widgets import (
    SEMIBOLD, Button, ElidedLabel, Field, Label, SearchField, Select, column, facts, row,
    rule, scrolling, section,
)

_REVIEW = {"Regression", "Changed", "Half duplex"}
_FLAGS = {"Increasing", "Reset or wrap", "Refused", "Error"}
_ALL = "All ports"


class Expectation(Form):
    def __init__(self, window, item):
        self.speed = Field("Optional", "Expected speed in Mb/s")
        self.speed.setMaxLength(10)
        self.duplex = Select(["Any", "Full", "Half"], "Any", "Expected duplex")
        switch = item.switch
        self.key = port_key(item.interface.port, item.switch)
        old = [e for e in switch.expectations if port_key(e.port, switch) == self.key]
        if len(old) == 1:
            if old[0].speed_mbps:
                self.speed.setText(str(old[0].speed_mbps))
            if old[0].duplex in ("Full", "Half"):
                self.duplex.set_value(old[0].duplex)
        self.port = item.interface.port
        clear = Button("Remove expectation", on_click=lambda: self.close_with([]))
        clear.setEnabled(bool(old))
        super().__init__(window, "Port expectation", f"{name(switch)}  ·  {self.port}",
                         row(Label("Speed (Mb/s)"), self.speed, Label("Duplex"), self.duplex),
                         Label("This replaces the known-good comparison for this port. "
                               "Save the poll to keep the expectation.", tone="muted", wrap=True),
                         row(clear, None), action="Apply", width=490)

    def accept(self):
        value = self.speed.text().strip()
        duplex = self.duplex.value if self.duplex.value != "Any" else ""
        if value and not (value.isascii() and value.isdecimal() and 1 <= int(value) <= MAX_MBPS):
            self.refuse(f"Use a whole number from 1 to {MAX_MBPS:,} Mb/s.", self.speed)
        elif not value and not duplex:
            self.refuse("Enter a speed or choose a duplex setting.", self.speed)
        else:
            self.close_with([PortExpectation(self.port, int(value) if value else None, duplex)])


def _detail(item, history):
    switch = item.switch
    port = item.interface
    stamp = switch.polled_at.isoformat(timespec="seconds") if switch.polled_at else "Unknown"
    parts = [
        Label(f"{port.port}  ·  {item.state}", 15, SEMIBOLD, wrap=True, selectable=True),
        Label(name(switch), 12, tone="muted", wrap=True, selectable=True),
        facts([("Description", port.description), ("Polled", stamp), ("Observed", item.observed),
               ("Expected", item.expected), ("Source", item.source)]),
        Label(item.evidence, wrap=True, selectable=True),
        section("Next check", Label(item.next_check, wrap=True, selectable=True)),
    ]
    if not history:
        parts.append(Label("No counter readings for this port.", tone="muted", wrap=True))
    for point in reversed(history):
        sample = point.sample
        when = sample.timestamp.replace("T", " ")
        evidence = [("Command", sample.command), ("Time", when)]
        if sample.clear_age_seconds is not None:
            age = sample.clear_age_seconds
            evidence.append(("Last clear", "Never" if age == "never" else f"{age:,} s ago"))
        if point.seconds:
            evidence.append(("Interval", f"{point.seconds:g} s"))
        for key, label in COUNTERS.items():
            total = getattr(sample, key)
            if total is None:
                continue
            text = f"{total:,} total"
            if key in point.deltas:
                text += f"   +{point.deltas[key]:,}   {point.rate(key):.4g}/s"
            evidence.append((label, text))
        missing = [label for key, label in COUNTERS.items() if getattr(sample, key) is None]
        if missing:
            evidence.append(("Unavailable", ", ".join(missing)))
        if point.reset_across_gap:
            evidence.append(("Check", "A counter fell across a gap. The reset interval is uncertain."))
        elif point.change == "Reset or wrap":
            evidence.append(("Check", "Look for a restart or counter clear. No change calculated."))
        elif point.change == "Increasing":
            evidence.append(("Check", "Compare both ends and check cabling and queue load."))
        parts.append(section(f"Run {point.run_number} · Counter events · {point.change}", facts(evidence)))
    return column(*parts, None, spacing=10, margins=(4, 4, 14, 8))


class SuspectPorts(Form):
    def __init__(self, window):
        self.space = window.space
        self.site = self.space.results
        self.watch = self.worker = None
        self.search = SearchField("Switch, port or description", "Search suspect ports")
        self.filter = Select([_ALL, "Review", *STATES, "Increasing", "Reset or wrap", "Refused"],
                             _ALL, "Filter ports")
        self.baseline = Button("Choose known-good poll", on_click=self._choose)
        self.clear = Button("Clear baseline", on_click=self._clear)
        self.expect = Button("Set expectation", on_click=self._expect)
        self.summary = ElidedLabel(size=12, tone="muted")
        self.table = Table([
            Column("Switch", 95, 132, share=1), Column("Port", 76, 92),
            Column("Link check", 112, 128), Column("Counters", 118, 139),
            Column("Observed", 120, 180, share=1, drop=1),
        ], self._cells, "Suspect ports", several=True)
        self.table.set_compact(True)
        self.table.same = lambda item: id(item.interface)
        self.detail = scrolling(QWidget())
        self.status = ElidedLabel(size=12, tone="muted")
        self.scope = ElidedLabel(size=12)
        self.read = Button("Read once", on_click=lambda: self._start(True))
        self.start = Button("Watch 30 s", on_click=lambda: self._start(False))
        self.stop = Button("Stop", kind="danger", on_click=self.stop_watch)
        self.stop.hide()
        body = row(self.table, self.detail, spacing=12)
        body.setStretch(0, 3)
        body.setStretch(1, 2)
        self.area = QWidget()
        layout = column(
            row(self.search, self.filter, self.baseline, self.clear, self.expect),
            self.summary, body, rule(),
            row(self.scope, self.read, self.start, self.stop),
            self.status, spacing=8,
        )
        layout.setStretch(2, 1)
        self.area.setLayout(layout)
        self.area.setFixedHeight(min(690, window.height() - 180))
        super().__init__(window, "Suspect ports", "", self.area,
                         width=min(1240, window.width() - 48), action="Done", cancel="")
        self.timer = QTimer(self, interval=100)
        self.timer.timeout.connect(self._tick)
        self.search.searched.connect(self._filter)
        self.filter.changed.connect(self._filter)
        self.table.picked.connect(self._inspect)
        self._assess()
        if self.space.opened:
            self.status.setText("Saved poll · Offline only. A fresh SSH poll enables read-only counter checks.")
        else:
            self.status.setText("Read-only SSH · Select up to four ports on one switch. Watch samples every 10 s for up to 30 s.")

    def resizeEvent(self, event):
        self.panel.setFixedWidth(min(1240, self.width() - 48))
        self.area.setFixedHeight(min(690, self.height() - 180))
        super().resizeEvent(event)

    def _assess(self):
        self.items = assess_ports(self.space.poll, self.space.port_baseline)
        self.unique = Counter((id(i.switch), port_key(i.interface.port, i.switch)) for i in self.items)
        self.clear.setVisible(self.space.port_baseline is not None)
        self._refresh()

    def _refresh(self):
        self.history = {}
        for switch in self.site:
            for number, run in enumerate(switch.counter_runs, 1):
                for point in readings(run, number):
                    self.history.setdefault((id(switch), port_key(point.sample.port, switch)), []).append(point)
        self._filter()

    def _history(self, item):
        if not self._unique(item):
            return []
        return self.history.get((id(item.switch), port_key(item.interface.port, item.switch)), [])

    def _unique(self, item):
        key = port_key(item.interface.port, item.switch)
        return bool(key and self.unique[id(item.switch), key] == 1)

    def _cells(self, item):
        state = item.state
        change = trend(self._history(item))
        return [Cell(item.switch.hostname or item.switch.host), Cell(item.interface.port, strong=True),
                Cell(state, tone="warning" if state in _REVIEW else "success" if state == "Expected" else "text"),
                Cell(change, tone="warning" if change in _FLAGS else "muted"), Cell(item.observed)]

    def _filter(self, *_):
        query = self.search.text().strip().casefold()
        mode = self.filter.value
        rows = []
        for item in self.items:
            history = self._history(item)
            flags = latest_changes(history) & _FLAGS
            review = item.state in _REVIEW or flags
            if mode not in (_ALL, item.state, *flags) and not (mode == "Review" and review):
                continue
            terms = (name(item.switch), item.interface.port, item.interface.description, item.observed,
                     item.expected, item.source, item.state, trend(history))
            if not query or query in " ".join(terms).casefold():
                rows.append(item)
        baseline = self.space.baseline_name or "No known-good poll selected"
        self.summary.setText(f"{len(rows):,} of {len(self.items):,} ports   ·   {baseline}   ·   Port expectations take priority")
        self.table.show_items(rows)
        if rows and not self.table.selection() and not self.watch:
            self.table.select(rows[0])

    def _inspect(self, item):
        selected = self.table.selection()
        self.expect.setEnabled(bool(item and not self.watch and self._unique(item)))
        pane = QWidget()
        if item:
            pane.setLayout(_detail(item, self._history(item)))
        else:
            text = (f"{len(selected)} ports selected. Choose one to see its evidence." if selected else
                    "Select a port to see its evidence." if self.table.items else "No ports match this filter.")
            pane.setLayout(column(Label(text, wrap=True), None))
        self.detail.setWidget(pane)
        if not self.watch:
            target, reason = self._target(selected)
            self.scope.setText(reason)
            for button in (self.read, self.start):
                button.setEnabled(target is not None)
                button.set_tip(reason)

    def _target(self, chosen):
        if not chosen or len(chosen) > MAX_PORTS or any(i.switch is not chosen[0].switch for i in chosen):
            return None, "Choose one to four ports on the same switch."
        switch = chosen[0].switch
        scope = f"{name(switch)}  ·  {', '.join(i.interface.port for i in chosen)}"
        if self.site is not self.space.results or self.space.opened:
            return None, scope
        target = self.space.counter_target(switch)
        if not target:
            return None, "Poll this switch over SSH with the current address and login first."
        if any(not self._unique(i) or not counter_command(target[1], i.interface.port) for i in chosen):
            return None, "Choose supported physical ports with unambiguous names."
        return target, f"SSH  ·  {scope}"

    def _choose(self):
        result = self.window()._choose_poll("Choose a known-good poll")
        if result and self.site is self.space.results:
            self.space.port_baseline, self.space.baseline_name = result
            self._assess()

    def _clear(self):
        self.space.port_baseline, self.space.baseline_name = None, ""
        self._assess()

    def _expect(self):
        item, = self.table.selection()
        form = Expectation(self.window(), item)
        replacement = form.run(form.speed)
        if replacement is not None and self.site is self.space.results:
            keep = [e for e in item.switch.expectations if port_key(e.port, item.switch) != form.key]
            item.switch.expectations = keep + replacement
            self.space.unsaved = self.space.at_risk = True
            self._assess()

    def _start(self, once):
        chosen = self.table.selection()
        target, reason = self._target(chosen)
        if not target or self.watch:
            return
        self.active = chosen[0].switch
        self.target = target
        self.run_data = CounterRun()
        self.messages = SimpleQueue()
        self.watch = CounterWatch(*target, [item.interface.port for item in chosen], once)
        self.worker = Thread(target=self._run, name="PiNT counter check")
        self.deadline = monotonic() + WATCH_SECONDS
        self.scope.setText(reason)
        for widget in (self.read, self.start, self.expect, self.baseline, self.clear, self.search, self.filter):
            widget.setEnabled(False)
        self.stop.show()
        self.stop.setFocus()
        try:
            self.worker.start()
        except RuntimeError:
            self._finish("Could not start the counter check.")
            return
        self.timer.start()
        self.space.stop_counter_check = self.stop_watch
        self._tick()

    def _run(self):
        try:
            self.messages.put(self.watch.run(self.messages.put))
        except Exception:
            self.messages.put("Could not complete the counter check.")

    def _tick(self):
        if not self.watch:
            return
        if self.site is not self.space.results or self.space.counter_target(self.active) != self.target:
            self.stop_watch()
            self.close_with()
            return
        self._drain()
        if self.watch:
            left = max(0, ceil(self.deadline - monotonic()))
            self.status.setText(f"Read-only SSH  ·  {left} s left  ·  {len(self.run_data.samples)} readings  ·  Stop at any time")

    def _drain(self):
        while True:
            try:
                message = self.messages.get_nowait()
            except Empty:
                return
            if isinstance(message, str):
                self.worker.join()
                self._finish(message)
                return
            if not self.run_data.samples:
                self.active.counter_runs.append(self.run_data)
                del self.active.counter_runs[:-MAX_RUNS]
                self.space.unsaved = self.space.at_risk = True
            self.run_data.samples.append(message)
            self._refresh()

    def _finish(self, outcome):
        self.timer.stop()
        self.space.stop_counter_check = None
        self.run_data.outcome = outcome
        self.worker = self.watch = self.target = None
        self.status.setText(outcome)
        self.stop.hide()
        for widget in (self.search, self.filter, self.baseline, self.clear):
            widget.setEnabled(True)
        self._filter()

    def stop_watch(self):
        if self.watch:
            self.timer.stop()
            self.watch.cancel()
            self.worker.join()
            if self.site is self.space.results and self.space.counter_target(self.active) == self.target:
                self._drain()
            else:
                self._finish("Site or login changed. Counter check stopped.")

    def close_with(self, result=None):
        self.stop_watch()
        super().close_with(result)

    def closeEvent(self, event):
        self.close_with()
        super().closeEvent(event)
