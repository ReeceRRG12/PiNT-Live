"""Questions and small forms, shown over the window rather than in windows of their own."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractButton, QPlainTextEdit, QWidget

from pint_live.arp import ArpTable
from pint_live.core.host_keys import KeyReview
from pint_live.core.workspace import Switch, Workspace, parse_hosts
from pint_live.ui import theme
from pint_live.ui.widgets import (
    SEMIBOLD, Button, ElidedLabel, Field, IconLabel, Label, PasswordField, Segmented, Select, Sheet, Toggle,
    column, row, rule, scrolling,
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
        self.buttons = row(None, spacing=10)
        if cancel:
            self.cancel_button = Button(cancel, on_click=self.close_with)
            self.buttons.addWidget(self.cancel_button)
        self.buttons.addWidget(self.accept_button)
        self.panel.setLayout(column(
            Label(title, 17, SEMIBOLD, wrap=True), *([Label(text, tone="muted", wrap=True)] if text else []),
            *([4] if content else []), *content, self.problem, 6, self.buttons, spacing=10, margins=(24, 22, 24, 20),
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
        self.enable_password = PasswordField("Shared", "Enable password")
        self.password.setText(switch.password)
        self.enable_password.setText(switch.enable_password)
        super().__init__(
            window, "Edit switch", "Leave a login field blank to use its shared value.",
            _labelled("Address or host name", self.host), _labelled("Vendor", self.vendor),
            4, rule(), 4, Label("Its own login", 13, SEMIBOLD),
            row(_labelled("Username", self.username), _labelled("Password", self.password),
                _labelled("Enable password", self.enable_password), spacing=12), width=600,
        )

    def accept(self) -> None:
        hosts = parse_hosts(self.host.text())
        if len(hosts) != 1:
            return self.refuse("Enter one address or host name.", self.host)
        if hosts[0] != self._switch.host and self._space.is_listed(hosts[0], besides=self._switch):
            return self.refuse(f"{hosts[0]} is already in the list.", self.host)
        self._switch.host, self._switch.vendor = hosts[0], self.vendor.value
        self._switch.enable_password = self.enable_password.text()
        self._switch.username, self._switch.password = self.username.text().strip(), self.password.text()
        self.close_with(True)


class SetLogin(Form):
    """Give several switches the same login of their own."""

    def __init__(self, window: QWidget, chosen: list[Switch]):
        self._switches = chosen
        self.username = Field("Shared", "Username")
        self.password = PasswordField("Shared", "Password")
        self.enable_password = PasswordField("Shared", "Enable password")
        super().__init__(
            window, f"Login for {switches(len(chosen))}",
            "Leave a field blank to use its shared value.",
            row(_labelled("Username", self.username), _labelled("Password", self.password),
                _labelled("Enable password", self.enable_password), spacing=12), width=600,
        )

    def accept(self) -> None:
        for switch in self._switches:
            switch.enable_password = self.enable_password.text()
            switch.username, switch.password = self.username.text().strip(), self.password.text()
        self.close_with(True)


class _KeyForm(Form):
    """Only an explicit click or keyboard activation can approve trust."""

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and self.focusWidget() is not self.accept_button:
            self.close_with()
        else:
            super().keyPressEvent(event)


def _key_address(name: str, width: int) -> Label:
    # Qt need not wrap at dots. Always show the whole destination before
    # approval, including the suffix that distinguishes two long names.
    label = Label(weight=SEMIBOLD, selectable=True)
    metrics = label.fontMetrics()
    lines, line = [], ""
    for character in name:
        if metrics.horizontalAdvance(line + character) > width:
            lines.append(line)
            line = ""
        line += character
    label.setText("\n".join([*lines, line]))
    label.setAccessibleName(name)
    return label


class NewHostKeys(_KeyForm):
    def __init__(self, window, pending: dict[str, KeyReview]):
        self.checks = {}
        content = QWidget()
        entries = column(spacing=9, margins=(0, 3, 14, 3))
        for row_id, review in pending.items():
            check = Toggle(f"Trust {review.address}")
            check.toggled.connect(self._selection_changed)
            self.checks[row_id] = check
            address = _key_address(review.address, 360)
            kind = Label(review.key.get_name(), 12, tone="muted")
            fingerprint = Label(review.key.fingerprint, mono=True, selectable=True)
            if entries.count():
                entries.addWidget(rule())
            entries.addLayout(row(check, column(row(address, None, kind), fingerprint, spacing=4), spacing=12))
        entries.addStretch()
        content.setLayout(entries)
        area = scrolling(content)
        self.area = area
        self._wanted = min(480, max(68, entries.sizeHint().height() + 8))
        area.setFixedHeight(min(window.height() - 244, self._wanted))
        super().__init__(
            window, "Verify new SSH host keys",
            "Live stopped before login. Verify each fingerprint with the device administrator. "
            "Select only the switches you recognise. Live will save their keys and retry those switches.",
            area, action="Trust and retry", width=660,
        )
        self._selection_changed()

    def resizeEvent(self, event):
        self.area.setFixedHeight(min(self.height() - 244, self._wanted))
        super().resizeEvent(event)

    def _selection_changed(self):
        chosen = sum(check.isChecked() for check in self.checks.values())
        self.accept_button.setEnabled(bool(chosen))
        self.accept_button.setText(f"Trust {chosen} and retry" if chosen else "Trust and retry")

    def accept(self):
        chosen = {row_id for row_id, check in self.checks.items() if check.isChecked()}
        if chosen:
            self.close_with(chosen)


class ChangedHostKey(_KeyForm):
    def __init__(self, window, review: KeyReview):
        super().__init__(
            window, "SSH host key changed",
            "Live stopped before logging in to this switch.",
            _key_address(review.address, 534),
            Label(f"Saved fingerprint  ·  {review.previous.get_name()}", tone="muted"),
            Label(review.previous.fingerprint, mono=True, selectable=True),
            rule(),
            Label(f"New fingerprint  ·  {review.key.get_name()}", tone="warning"),
            Label(review.key.fingerprint, mono=True, selectable=True),
            Label("A replaced or reset switch, a key rotation or another site using the same address "
                  "can cause this. You could also be connecting to the wrong device. Verify the new "
                  "fingerprint with the device administrator before replacing the saved key.", wrap=True),
            action="Replace key and retry", kind="danger", width=600,
        )


def review_host_keys(window, pending: dict[str, KeyReview]) -> set[str]:
    """One unchecked list for first connections. Replacements are always individual."""
    new = {row_id: key for row_id, key in pending.items() if key.previous is None}
    approved = set()
    if new:
        form = NewHostKeys(window, new)
        approved = form.run(form.cancel_button) or set()
    for row_id, key in pending.items():
        if key.previous is not None and window.isVisible():
            form = ChangedHostKey(window, key)
            if form.run(form.cancel_button):
                approved.add(row_id)
    return approved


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

    def resizeEvent(self, event):
        self.notices.setFixedHeight(min(560, self.height() - 230))
        super().resizeEvent(event)


class AddressReview(Form):
    """Return True for explicit reuse, False for clearing, or None to cancel."""

    def __init__(self, window: QWidget, table: ArpTable, title: str):
        summary = count(len(table), "address", "addresses")
        if table.file_count:
            summary += " from " + count(table.file_count, "file")
        sources = [Path(path).name for path in table.source_paths[:3]]
        if table.file_count > 3:
            sources.append(f"and {table.file_count - 3} more")
        super().__init__(
            window, title,
            "Imported ARP and DHCP data can add another site’s IP addresses and hostnames "
            "to Results, Find a device and Excel. Reuse only if the site and dates match.",
            Label(summary, 13, SEMIBOLD),
            *([ElidedLabel("  ·  ".join(sources), tone="muted")] if sources else []),
            rule(), Label("Clearing removes imports from Live. Your files stay on disk.", 12, tone="muted", wrap=True),
            action="Clear imports", width=510,
        )
        self.reuse_button = Button("Reuse imports", on_click=lambda: self.close_with(True))
        self.buttons.insertWidget(self.buttons.indexOf(self.accept_button), self.reuse_button)

    def accept(self) -> None:
        self.close_with(False)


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
