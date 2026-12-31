"""The list of switches to poll, the login they share, and how each one is getting on."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QSizePolicy, QStackedWidget, QWidget

from pint_live.core.polling import Stage
from pint_live.core.workspace import DEFAULT_VENDOR, MOST_AT_ONCE, PROTOCOLS, Switch, Workspace
from pint_live.ui import dialogs, theme
from pint_live.ui.table import Cell, Column, Table
from pint_live.ui.widgets import (
    SEMIBOLD, Button, Card, EmptyState, Field, Label, PasswordField, Segmented, Select, Stepper, Toggle,
    column, row, rule,
)
from pint_live.ui.wording import switches
from pint_live.vendors import REGISTRY as VENDORS

COLUMNS = [
    Column("Switch", 170, 230, share=2),
    Column("Vendor", 90, 120),
    Column("Login", 90, 130, share=1),
    Column("Status", 240, 380, share=4),
]
WAITING, NOT_REACHED = "waiting", "not reached"

_STATUS = {
    WAITING: ("", "faint", "Waiting"),
    NOT_REACHED: ("info", "muted", "Stopped before it was read"),
    Stage.CONNECTING: ("spinner", "text", "Connecting…"),
    Stage.COLLECTING: ("spinner", "text", "Reading…"),
    Stage.COLLECTED: ("check", "success", ""),
    Stage.INCOMPLETE: ("warning", "warning", ""),
    Stage.FAILED: ("error", "danger", ""),
}


class SwitchesPage(QWidget):
    changed = Signal()      # the list or a login changed

    def __init__(self, space: Workspace, *, poll, retry, stop, open_poll, say):
        super().__init__()
        self.setObjectName("page")
        self._space, self._say = space, say
        self._polling = False
        self._status: dict[str, tuple] = {}     # row id -> (stage, detail)
        self._as_polled: dict[str, tuple] = {}  # row id -> the address and vendor that status is for

        self.subtitle = Label(tone="muted")
        self.retry_button = Button("Retry", "retry", on_click=retry)
        self.poll_button = Button("Poll switches", "play", "primary", on_click=poll, icon_size=15)
        self.av_button = Button("AV poll…", on_click=lambda: poll(av=True),
                                tip_text="Collect IGMP and QoS for your AV VLANs. Select switches to poll only those")
        self.stop_button = Button("Stop", "stop", "danger", on_click=stop, icon_size=15)
        header = row(
            column(Label("Switches", 22, SEMIBOLD), self.subtitle, spacing=2), self.retry_button,
            self.av_button, self.stop_button, self.poll_button,
        )
        header.setStretch(0, 1)

        self.username = Field("For example, admin", "Shared username")
        self.password = PasswordField("Shared password", "Shared password")
        self.enable_password = PasswordField("Optional", "Shared enable password")
        self.enable_password.textChanged.connect(self._login_changed)
        self.username.textChanged.connect(self._login_changed)
        self.password.textChanged.connect(self._login_changed)
        self.protocol = Segmented([(name, name) for name in PROTOCOLS], space.protocol, "Connection")
        self.protocol.changed.connect(self._choose_protocol)
        self.at_once = Stepper(space.at_once, 1, MOST_AT_ONCE, "Switches at once")
        self.at_once.changed.connect(lambda value: setattr(space, "at_once", value))
        settings = row(
            _named("Shared username", self.username), _named("Shared password", self.password),
            _named("Enable password", self.enable_password), 8,
            _named("Connection", self.protocol), 8, _named("Switches at once", self.at_once),
            spacing=12, margins=(18, 14, 18, 16),
        )
        settings.setStretch(0, 1)
        settings.setStretch(1, 1)
        settings.setStretch(2, 1)

        self.entry = Field("Add addresses or host names, one per line", "Add switches", "plus")
        self.entry.setMaxLength(1_000_000)      # Qt stops at 32,767, which a long list can pass
        self.entry.returnPressed.connect(self.add)
        self.entry.textChanged.connect(lambda text: self.add_button.setEnabled(bool(text.strip())))
        self.vendor = Select(list(VENDORS), DEFAULT_VENDOR, "Vendor for new switches")
        self.vendor.setFixedWidth(128)
        self.add_button = Button("Add", on_click=self.add)
        self.add_button.setEnabled(False)
        self.power = Toggle("Include PoE in the next poll")
        self.power.setToolTip("Include up to two read-only power commands per switch in the next poll and its retries.")
        self.fibre = Toggle("Include Fibre health in the next poll")
        self.fibre.setToolTip("Read optical diagnostics and module types in the next poll and its retries. "
                              "Up to two read-only commands per switch.")
        adding = row(self.entry, self.vendor, self.add_button, 8, Label("Include PoE"), self.power,
                     Label("Fibre"), self.fibre,
                     spacing=10, margins=(14, 14, 14, 14))
        adding.setStretch(0, 1)

        self.table = Table(COLUMNS, self._cells, "Switches", several=True)
        self.table.actions_for = lambda switch: [
            ("edit", "Edit switch", lambda: self.edit(switch)), ("trash", "Remove switch", lambda: self.remove([switch])),
        ]
        self.table.picked.connect(lambda _: self._show_selection())
        self.table.opened.connect(self.edit)
        self.table.installEventFilter(self)
        self.open_button = Button("Open a saved poll…", "open", on_click=open_poll)
        empty = EmptyState(
            "switches", "Add your switches",
            "Paste their addresses above, one per line or separated by commas. PiNT Live logs in and reads "
            "ports, VLANs, MAC addresses and neighbours. It never changes a switch's configuration.",
            self.open_button,
        )
        self._stack = QStackedWidget()
        self._stack.addWidget(self.table)
        self._stack.addWidget(empty)

        self._chosen = Label(size=12, tone="muted")
        self._set_vendor = Select(list(VENDORS), "Vendor", "Set vendor")
        self._set_vendor.changed.connect(self._change_vendor)
        self._bulk = QWidget()
        self._bulk.setLayout(row(
            self._set_vendor, Button("Set login…", "key", on_click=self._change_login),
            Button("Remove", "trash", on_click=lambda: self.remove(self.table.selection())), spacing=8,
        ))
        footer = row(self._chosen, None, self._bulk, margins=(14, 8, 10, 8))
        self._footer = QWidget()
        self._footer.setLayout(column(rule(), footer, spacing=0))
        frame = Card(column(adding, rule(), self._stack, self._footer, spacing=0, margins=(1, 1, 1, 1)))
        frame.layout().setStretch(2, 1)

        layout = column(header, Card(settings), frame, spacing=16, margins=theme.PAGE)
        layout.setStretch(2, 1)
        self.setLayout(layout)
        self.refresh()

    @property
    def main(self) -> QWidget:
        return self.table if self._space.switches else self.entry

    # ── Editing the list ───────────────────────────────────────────────────

    def add(self) -> None:
        text = self.entry.text()
        added = self._space.add(text, self.vendor.value)
        if added:
            self.entry.clear()
            self._say(f"Added {switches(len(added))}")
            self.refresh()
            self.table.scrollToBottom()
        elif text.strip():
            self._say("Already in the list", icon="info")

    def edit(self, switch: Switch) -> None:
        form = dialogs.EditSwitch(self.window(), self._space, switch)
        if form.run(form.host):
            self.refresh()

    def remove(self, chosen: list[Switch]) -> None:
        if not chosen:
            return
        places = [(place, switch) for place, switch in enumerate(self._space.switches) if switch in chosen]
        self._space.remove(chosen)
        self.refresh()
        self._say(f"Removed {switches(len(chosen))}", "Undo", lambda: self._put_back(places))

    def _put_back(self, places: list[tuple[int, Switch]]) -> None:
        for place, switch in places:
            if not self._space.is_listed(switch.host, besides=switch):      # another may have its address by now
                self._space.switches.insert(place, switch)
        self.refresh()

    def _change_vendor(self, vendor: str) -> None:
        for switch in self.table.selection():
            switch.vendor = vendor
        self.refresh()

    def _change_login(self) -> None:
        chosen = self.table.selection()
        if len(chosen) == 1:
            return self.edit(chosen[0])
        form = dialogs.SetLogin(self.window(), chosen)
        if form.run(form.username):
            self.refresh()

    def _login_changed(self) -> None:
        self._space.enable_password = self.enable_password.text()
        self._space.username, self._space.password = self.username.text().strip(), self.password.text()
        self.refresh()

    def _choose_protocol(self, protocol: str) -> None:
        if protocol == "Telnet" and not dialogs.ask(
            self.window(), "Use Telnet?",
            "Telnet has no host key. Both passwords and all switch output travel as plain text and could be "
            "intercepted.\n\nSSH is strongly recommended.", "Use Telnet", danger=True,
        ):
            self.protocol.set_value(self._space.protocol)
            return
        self._space.protocol = protocol

    def eventFilter(self, watched, event) -> bool:
        if event.type() == event.Type.KeyPress and event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.remove(self.table.selection())
            return True
        return False

    # ── Polling ────────────────────────────────────────────────────────────

    def ready_to_poll(self, *, retry: bool, selected: set[str] | None = None) -> bool:
        """Point out any switch without a login, rather than let it fail."""
        missing = [switch for switch in self._space.to_poll(retry=retry)
                   if (selected is None or switch.row_id in selected) and not self._space.has_login(switch)]
        if missing:
            self._say(
                f"{switches(len(missing))} {'needs' if len(missing) == 1 else 'need'} a username and password", icon="warning")
            (self.password if self.username.text().strip() else self.username).setFocus()
        return not missing

    def start(self, row_ids: list[str], *, retry: bool = False) -> None:
        if not retry:
            self._status.clear()
            self._as_polled.clear()
        self._polling = True
        self._status.update({row_id: (WAITING, "") for row_id in row_ids})
        self._as_polled.update({switch.row_id: _identity(switch) for switch in self._space.switches if switch.row_id in row_ids})
        self.table.animate(True)
        self.refresh()

    def show_stage(self, row_id: str, stage: Stage, detail: str) -> None:
        self._status[row_id] = (stage, detail)
        switch = next((switch for switch in self._space.switches if switch.row_id == row_id), None)
        if switch is not None:
            self.table.refresh(switch)

    def finish(self) -> None:
        self._polling = False
        self.table.animate(False)
        for row_id, (stage, _) in self._status.items():
            if stage in (WAITING, Stage.CONNECTING, Stage.COLLECTING):
                self._status[row_id] = (NOT_REACHED, "")
        self.stop_button.setEnabled(True)
        self.refresh()

    def forget_status(self) -> None:
        """A saved poll has been opened, so the last one's outcomes no longer apply."""
        self._status = {}
        self.refresh()

    # ── Showing it ─────────────────────────────────────────────────────────

    def refresh(self) -> None:
        listed = self._space.switches
        self.table.show_items(list(listed))
        self._stack.setCurrentIndex(0 if listed else 1)
        missing = sum(not self._space.has_login(switch) for switch in listed)
        summary = switches(len(listed)) if listed else "Nothing to poll yet"
        if missing:
            summary += f", {missing:,} without a login"
        self.subtitle.setText(summary)
        failed = len(self._space.failed)
        self.retry_button.setText(f"Retry {failed} failed")
        self.retry_button.setVisible(bool(failed) and not self._polling)
        self.poll_button.setText(f"Poll {switches(len(listed))}" if listed else "Poll switches")
        self.poll_button.setEnabled(bool(listed))
        self.poll_button.setVisible(not self._polling)
        self.stop_button.setVisible(self._polling)
        self.power.setEnabled(not self._polling)
        self.fibre.setEnabled(not self._polling)
        self._show_selection()
        self.changed.emit()

    def _show_selection(self) -> None:
        chosen = self.table.selection()
        self.av_button.setVisible(not self._polling)
        listed = len(chosen) or len(self._space.switches)
        self.av_button.setText(f"AV poll {switches(listed)}…" if listed else "AV poll…")
        self.av_button.setEnabled(bool(listed))
        self._footer.setVisible(bool(self._space.switches))
        self._bulk.setVisible(bool(chosen))
        self._set_vendor.set_value("Vendor")
        self._chosen.setText(
            f"{len(chosen):,} selected" if chosen else "Double-click to edit, or select switches to limit an AV poll")

    def _cells(self, switch: Switch) -> list[Cell]:
        own = bool(switch.username or switch.password or switch.enable_password)
        if not self._space.has_login(switch):
            login = Cell("Missing", tone="warning")
        else:
            login = Cell("Own" if own else "Shared", switch.username, tone="text" if own else "muted")
        stage, detail = self._status.get(switch.row_id, (None, ""))
        if stage is None or self._as_polled[switch.row_id] != _identity(switch):
            status = Cell("Ready", tone="muted") if self._space.has_login(switch) else Cell("Needs a login", tone="muted")
        else:
            icon, tone, text = _STATUS[stage]
            status = Cell(text or detail, detail if text else "", tone=tone, icon=icon)
        return [Cell(switch.host, strong=True), Cell(switch.vendor), login, status]


def _identity(switch: Switch) -> tuple[str, str]:
    return switch.host, switch.vendor


def _named(name: str, control: QWidget):
    result = column(Label(name, 12, tone="muted"), control, spacing=6)
    control.setSizePolicy(control.sizePolicy().horizontalPolicy(), QSizePolicy.Fixed)
    return result
