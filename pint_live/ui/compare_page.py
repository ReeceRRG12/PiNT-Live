"""What changed between two polls, in inventory lists and optional AV evidence."""

from __future__ import annotations

import os
from collections import Counter
from dataclasses import dataclass

from PySide6.QtWidgets import QSizePolicy, QStackedWidget, QWidget

from pint_live.av.comparison import has_av
from pint_live.compare import (
    COMPARED, NOTHING, ONLY_AFTER, ONLY_BEFORE, UNKNOWN, Change, Comparison, PortChange, SwitchComparison,
)
from pint_live.models import Poll
from pint_live.ui import theme
from pint_live.ui.av_compare import AVComparison
from pint_live.ui.table import Cell, Column, Group, Table
from pint_live.ui.widgets import (
    SEMIBOLD, Banner, Button, Card, Details, EmptyState, IconLabel, Label, Segmented, column, facts,
    row, rule, section,
)
from pint_live.ui.wording import count, switches, when

PORTS, MACS, SWITCHES = "ports", "macs", "switches"
COLUMNS = {
    PORTS: [
        Column("Port", 100, 130), Column("Change", 116, 140), Column("Before", 150, 230, share=2),
        Column("After", 150, 230, share=2), Column("Description", 110, 170, share=1, drop=1),
    ],
    MACS: [
        Column("Port", 100, 130), Column("MACs gone", 170, 260, share=2), Column("New MACs", 170, 260, share=2),
        Column("Description", 110, 170, share=1, drop=1),
    ],
    SWITCHES: [Column("Switch", 180, 250), Column("Result", 120, 150), Column("Details", 260, 440, share=1)],
}
# Switches that could not be compared come first, so they are not missed.
_STATUS_ORDER = [UNKNOWN, ONLY_BEFORE, ONLY_AFTER, COMPARED]
_EMPTY = {PORTS: "No port changes found", MACS: "No ports differ only by MAC address", SWITCHES: ""}


@dataclass
class ChangeRow:
    """One difference on one port."""
    switch: SwitchComparison
    port: PortChange
    change: Change
    first: bool = True      # a port's later rows do not repeat its name


