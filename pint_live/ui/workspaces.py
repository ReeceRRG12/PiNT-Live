"""Session boundaries for opening, saving and locking encrypted workspaces."""

from datetime import datetime
from pathlib import Path

from pint_live.core.workspace import Switch, Workspace
from pint_live.saved_poll import poll_document, poll_from_document
from pint_live.ui import dialogs, workspace_dialogs as forms
from pint_live.ui.widgets import Button, MenuButton, menu
from pint_live.workspace_files import read_workspace, write_workspace

WORKSPACES = "Encrypted PiNT Live workspaces (*.pintlive)"


def _read(path, password, cancelled):
    data = read_workspace(path, password, cancelled=cancelled)
    if not cancelled() and data["poll"] is not None:
        data["poll"] = poll_from_document(data["poll"])
    return data


class EncryptedWorkspaces:
    def __init__(self, window):
        self.window = window
        self.protected = self.busy = False
        self.saved_targets = []
        self.menu = menu(window)
        self.button = MenuButton("Workspace", "save", menu=self.menu)
        self.button.setMinimumWidth(184)

    def actions(self, action):
        self.open_action = action("Open encrypted workspace…", self.open, "Ctrl+Shift+O")
        self.save_action = action("Save encrypted copy…", self.save, "Ctrl+Shift+S")
        self.lock_action = action("Lock workspace", self.lock, "Ctrl+Shift+L")
        self.plain_action = action("Export unencrypted poll JSON…", self.window.export_json)
        items = [self.open_action, self.save_action, self.lock_action, self.plain_action]
        self.menu.addActions(items)
        return items

    def ready(self):
        w = self.window
        return not (self.busy or w.polling or w.exporting or w.space.stop_counter_check
                    or w._leaving or w._asking or w.sheets)

    def refresh(self):
        w = self.window
        idle = not (w.polling or w.exporting or w.space.stop_counter_check or self.busy)
        content = bool(w.space.results or w.space.switches)
        self.button.setEnabled(idle)
        self.button.setText("Workspace open" if self.protected else "Workspace")
        self.button.set_tip("Encrypted workspace open. Save a new copy or lock." if self.protected
                            else "Open or save an encrypted workspace")
        self.open_action.setEnabled(idle)
        self.save_action.setEnabled(idle and content)
        self.lock_action.setEnabled(idle and self.protected)
        self.plain_action.setEnabled(idle and self.protected and bool(w.space.results))
        self.plain_action.setVisible(self.protected)
        w._save_action.setText("Save encrypted copy…" if self.protected else "Save poll…")
        w.results.save_button.set_tip("Save a new encrypted copy" if self.protected
                                      else "Save this poll to open or compare later")
        if self.protected:
            w._save_action.setEnabled(idle and content)
            w.results.save_button.setEnabled(idle and bool(w.space.results))
            w._open_action.setEnabled(idle)

    def targets(self):
        return [{"host": item.host, "vendor": item.vendor} for item in self.window.space.switches]

    def pending(self):
        w = self.window
        items = []
        if w.space.unsaved or w.space.at_risk:
            items.append("poll changes")
        if self.protected and self.targets() != self.saved_targets:
            items.append("switch list changes")
        return " and ".join(items)

    def may_leave(self, title):
        w = self.window
        pending = self.pending()
        if not pending:
            return True
        form = dialogs.Form(w, title, f"You have unsaved {pending}. Save these in a new encrypted copy "
                            "or discard them. Logins and imported addresses are always cleared.",
                            action="Discard", kind="danger")
        save = Button("Save encrypted copy…", kind="primary", on_click=lambda: form.close_with("save"))
        if w.space.results or w.space.switches:
            form.buttons.insertWidget(form.buttons.indexOf(form.accept_button), save)
        answer = form.run(form.cancel_button)
        if answer == "save":
            if not self._save():
                return False
            if self.pending():
                dialogs.tell(w, "Changes still open", "The copy left out changes. Save them or choose Discard.")
                return False
            return True
        return answer is True

    def save(self):
        if not self.ready():
            return
        self.busy = True
        try:
            self._save()
        finally:
            self.busy = False
            self.refresh()

    def _save(self):
        w = self.window
        targets = self.targets()
        if not (targets or w.space.results):
            return False
        # A new copy keeps the list that the open workspace already holds, unless it is left out on purpose.
        options = forms.ask_save(w, poll_count=len(w.space.results), targets=targets,
                                 include_targets=self.protected and bool(self.saved_targets))
        if not options:
            return False
        include_poll, include_targets, password, confirmation = options
        del options
        if include_poll and not w.space.workspace_eligible:
            del password, confirmation
            dialogs.tell(w, "Cannot convert this poll",
                         "The original JSON contains unsupported or ambiguous data. "
                         "Keep the original and use a verified poll, or save the switch list alone.")
            return False
        folder = w._folder
        path = w._save_as("Save a new encrypted copy", f"pint_live_workspace_{datetime.now():%Y%m%d_%H%M%S}",
                          "pintlive", WORKSPACES)
        w._folder = folder
        if not path:
            return False
        poll = w.space.poll if include_poll else None
        try:
            def write(cancelled):
                document = poll_document(poll, preserve_offset=True) if poll else None
                return write_workspace(path, password, confirmation, poll=document,
                                       targets=targets if include_targets else [], cancelled=cancelled)

            saved = forms.run_job(w, "Saving and checking encrypted copy…", write)
        finally:
            del password, confirmation
        if not saved:
            return False
        if include_poll:
            w.space.unsaved = w.space.at_risk = False
            w._file = saved.name
        if include_targets:
            self.saved_targets = targets
        self.protected = True
        w._show_state()
        left_out = "" if include_targets or not targets else " The switch list was left out."
        w.toast.say(f"Encrypted copy saved.{left_out} Earlier files remain unchanged.")
        return True

    def open(self):
        if not self.ready():
            return
        w = self.window
        self.busy = True
        try:
            path = w.choose_workspace()
            if not path:
                return
            password = forms.ask_unlock(w)
            if password is None:
                return
            try:
                data = forms.run_job(w, "Unlocking workspace…", lambda cancelled:
                                     _read(path, password, cancelled))
            finally:
                del password
            if not data:
                return
            targets = data["targets"]
            if targets and not forms.review_targets(w, targets):
                return
            if not self.protected and (w.space.switches or w.space.results or w.space.addresses
                    or w.space.username or w.space.password or w.space.enable_password or w.switches.entry.text()):
                if not dialogs.ask(w, "Start a fresh workspace?",
                                   "Opening clears the current switch list, logins, results, comparisons and "
                                   "imported addresses. Save anything you need first.", "Continue", danger=True):
                    return
            if not self.may_leave("Replace the current workspace?"):
                return
            candidate = Workspace()
            candidate.switches = [Switch(row["host"], row["vendor"]) for row in targets]
            if data["poll"] is not None:
                candidate.open(data["poll"])
            w.replace_session(candidate, path.name, protected=True)
        finally:
            self.busy = False
            self.refresh()

    def lock(self):
        if not self.protected or not self.ready():
            return
        w = self.window
        self.busy = True
        current = w._stack.currentWidget()
        current.hide()
        w.toast.hide()
        try:
            if self.may_leave("Lock this workspace?"):
                if not w.replace_session(Workspace(), "", protected=False):
                    return
                w.toast.say("Workspace locked.")
        finally:
            self.busy = False
            w._stack.currentWidget().show()
            self.refresh()

    def confirm_plain(self, scope, path: Path | None = None):
        if not self.protected:
            return True
        if self.busy:
            return False
        target = (f"The file {path.name} and any temporary copies will be unencrypted."
                  if path else "The system clipboard and its history can retain this text.")
        return dialogs.ask(self.window, "Share unencrypted data?",
                           f"{scope}\n\n{target} Anyone with access can read the data. "
                           "Check the destination before sharing.", "Export" if path else "Copy", danger=True)
