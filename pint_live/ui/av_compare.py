"""Review one AV difference at a time, with its original scope and poll times."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from pint_live.av.comparison import compare_av, vlan_scope
from pint_live.av.differences import CATEGORIES, CONFIG, GAP, MEMBERS, OBSERVED
from pint_live.models import ParsedSwitchData
from pint_live.ui.dialogs import Form
from pint_live.ui.table import Cell, Column, Table
from pint_live.ui.widgets import SEMIBOLD, ElidedLabel, Label, Segmented, column, row, rule, scrolling

_EXPLANATIONS = {
    CONFIG: "Reported settings and policy assessments. An inherited policy can have local overrides.",
    OBSERVED: "Operational readings at the time of each poll. Check the configured values separately.",
    MEMBERS: "Group snapshots by VLAN. A port can serve several receivers. Membership cannot prove delivery.",
    GAP: "Missing or uncertain evidence, including gaps in both polls. These rows do not count as changes.",
}
_EMPTY = {
    CONFIG: "No differences in comparable settings",
    OBSERVED: "No differences in comparable observations",
    MEMBERS: "No differences in comparable group snapshots",
    GAP: "No additional coverage notes",
}


def _cell(text):
    parts = text.splitlines()
    return Cell(parts[0] if parts else "", badge=f"+{len(parts) - 1}" if len(parts) > 1 else "",
                every=parts if len(parts) > 1 else [])


def _cells(item):
    d = item.delta
    return [Cell(item.name, strong=True), Cell(d.scope), Cell(d.field, tone="warning" if d.kind == GAP else "text"),
            _cell(d.before), _cell(d.after)]


def _stamp(value):
    return value.isoformat(sep=" ", timespec="seconds") if value.tzinfo else (
        value.isoformat(sep=" ", timespec="seconds") + " (offset unknown)")


def _side(label, poll):
    return ElidedLabel(f"{label}   {_stamp(poll.taken_at)}   ·   {vlan_scope(poll)}   ·   v{poll.app_version}", 12)


def _evidence(label, value, record):
    parts = [Label(label, 12, SEMIBOLD, "muted"), Label(value, wrap=True, selectable=True)]
    if isinstance(record, ParsedSwitchData):
        source = " · ".join(filter(None, (record.hostname, record.host, record.av.vendor)))
        parts.append(Label(f"{source}\n{_stamp(record.polled_at)}", 12, tone="muted", wrap=True, selectable=True))
    return column(*parts, spacing=4)


class AVComparison(Form):
    def __init__(self, window, comparison):
        review = compare_av(comparison)
        self.categories = {kind: review.category(kind) for kind in CATEGORIES}
        first = next((kind for kind in CATEGORIES if self.categories[kind]), CONFIG)
        self.limited = review.limited
        self.tabs = Segmented([(kind, kind) for kind in CATEGORIES], first, "AV evidence")
        self.tabs.set_counts({kind: len(items) for kind, items in self.categories.items()})
        self.tabs.changed.connect(self._show)
        self.explanation = Label(size=12, tone="muted", wrap=True)
        self.table = Table([
            Column("Switch", 84, 126, share=1), Column("Scope", 96, 136),
            Column("Reading", 126, 164, share=1), Column("Before", 104, 165, share=2),
            Column("After", 104, 165, share=2),
        ], _cells, "AV readings")
        self.table.picked.connect(self._inspect)
        self.details = scrolling(QWidget())
        self.details.setFixedWidth(320)
        self.empty = Label(wrap=True, tone="muted")
        self.empty.setAlignment(Qt.AlignCenter)
        body = row(self.table, self.empty, self.details, spacing=16)
        body.setStretch(0, 1)
        body.setStretch(1, 1)
        times = row(_side("Before", review.before), _side("After", review.after), spacing=20)
        times.setStretch(0, 1)
        times.setStretch(1, 1)
        self.area = QWidget()
        layout = column(times, row(self.tabs, None), self.explanation, rule(), body, spacing=10)
        layout.setStretch(4, 1)
        self.area.setLayout(layout)
        self.area.setFixedHeight(min(620, window.height() - 180))
        super().__init__(window, "AV comparison", "", self.area, width=min(1250, window.width() - 48),
                         action="Done", cancel="")
        self._show(first)

    def resizeEvent(self, event):
        self.panel.setFixedWidth(min(1250, self.width() - 48))
        self.area.setFixedHeight(min(620, self.height() - 180))
        super().resizeEvent(event)

    def _show(self, kind):
        items = self.categories[kind]
        any_changes = any(self.categories[k] for k in (CONFIG, OBSERVED, MEMBERS))
        note = _EXPLANATIONS[kind]
        if self.limited:
            note = "Partial comparison. Check Coverage for the limit. " + note
        elif not any_changes:
            note = "No AV changes established. " + note
        self.explanation.setText(note)
        self.empty.setText(_EMPTY[kind])
        self.empty.setVisible(not items)
        self.table.setVisible(bool(items))
        self.table.show_items(items)
        if items:
            self.table.select(items[0])
            self.table.scrollToTop()
        else:
            self.details.hide()

    def _inspect(self, item):
        self.details.setVisible(item is not None)
        if item is None:
            return
        d = item.delta
        parts = [
            Label(d.field, 16, SEMIBOLD, wrap=True),
            Label(f"{item.name}  ·  {d.scope}", 12, tone="muted", wrap=True, selectable=True),
            rule(),
        ]
        if d.kind == MEMBERS:
            parts.append(Label(d.detail, 13, SEMIBOLD, "accent", wrap=True, selectable=True))
        parts.extend([_evidence("Before", d.before, item.earlier), _evidence("After", d.after, item.later)])
        if d.detail and d.kind != MEMBERS:
            parts.append(Label(d.detail, 12, tone="muted", wrap=True, selectable=True))
        parts.extend([rule(), column(Label("Next check", 12, SEMIBOLD, "accent"),
                                     Label(d.next_check, wrap=True, selectable=True), spacing=4)])
        content = QWidget()
        content.setLayout(column(*parts, None, spacing=10, margins=(6, 6, 12, 12)))
        self.details.setWidget(content)
        self.details.verticalScrollBar().setValue(0)