class ComparePage(QWidget):
    def __init__(self, *, choose, open_poll):
        super().__init__()
        self.setObjectName("page")
        self._comparison: Comparison | None = None
        self.choose_button = Button("Compare with…", "open", on_click=choose, tip_text="Choose a saved poll to compare with the results on screen")
        header = row(
            column(Label("Compare", 22, SEMIBOLD), Label("What changed between two polls", tone="muted"), spacing=2),
            self.choose_button,
        )
        header.setStretch(0, 1)

        self.before, self.after = _Side("Before"), _Side("After")
        sides = row(self.before, IconLabel("arrow", "muted", 20), self.after, spacing=14)
        self.banner = Banner()
        self.lists = Segmented([(PORTS, "Port changes"), (MACS, "MAC only"), (SWITCHES, "Switches")], PORTS, "List")
        self.lists.changed.connect(self._show_list)
        self.av_button = Button("AV comparison", on_click=self._av,
                                tip_text="Compare IGMP, QoS and group snapshots or review gaps")

        self.tables = {
            PORTS: Table(COLUMNS[PORTS], _change_cells, "Port changes"),
            MACS: Table(COLUMNS[MACS], _mac_cells, "Ports where only MAC addresses changed"),
            SWITCHES: Table(COLUMNS[SWITCHES], _switch_cells, "Switches compared"),
        }
        self._stack = QStackedWidget()
        for kind, table in self.tables.items():
            self._stack.addWidget(table)
            table.picked.connect(lambda item, kind=kind: self._inspect(kind, item))
        self._nothing = EmptyState("check", "", "")
        self._stack.addWidget(self._nothing)
        self._caption = Label(size=12, tone="muted")
        frame = Card(column(self._stack, rule(), row(self._caption, None, margins=(14, 7, 14, 8)), spacing=0, margins=(1, 1, 1, 0)))
        self.details = Details(lambda: self.tables[self.lists.value].clearSelection())
        body = row(frame, self.details, spacing=12)
        self._full = QWidget()
        self._full.setLayout(column(sides, self.banner, row(self.lists, None, self.av_button), body, spacing=14))
        self._full.layout().setStretch(3, 1)

        self.empty_button = Button("Choose a saved poll…", "open", "primary", on_click=choose)
        self._ready = EmptyState(
            "compare", "See what changed",
            "Choose a saved poll to compare with the results on screen, whichever came first. You will see "
            "every link, VLAN, speed, LAG, neighbour and description that differs.", self.empty_button,
        )
        self.open_button = Button("Open a saved poll…", "open", on_click=open_poll)
        self._no_results = EmptyState(
            "compare", "Nothing to compare yet",
            "Poll your switches or open a saved poll first. Then choose another to compare it with.", self.open_button,
        )
        layout = column(header, self._full, self._ready, self._no_results, spacing=16, margins=theme.PAGE)
        for place in (1, 2, 3):
            layout.setStretch(place, 1)
        self.setLayout(layout)
        self.reset(False)

    @property
    def main(self) -> QWidget:
        return self._stack.currentWidget()

    def reset(self, has_results: bool) -> None:
        """Forget the last comparison, because the results on screen have changed."""
        self._comparison = None
        self._full.hide()
        self._ready.setVisible(has_results)
        self._no_results.setVisible(not has_results)
        self.choose_button.hide()

    def _av(self):
        if self._comparison is not None:
            form = AVComparison(self.window(), self._comparison)
            form.run(form.table if form.table.items else form.accept_button)

    def show_comparison(self, comparison: Comparison) -> None:
        self._comparison = comparison
        self.av_button.setVisible(has_av(comparison.before) or has_av(comparison.after))
        self.before.show_poll(comparison.before)
        self.after.show_poll(comparison.after)
        warnings = comparison_warnings(comparison)
        self.banner.show_text("\n".join(warnings)) if warnings else self.banner.hide()
        found = comparison.switches
        for table in self.tables.values():
            table.keep_closed(())
        self.tables[PORTS].show_groups([
            _group(switch, [
                ChangeRow(switch, port, change, first=index == 0)
                for port in switch.changed for index, change in enumerate(port_changes(port))
            ], _port_count(switch.changed))
            for switch in found if switch.changed
        ])
        self.tables[MACS].show_groups([
            _group(switch, list(switch.mac_only), _port_count(switch.mac_only))
            for switch in found if switch.mac_only
        ])
        self.tables[SWITCHES].show_items(sorted(found, key=lambda item: _STATUS_ORDER.index(item.status)))
        self.lists.set_counts({
            PORTS: sum(len(switch.changed) for switch in found),
            MACS: sum(len(switch.mac_only) for switch in found), SWITCHES: len(found),
        })
        for table in self.tables.values():
            table.clearSelection()
            table.scrollToTop()
        self.lists.set_value(PORTS)
        self._show_list(PORTS)
        self._ready.hide()
        self._no_results.hide()
        self._full.show()
        self.choose_button.show()

    def _show_list(self, kind: str) -> None:
        table = self.tables[kind]
        if table.items:
            self._stack.setCurrentWidget(table)
        else:
            self._nothing.title.setText(_EMPTY[kind])
            self._stack.setCurrentWidget(self._nothing)
        self._caption.setText(summary(kind, self._comparison.switches))
        chosen = table.selection()
        self._inspect(kind, chosen[0] if chosen else None)

    def _inspect(self, kind: str, item) -> None:
        if kind != self.lists.value:
            return
        showing = item is not None and not isinstance(item, Group)
        self.tables[kind].set_compact(showing)
        self.details.setVisible(showing)
        if not showing:
            return
        if kind == SWITCHES:
            notes = "\n".join(item.notes) or ("Nothing else to note" if item.status == COMPARED else "")
            changes = ("Ports", f"{len(item.changed):,} changed" if item.changed else "")
            if any(port.is_lag for port in item.changed):
                changes = ("Changed", _port_count(item.changed))
            self.details.show_parts(item.name, item.host if item.host != item.name else "", [
                facts([("Result", item.status), changes,
                       ("MAC only", _port_count(item.mac_only) if item.mac_only else "")]),
                section("Notes", Label(notes, wrap=True, selectable=True)),
            ])
            return
        port, switch = (item.port, item.switch) if kind == PORTS else (item, self._switch_of(item))
        parts = [facts([("Description", port.description)])] if port.description else []
        parts += [section(change.kind, facts([("Before", change.before), ("After", change.after)])) for change in port.changes]
        for title, macs in (("MACs gone", port.macs_gone), ("New MACs", port.macs_new)):
            if macs:
                parts.append(section(f"{title} ({len(macs):,})", Label("\n".join(macs), 12, mono=True, selectable=True)))
        self.details.show_parts(port.port, switch_label(switch), parts)

    def _switch_of(self, port: PortChange) -> SwitchComparison:
        return next(switch for switch in self._comparison.switches if any(item is port for item in switch.mac_only))


