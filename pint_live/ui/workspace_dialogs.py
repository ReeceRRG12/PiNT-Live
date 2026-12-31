"""Explicit encrypted copy and unlock decisions, with one cancellable job per sheet."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from threading import Event, Thread

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QTextOption
from PySide6.QtWidgets import QLineEdit, QPlainTextEdit, QProgressBar, QWidget

from pint_live.ui import dialogs
from pint_live.ui.widgets import SEMIBOLD, Button, Field, Label, Sheet, Toggle, column, row, rule, scrolling
from pint_live.ui.wording import count
from pint_live.workspace_codec import MAX_PASSWORD, WorkspaceError
from pint_live.workspace_schema import refused_host
from pint_live.workspace_files import SaveUncertain, WorkspaceCancelled


def _secret(name: str) -> Field:
    field = Field(label=name)
    field.setEchoMode(QLineEdit.Password)
    field.setInputMethodHints(Qt.ImhHiddenText | Qt.ImhSensitiveData | Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase)
    # Keep Qt's field limit above the accepted length. Never silently accept a truncated paste.
    return field


def _valid_size(text: str) -> bool:
    try:
        return 0 < len(text.encode("utf-8")) <= MAX_PASSWORD
    except UnicodeError:
        return False


def _choice(toggle: Toggle):
    return row(toggle, Label(toggle.accessibleName(), wrap=True), spacing=10)


def _entries(targets: list[dict]) -> QPlainTextEdit:
    """Show each row, including repeated hosts and different vendors for the same name."""
    hosts = Counter(item["host"].casefold() for item in targets)
    lines = []
    for number, item in enumerate(targets, 1):
        # Escape control characters in as-yet unvalidated local entries. Never render HTML.
        host = ascii(item["host"])[1:-1]
        vendor = ascii(item["vendor"])[1:-1]
        repeated = "   ·   Repeated host" if hosts[item["host"].casefold()] > 1 else ""
        lines.append(f"{number}.   {host}   ·   {vendor}{repeated}")
    entries = QPlainTextEdit()
    entries.setAccessibleName("Switch hosts and vendors in list order")
    entries.setReadOnly(True)
    entries.setTextInteractionFlags(Qt.NoTextInteraction)
    entries.setContextMenuPolicy(Qt.NoContextMenu)
    entries.setFocusPolicy(Qt.StrongFocus)
    entries.setTabChangesFocus(True)
    entries.setWordWrapMode(QTextOption.WrapAnywhere)
    entries.setPlainText("\n".join(lines))
    entries.setFixedHeight(min(184, max(82, 28 + 20 * len(lines))))
    return entries


class _ContentsForm(dialogs.Form):
    """Keep the title, validation message and actions visible in a short window."""

    def __init__(self, parent, title, *content, action):
        body = QWidget()
        body.setLayout(column(*content, None, spacing=9, margins=(1, 1, 12, 1)))
        self.area = scrolling(body)
        self.area.setFocusPolicy(Qt.NoFocus)
        super().__init__(parent, title, "", self.area, action=action, width=590)
        for control in body.findChildren(QWidget):
            if control.focusPolicy() & Qt.TabFocus:
                control.installEventFilter(self)
        self._fit()

    def eventFilter(self, watched, event):
        if watched is self.parentWidget():
            return super().eventFilter(watched, event)
        if event.type() == QEvent.FocusIn:
            self.area.ensureWidgetVisible(watched, 4, 8)
        return False

    def resizeEvent(self, event):
        self._fit()
        super().resizeEvent(event)

    def _fit(self):
        layout = self.area.widget().layout()
        height = layout.heightForWidth(self.panel.width() - 66)
        self.area.setFixedHeight(max(96, min(self.height() - 220, height + 4)))

    def clear_fields(self):
        # setText also resets the line edit's undo history. This is not secure memory erasure.
        for field in self.findChildren(QLineEdit):
            field.setText("")
        self.entries.clear()


class _Save(_ContentsForm):
    def __init__(self, parent, poll_count, targets, include_targets=False):
        include_targets = include_targets and bool(targets)
        self._refused_host = refused_host(targets)
        self.poll = Toggle(f"Historical poll  ·  {count(poll_count, 'result')}", on=poll_count > 0)
        self.poll.setEnabled(poll_count > 0)
        self.targets = Toggle(f"Switches list  ·  {count(len(targets), 'target')}", on=include_targets)
        self.targets.setEnabled(bool(targets))
        self.entries = _entries(targets)
        self.reviewed = Toggle("I’ve checked every host and vendor for this site")
        self.review = QWidget()
        self.review.setLayout(column(
            Label("The poll and switch list may come from different sites.", tone="warning", wrap=True),
            self.entries, _choice(self.reviewed),
        ))
        self.passphrase = _secret("New passphrase")
        self.confirmation = _secret("Confirm passphrase")
        super().__init__(
            parent, "Save encrypted copy", _choice(self.poll), _choice(self.targets), self.review,
            Label("Excludes logins, SSH trust, raw switch output, imported addresses and the comparison poll. "
                  "Descriptions can still contain secrets.", tone="muted", wrap=True),
            rule(), Label("New passphrase", weight=SEMIBOLD),
            Label("Use a unique passphrase of at least 16 characters, up to 1,024 UTF-8 bytes. "
                  "Case and spaces matter. Never reuse a switch password.", tone="muted", wrap=True),
            self.passphrase, Label("Confirm passphrase", weight=SEMIBOLD), self.confirmation,
            Label("There’s no reset or recovery. Store the passphrase separately in a password manager. "
                  "Keep your previous copies. This only protects the new file.", tone="warning", wrap=True),
            action="Save encrypted copy",
        )
        self._toggle_review(include_targets)
        self.targets.toggled.connect(self._toggle_review)

    def _toggle_review(self, chosen):
        self.reviewed.setChecked(False)
        self.review.setVisible(chosen)
        self._fit()

    def accept(self):
        if not self.poll.isChecked() and not self.targets.isChecked():
            return self.refuse("Choose a poll, a switch list or both.", self.poll if self.poll.isEnabled() else self.targets)
        if self.targets.isChecked() and self._refused_host:
            return self.refuse(f"An encrypted copy cannot list {self._refused_host:.60}. Correct it in Switches, "
                               "or leave out the list.", self.targets)
        if self.targets.isChecked() and not self.reviewed.isChecked():
            return self.refuse("Check all hosts and vendors before including the list.", self.entries)
        text = self.passphrase.text()
        if len(text) < 16 or not text.strip() or not _valid_size(text):
            return self.refuse("Enter at least 16 characters, up to 1,024 UTF-8 bytes. Include more than spaces.",
                               self.passphrase)
        if text != self.confirmation.text():
            return self.refuse("The passphrases differ. Check spaces, case and special characters.", self.confirmation)
        self.close_with(True)


def ask_save(parent, *, poll_count: int, targets: list[dict],
             include_targets: bool = False) -> tuple[bool, bool, str, str] | None:
    form = _Save(parent, poll_count, targets, include_targets)
    try:
        if form.run(form.poll if poll_count else form.targets):
            return (form.poll.isChecked(), form.targets.isChecked(),
                    form.passphrase.text(), form.confirmation.text())
    finally:
        form.clear_fields()
    return None


class _Unlock(dialogs.Form):
    def __init__(self, parent):
        self.passphrase = _secret("Workspace passphrase")
        super().__init__(
            parent, "Open encrypted workspace", "Enter the exact passphrase for this copy. Case and spaces matter.",
            Label("Workspace passphrase", weight=SEMIBOLD), self.passphrase, action="Unlock",
        )

    def accept(self):
        if not _valid_size(self.passphrase.text()):
            return self.refuse("Enter a passphrase of up to 1,024 UTF-8 bytes.", self.passphrase)
        self.close_with(True)


def ask_unlock(parent) -> str | None:
    form = _Unlock(parent)
    try:
        return form.passphrase.text() if form.run(form.passphrase) else None
    finally:
        form.passphrase.setText("")


class _Review(_ContentsForm):
    def __init__(self, parent, targets):
        self.entries = _entries(targets)
        self.reviewed = Toggle("I’ve checked every host and vendor for this site")
        super().__init__(
            parent, "Review switch list",
            Label(f"Review {count(len(targets), 'target')} before opening a fresh Switches list. "
                  "A valid passphrase does not verify the source.", wrap=True),
            self.entries, _choice(self.reviewed), rule(),
            Label("Opening makes no connections and changes no SSH trust. Enter fresh logins and choose Poll "
                  "to contact these switches.", tone="muted", wrap=True),
            action="Use switch list",
        )

    def accept(self):
        if not self.reviewed.isChecked():
            return self.refuse("Confirm you’ve checked every host and vendor.", self.reviewed)
        self.close_with(True)


def review_targets(parent, targets: list[dict]) -> bool:
    form = _Review(parent, targets)
    try:
        return bool(form.run(form.entries))
    finally:
        form.clear_fields()


_FAILED = "The workspace operation could not finish. Try again or use another copy."


class _Job(Thread):
    """No Qt objects in the worker. Keep only a detached result or a safe message."""

    def __init__(self, work):
        super().__init__(name="Workspace file")
        self.work = work
        self.cancelled = Event()
        self.result = None
        self.error = ""
        self.uncertain = False

    def run(self):
        try:
            self.result = self.work(self.cancelled.is_set)
        except WorkspaceCancelled:
            self.cancelled.set()
        except WorkspaceError as exc:
            # The codec and storage layer use fixed, path-free messages only.
            self.error = str(exc)
            self.uncertain = isinstance(exc, SaveUncertain)
        except Exception:
            self.error = _FAILED
        finally:
            self.work = None


class _Progress(Sheet):
    def __init__(self, parent, title, job):
        super().__init__(parent)
        self.job = job
        self.panel.setAccessibleName(title)
        self.status = Label(title, 17, SEMIBOLD, wrap=True)
        progress = QProgressBar(textVisible=False)
        progress.setRange(0, 0)
        progress.setAccessibleName(title)
        self.cancel_button = Button("Cancel", on_click=self.close_with)
        self.panel.setLayout(column(
            self.status, progress, row(None, self.cancel_button), spacing=18, margins=(24, 22, 24, 20),
        ))
        self.timer = QTimer(self, interval=25)
        self.timer.timeout.connect(self._check)

    def close_with(self, result=None):
        # Escape, Cancel and closing the window all request a stop. No early dismissal.
        self.job.cancelled.set()
        self.setFocus(Qt.PopupFocusReason)
        self.cancel_button.setEnabled(False)
        self.status.setText("Finishing safely…")

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.close_with()
        else:
            super().keyPressEvent(event)

    def _check(self):
        if not self.job.is_alive():
            self.timer.stop()
            super().close_with(True)


def run_job(parent, title: str, work) -> dict | Path | None:
    job = _Job(work)
    del work
    sheet = _Progress(parent, title, job)
    try:
        job.start()
    except (RuntimeError, OSError, MemoryError):
        job.work = None
        sheet.deleteLater()
        dialogs.tell(parent, title, _FAILED)
        return None

    try:
        sheet.timer.start()
        sheet.run(sheet.cancel_button)
    finally:
        sheet.timer.stop()
        if job.is_alive():      # the application event loop stopped
            job.cancelled.set()
        job.join()
        sheet.job = None

    result, job.result = job.result, None
    if isinstance(result, Path):  # a late cancellation cannot undo publication
        return result
    if job.cancelled.is_set() and not job.uncertain:
        return None
    if job.error:
        dialogs.tell(parent, title, job.error)
        return None
    return result
