"""Questions and small forms, shown over the window rather than in windows of their own."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractButton, QPlainTextEdit, QWidget

from pint_live.core.workspace import Switch, Workspace, parse_hosts
from pint_live.ui import theme
from pint_live.ui.widgets import (
    SEMIBOLD, Button, Field, IconLabel, Label, PasswordField, Segmented, Select, Sheet, column, row, rule,
)
from pint_live.ui.wording import count, switches
from pint_live.vendors import REGISTRY as VENDORS


class Form(Sheet):
    """A sheet with a title, some content, and buttons that say what they do."""

    def __init__(self, window: QWidget, title: str, text: str = "", *content, action: str = "Save", kind: str = "primary",
                 cancel: str = "Cancel", width: int = 460):
        super().__init__(window, width)
        self.panel.setAccessibleName(title)
        self.problem = Label(tone="danger", wrap=True)
        self.problem.hide()
        self.accept_button = Button(action, kind=kind, on_click=self.accept)
        self.accept_button.setMinimumWidth(92)
        buttons = row(None, spacing=10)
        if cancel:
            buttons.addWidget(Button(cancel, on_click=self.close_with))
        buttons.addWidget(self.accept_button)
        self.panel.setLayout(column(
            Label(title, 17, SEMIBOLD, wrap=True), *([Label(text, tone="muted", wrap=True)] if text else []),
            *([4] if content else []), *content, self.problem, 6, buttons, spacing=10, margins=(24, 22, 24, 20),
        ))

    def accept(self) -> None:
        self.close_with(True)

    def refuse(self, problem: str, field: QWidget) -> None:
        self.problem.setText(problem)
        self.problem.show()
        field.setFocus()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            focused = self.focusWidget()
            # Return presses the button in focus, and otherwise the main one.
            focused.click() if isinstance(focused, QAbstractButton) else self.accept()
        else:
            super().keyPressEvent(event)


def ask(window: QWidget, title: str, text: str, action: str, *, danger: bool = False) -> bool:
    form = Form(window, title, text, action=action, kind="danger" if danger else "primary")
    return bool(form.run(form.accept_button))


def tell(window: QWidget, title: str, text: str) -> None:
    form = Form(window, title, text, action="OK", cancel="")
    form.run(form.accept_button)


def _labelled(name: str, field: QWidget):
    return column(Label(name, 12, tone="muted"), field, spacing=5)


class EditSwitch(Form):
    """Change one switch. Blank logins use the shared one."""

    def __init__(self, window: QWidget, space: Workspace, switch: Switch):
        self._space, self._switch = space, switch
        self.host = Field(label="Address or host name")
        self.host.setText(switch.host)
        self.vendor = Select(list(VENDORS), switch.vendor, "Vendor")
        self.username = Field(f"Shared: {space.username}" if space.username else "Shared", "Username")
        self.username.setText(switch.username)
        self.password = PasswordField("Shared", "Password")
        self.password.setText(switch.password)
        super().__init__(
            window, "Edit switch", "",
            _labelled("Address or host name", self.host), _labelled("Vendor", self.vendor),
            4, rule(), 4, Label("Its own login", 13, SEMIBOLD),
            row(_labelled("Username", self.username), _labelled("Password", self.password), spacing=12),
            Label("Leave either blank to use the shared one.", 12, tone="muted"),
        )

    def accept(self) -> None:
        hosts = parse_hosts(self.host.text())
        if len(hosts) != 1:
            return self.refuse("Enter one address or host name.", self.host)
        if self._space.is_listed(hosts[0], besides=self._switch):
            return self.refuse(f"{hosts[0]} is already in the list.", self.host)
        self._switch.host, self._switch.vendor = hosts[0], self.vendor.value
        self._switch.username, self._switch.password = self.username.text().strip(), self.password.text()
        self.close_with(True)


class SetLogin(Form):
    """Give several switches the same login of their own."""

    def __init__(self, window: QWidget, chosen: list[Switch]):
        self._switches = chosen
        self.username = Field("Shared", "Username")
        self.password = PasswordField("Shared", "Password")
        super().__init__(
            window, f"Login for {switches(len(chosen))}",
            "Leave either blank to go back to the shared one.",
            row(_labelled("Username", self.username), _labelled("Password", self.password), spacing=12),
        )

    def accept(self) -> None:
        for switch in self._switches:
            switch.username, switch.password = self.username.text().strip(), self.password.text()
        self.close_with(True)


class Licences(Form):
    """The notices for the open-source software the app is built with."""

    def __init__(self, window: QWidget, notices: str):
        self.notices = QPlainTextEdit(notices, readOnly=True)
        self.notices.setAccessibleName("Licences")
        self.notices.setFont(theme.font(12))
        self.notices.setFixedHeight(min(560, window.height() - 230))
        super().__init__(
            window, "Licences", "PiNT Live is free under the MIT licence. It is built with this open-source software.",
            self.notices, action="Done", cancel="", width=720,
        )


class AddressData(Form):
    """Load and clear the files that match MACs to addresses."""

    def __init__(self, window: QWidget, space: Workspace, *, load_arp, load_dhcp, clear):
        self._space = space
        self._kind = Segmented([("Leases", "Leases"), ("Reservations", "Reservations")], "Leases", "DHCP file contains")
        self._files = Label(tone="muted", wrap=True)
        self._clear = Button("Clear all", "trash", "quiet", on_click=lambda: (clear(), self._refresh()))
        loaded = row(IconLabel("addresses", "accent"), self._files, self._clear, spacing=10)
        loaded.setStretch(1, 1)
        super().__init__(
            window, "Address data", "Match MAC addresses to IPs and hostnames, using ARP or DHCP exports.",
            rule(), 2,
            row(column(Label("ARP lists", 13, SEMIBOLD), Label("Excel workbooks with IP and MAC columns.", 12, tone="muted"), spacing=3),
                None, Button("Load ARP lists…", on_click=lambda: (load_arp(), self._refresh()))),
            4,
            row(column(Label("DHCP exports", 13, SEMIBOLD), Label("TXT, CSV, TSV or XLSX files.", 12, tone="muted"), spacing=3),
                None, self._kind),
            Label("In the Windows DHCP console, export Address Leases, which includes reservations. Choose "
                  "Reservations for a list of reservations only. Assignment fields in the file take priority.",
                  12, tone="muted", wrap=True),
            row(None, Button("Load DHCP exports…", on_click=lambda: (
                load_dhcp("DHCP reserved" if self._kind.value == "Reservations" else "DHCP lease"), self._refresh()))),
            2, rule(), loaded, action="Done", cancel="", width=540,
        )
        self._refresh()

    def _refresh(self) -> None:
        table = self._space.addresses
        self._clear.setVisible(table is not None)
        if table is None:
            self._files.setText("No address files loaded")
            return
        names = [Path(path).name for path in table.source_paths]
        listed = names[0] if len(names) == 1 else f"{len(names)} files"
        self._files.setText(f"{listed}, {count(len(table), 'address', 'addresses')}")