class _Side(Card):
    """One of the two polls being compared."""

    def __init__(self, name: str):
        self._time = Label(size=15, weight=SEMIBOLD)
        self._size = Label(size=12, tone="muted")
        super().__init__(column(Label(name, 12, tone="muted"), row(self._time, None, self._size), spacing=3, margins=(16, 11, 16, 12)))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def show_poll(self, poll: Poll) -> None:
        self._time.setText(when(poll.taken_at))
        self._size.setText(switches(len(poll.switches)))


def _port_count(rows: list[PortChange]) -> str:
    lags = sum(row.is_lag for row in rows)
    ports = len(rows) - lags
    return " and ".join(count(n, label) for n, label in [(ports, "port"), (lags, "LAG")] if n)


def _group(switch: SwitchComparison, rows: list, total: str) -> Group:
    return Group(
        key=id(switch), title=switch.name, notes=[switch.host] if switch.host != switch.name else [],
        counts=[(total, "muted")], rows=rows, item=switch,
    )


# ── Cells ──────────────────────────────────────────────────────────────────

def _show_difference(before: str, after: str) -> tuple[str, str]:
    """Lead with what differs, because a table cell shows only the start of a long value."""
    sides = [text.split(", ") for text in (before, after)]
    first = [sorted(side, key=lambda part: part in other) for side, other in (sides, sides[::-1])]
    result = [", ".join(side) for side in first]
    shared = len(os.path.commonprefix([side[0] for side in first]))
    if shared > 24 and all(len(side[0]) > shared for side in first):
        start = first[0][0].rfind(" ", 0, shared) + 1
        if start:
            result = ["… " + text[start:] for text in result]
    return result[0], result[1]


def _change_cells(item: ChangeRow) -> list[Cell]:
    change = item.change
    before, after = (_show_difference(change.before, change.after) if change.kind == "Neighbour"
                     else (change.before, change.after))
    came_up = change.kind == "Link" and change.after.casefold() == "up"
    lost = change.after == "Not present" or change.kind == "Link" and change.before.casefold() == "up"
    tone = "success" if came_up else "danger" if lost else "text"
    return [
        Cell(item.port.port if item.first else "", strong=True), Cell(change.kind),
        # Copying gives the whole value, not only the part that differs.
        Cell(before, tone="muted", every=[change.before]), Cell(after, tone=tone, every=[change.after]),
        Cell(item.port.description if item.first else "", tone="muted"),
    ]


def _mac_cells(port: PortChange) -> list[Cell]:
    return [Cell(port.port, strong=True), _macs(port.macs_gone), _macs(port.macs_new), Cell(port.description, tone="muted")]


