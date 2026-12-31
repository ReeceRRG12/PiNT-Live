"""Choose AV scope before polling, then inspect the same findings sent to Excel."""

from collections import Counter

from PySide6.QtWidgets import QWidget

from pint_live.av.report import FAULT, OBS, UNKNOWN, vlan_ids
from pint_live.ui.dialogs import Form
from pint_live.ui.table import Cell, Column, Table
from pint_live.ui.widgets import (
    SEMIBOLD, ElidedLabel, Field, Label, SearchField, Segmented, column, facts, row, rule, scrolling,
)
from pint_live.ui.wording import switches


class AvScope(Form):
    def __init__(self, window, count, everything=False):
        chosen = f"{switches(count)} in the list" if everything else f"{switches(count)} selected"
        self.vlans = Field("For example, 20, 30", "AV VLANs")
        self.expected = Field("All", "VLANs expecting an active querier")
        super().__init__(
            window, "AV poll",
            f"Read IGMP and QoS on the {chosen}. Live uses show commands only. "
            "It never connects to a discovered neighbour.",
            Label("AV VLANs", weight=SEMIBOLD), self.vlans,
            Label("Expect an active querier on", weight=SEMIBOLD), self.expected,
            Label("Leave blank for all AV VLANs, enter a subset or type none. "
                  "Live checks both ends of a link when it can identify them in this poll.",
                  12, tone="muted", wrap=True),
            action=f"Poll {switches(count)}", width=500,
        )

    def accept(self):
        try:
            vlans = vlan_ids(self.vlans.text())
        except ValueError as error:
            return self.refuse(str(error), self.vlans)
        text = self.expected.text().strip().casefold()
        try:
            if text in ("", "all"):
                expected = vlans
            else:
                expected = () if text == "none" else vlan_ids(text)
        except ValueError as error:
            return self.refuse(str(error), self.expected)
        if not set(expected).issubset(vlans):
            return self.refuse("Choose only VLANs in the AV list above.", self.expected)
        self.close_with((vlans, expected))


def _cells(finding):
    tone = {FAULT: "danger", UNKNOWN: "warning", OBS: "muted"}[finding.level]
    return [
        Cell(finding.level, tone=tone, strong=True), Cell(finding.check, strong=True),
        Cell(finding.vlan, mono=True), Cell(finding.where.replace("\n", " · ")),
    ]


class AvFindings(Form):
    def __init__(self, window, poll, findings):
        self.findings = findings
        counts = Counter(f.level for f in findings)
        self.level = Segmented([("All", "All"), (FAULT, "Suspected faults"), (UNKNOWN, "Unknown"),
                                (OBS, "Observations")], "All", "Assessment")
        self.level.set_counts({"All": len(findings), **{key: counts[key] for key in (FAULT, UNKNOWN, OBS)}})
        self.search = SearchField("Switch, VLAN or policy", "Search AV findings")
        self.table = Table([
            Column("Assessment", 136, 144), Column("Check", 175, 222), Column("VLAN", 64, 84),
            Column("Switches and ports", 180, 320, share=1),
        ], _cells, "AV findings")
        self.detail = scrolling(QWidget())
        area = QWidget()
        body = column(
            row(self.level, self.search, spacing=12), self.table, rule(), self.detail, spacing=10,
        )
        body.setStretch(1, 5)
        body.setStretch(3, 4)
        area.setLayout(body)
        self.area = area
        area.setFixedHeight(min(620, window.height() - 216))
        subtitle = (f"AV VLANs {', '.join(poll.av_vlans)}    ·    "
                    f"Querier expected on {', '.join(poll.expect_querier) or 'none'}")
        super().__init__(
            window, "AV findings", "", ElidedLabel(subtitle, tone="muted"), area,
            width=min(1040, window.width() - 56), action="Done", cancel="",
        )
        self.level.changed.connect(self._fill)
        self.search.searched.connect(self._fill)
        self.table.picked.connect(self._inspect)
        self._fill()

    def resizeEvent(self, event):
        self.panel.setFixedWidth(min(1040, self.width() - 56))
        self.area.setFixedHeight(min(620, self.height() - 216))
        super().resizeEvent(event)

    def _fill(self):
        query = self.search.text().strip().casefold()
        shown = [f for f in self.findings if self.level.value in ("All", f.level)
                 and query in " ".join(f.values).casefold()]
        self.table.show_items(shown)
        if shown:
            self.table.select(shown[0])
        else:
            self._inspect(None)

    def _inspect(self, finding):
        body = QWidget()
        if finding:
            parts = facts([
                ("Switches and ports", finding.where), ("Evidence", finding.evidence),
                ("Why it matters for AV", finding.impact), ("Next check", finding.next_check),
            ])
        else:
            parts = Label("No matching findings" if not self.table.items else "Select a finding to see the evidence.",
                          tone="muted")
        body.setLayout(column(parts, None, margins=(4, 6, 12, 6)))
        body.setObjectName("scroll")
        self.detail.setWidget(body)
        self.detail.verticalScrollBar().setValue(0)