def _macs(macs: list[str]) -> Cell:
    if not macs:
        return Cell(NOTHING, tone="faint")
    return Cell(macs[0], badge=f"+{len(macs) - 1}" if len(macs) > 1 else "", mono=True, every=list(macs))


def _switch_cells(switch: SwitchComparison) -> list[Cell]:
    unsure = switch.status in (UNKNOWN, ONLY_BEFORE)
    return [
        Cell(switch.name, switch.host if switch.host != switch.name else "", strong=True),
        Cell(switch.status, tone="warning" if unsure else "text", icon="warning" if unsure else ""),
        Cell(switch_details(switch), tone="muted"),
    ]


# ── Wording ────────────────────────────────────────────────────────────────

def switch_label(switch: SwitchComparison) -> str:
    return switch.name if switch.name == switch.host else f"{switch.name}  ·  {switch.host}"


def switch_details(switch: SwitchComparison) -> str:
    details = list(switch.notes)
    if switch.status == COMPARED:
        changed = count(len(switch.changed), "port change")
        if any(port.is_lag for port in switch.changed):
            changed = f"{_port_count(switch.changed)} changed"
        details.insert(0, (
            f"{changed}, {len(switch.mac_only):,} MAC only" if switch.changed or switch.mac_only else "No changes"
        ))
    return ". ".join(details)


def port_changes(port: PortChange) -> list[Change]:
    """Every difference on the port, ending with any MACs that moved with it."""
    rows = list(port.changes)
    if port.macs_gone or port.macs_new:
        rows.append(Change(
            "MACs", f"{len(port.macs_gone):,} gone" if port.macs_gone else NOTHING,
            f"{len(port.macs_new):,} new" if port.macs_new else NOTHING,
        ))
    return rows


def summary(kind: str, found: list[SwitchComparison]) -> str:
    if kind == MACS:
        return "MAC tables age out, so a quiet device can look gone without having moved."
    if kind == SWITCHES:
        compared = sum(switch.status == COMPARED for switch in found)
        return f"{compared:,} of {switches(len(found))} compared"
    ports = [port for switch in found for port in switch.changed]
    total = sum(switch.port_count for switch in found)
    # A port with several changes counts once under each kind.
    kinds = Counter(
        kind for port in ports
        for kind in {"VLAN" if "VLAN" in change.kind else change.kind for change in port.changes}
    )
    lags = sum(port.is_lag for port in ports)
    totals = [f"{len(ports) - lags:,} of {count(total, 'port')} changed"]
    if lags:
        totals.append(f"{count(lags, 'LAG')} changed")
    return "  ·  ".join(totals + [f"{kind} {number:,}" for kind, number in kinds.most_common()])


def comparison_warnings(comparison: Comparison) -> list[str]:
    """Reasons not to read the lists as the whole picture."""
    before, after = comparison.before, comparison.after
    by_status: dict[str, list[SwitchComparison]] = {}
    for switch in comparison.switches:
        by_status.setdefault(switch.status, []).append(switch)
    warnings = []
    unknown = by_status.get(UNKNOWN, [])
    if unknown:
        names = ", ".join(switch.name for switch in unknown[:3])
        more = f" and {len(unknown) - 3:,} more" if len(unknown) > 3 else ""
        warnings.append(f"{switches(len(unknown))} unknown: {names}{more}. The Switches list says why.")
    if not by_status.get(COMPARED) and not unknown:
        warnings.append("No switch is in both polls. Check that you chose the right file.")
    elif by_status.get(ONLY_BEFORE):
        warnings.append(f"{switches(len(by_status[ONLY_BEFORE]))} polled before but not after.")
    if before.taken_at == after.taken_at:
        warnings.append("Both polls started at the same moment, so you may have chosen the same poll twice.")
    if before.app_version != after.app_version:
        warnings.append(
            f"Polled with different versions of PiNT Live ({before.app_version} and "
            f"{after.app_version}), so some differences may come from the app.")
    return warnings
