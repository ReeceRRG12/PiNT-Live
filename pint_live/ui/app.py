"""The window: navigation, and the work behind each button."""

from __future__ import annotations

import ctypes
import gc
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSize, QStandardPaths, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QFileDialog, QLineEdit, QMenuBar, QProgressBar, QPushButton, QStackedWidget, QStyle,
    QWidget,
)

from pint_live import __version__, update_settings
from pint_live.arp import ArpTable, load_arp_xlsx_many
from pint_live.compare import compare_polls
from pint_live.core.host_keys import HostKeyError, KeyReview, save_approved
from pint_live.core.polling import Stage, friendly_poll_error, run_poll
from pint_live.core.session import open_session
from pint_live.core.workspace import Workspace
from pint_live.dhcp import load_dhcp_many
from pint_live.exporters import excel
from pint_live.models import Poll
from pint_live.poll_errors import NOT_STARTED
from pint_live.saved_poll import SavedPollError, load_poll, save_poll
from pint_live.ui import dialogs, icons, theme
from pint_live.ui import update_controller as updates
from pint_live.ui.av import AvScope
from pint_live.ui.compare_page import ComparePage
from pint_live.ui.map_page import MapPage
from pint_live.ui.results_page import EXPORT_SCOPE, ResultsPage
from pint_live.ui.settings_page import WEBSITE, SettingsPage, open_link
from pint_live.ui.switches_page import SwitchesPage
from pint_live.ui.widgets import SEMIBOLD, Button, Card, Label, Toast, column, row
from pint_live.ui.wording import switches, when
from pint_live.ui.workspaces import EncryptedWorkspaces, WORKSPACES

SWITCHES, RESULTS, MAP, COMPARE, SETTINGS = "switches", "results", "map", "compare", "settings"
_POLLS = "PiNT Live polls (*.json)"
_WORKBOOKS = "Excel workbooks (*.xlsx)"
_MAC = sys.platform == "darwin"
_TITLE_BAR = 46             # on a Mac, the height left for the window's own buttons


def asset(name: str) -> str:
    return str(Path(__file__).with_name("assets") / name)


class NavButton(QPushButton):
    def __init__(self, icon: str, text: str, kind: str = ""):
        super().__init__(text)
        self._icon = icon
        self.badge = ""
        self.setProperty("kind", kind)
        self.setCheckable(not kind)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setIconSize(QSize(25, 18))
        self.retheme()

    def retheme(self) -> None:
        self.setIcon(icons.icon(self._icon, "accent" if self.property("kind") else "muted", 18, checked="accent", gap=7))

    def set_badge(self, text: str) -> None:
        self.badge = text
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setFont(theme.font(12))
        painter.setPen(theme.colour("muted"))
        painter.drawText(self.rect().adjusted(0, 0, -12, 0), Qt.AlignRight | Qt.AlignVCenter, self.badge)


class _Brand(QWidget):
    """The app's icon and name."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(32)
        self._mark = QPixmap(asset("pint-live.png"))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        scale = self.devicePixelRatioF()
        mark = self._mark.scaled(round(30 * scale), round(30 * scale), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        mark.setDevicePixelRatio(scale)
        painter.drawPixmap(0, 1, mark)
        painter.setFont(theme.font(16, SEMIBOLD))
        painter.setPen(theme.colour("text"))
        painter.drawText(self.rect().adjusted(40, 0, 0, 0), Qt.AlignVCenter, "PiNT Live")


class MainWindow(QWidget):
    _staged = Signal(object, object, str)       # workers only emit; Qt delivers these on the main thread
    _polled = Signal(object, bool, object)
    _exported = Signal(object, str)

    def __init__(self, *, allow_launch_check: bool = True):
        super().__init__()
        self.setObjectName("window")
        self.setAccessibleName("PiNT Live")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setMinimumSize(1000, 560)
        if _MAC:                                # run the page up behind the window's own buttons
            self.setWindowFlags(self.windowFlags() | Qt.ExpandedClientAreaHint | Qt.NoTitleBarBackgroundHint)
            self.setAttribute(Qt.WA_ContentsMarginsRespectsSafeArea, False)
        else:
            self.setWindowTitle("PiNT Live")    # a Mac would draw it over the page
        self.sheets: list = []
        self.space = Workspace()
        self.polling = False
        self.exporting: list | None = None      # the results being written to a workbook
        self._stop = threading.Event()
        self._export_thread: threading.Thread | None = None
        self._folder = Path(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation))
        self._file = ""                         # the saved poll on screen, if there is one
        self._done = self._read = self._due = 0
        self._first_part: dict = {}             # read before a retry with newly approved keys
        self._changed_failure = False
        # About closing: a question is up, the answer was yes, or it waits for an export (see _carry_on).
        self._asking = self._sure = self._leaving = False
        self.updates = updates.UpdateController(allow_launch_check=allow_launch_check)

        self.toast = Toast(self)
        self.workspaces = EncryptedWorkspaces(self)
        self.switches, self.results, self.map_page, self.comparison = self._data_pages(self.space)
        choice = update_settings.appearance((theme.MIDNIGHT, theme.DAYLIGHT, theme.SYSTEM), theme.MIDNIGHT)
        self.settings = SettingsPage(
            self.updates, appearance=choice, set_appearance=self._set_appearance, download=self._download_update,
            show_file=lambda: reveal(self.updates.path), licences=self._licences)
        self.pages = {
            SWITCHES: self.switches, RESULTS: self.results, MAP: self.map_page,
            COMPARE: self.comparison, SETTINGS: self.settings,
        }
        self._stack = QStackedWidget()
        for page in self.pages.values():
            self._stack.addWidget(page)
        body = row(self._sidebar(), self._stack, spacing=0)
        body.setStretch(1, 1)
        self.setLayout(body)
        self.toast.raise_()

        self._staged.connect(self._on_stage)
        self._polled.connect(self._on_polled)
        self._exported.connect(self._on_exported)
        self.switches.changed.connect(self._show_state)
        self.updates.changed.connect(self._show_update)
        self._actions()
        self._show_state()
        self.go(SWITCHES)
        self.switches.entry.setFocus()
        self.retheme()
        self.updates.check(automatic=True)

    # ── Layout ─────────────────────────────────────────────────────────────

    def retheme(self) -> None:
        """Colour the title bar to match. Windows 10 refuses this and keeps its own."""
        if sys.platform != "win32":
            return
        for attribute, name in ((35, "sidebar"), (36, "muted")):    # DWMWA_CAPTION_COLOR, DWMWA_TEXT_COLOR
            colour = theme.colour(name)
            value = ctypes.c_uint32(colour.red() | colour.green() << 8 | colour.blue() << 16)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(int(self.winId())), attribute, ctypes.byref(value), ctypes.sizeof(value))

    def _data_pages(self, space):
        switches = SwitchesPage(
            space, poll=self.poll, retry=self.retry, stop=self.stop, open_poll=self.open_poll, say=self.toast.say)
        results = ResultsPage(
            space, open_poll=self.open_poll, save_poll=self.save_poll, compare=self.compare, export=self.export,
            addresses=self.address_data, retry=self.retry, show_switches=lambda: self.go(SWITCHES))
        map_page = MapPage(open_poll=self.open_poll, show_port=self._show_port)
        comparison = ComparePage(choose=self.compare, open_poll=self.open_poll)
        return switches, results, map_page, comparison

    def replace_session(self, space: Workspace, filename: str, *, protected: bool) -> bool:
        """Prepare every view before retiring the old session. Never reuse login widgets."""
        try:
            fresh = self._data_pages(space)
            switches, results, map_page, comparison = fresh
            switches.refresh()
            if space.results:
                results.show_results()
                map_page.set_poll(space.poll)
                comparison.reset(True)
        except Exception:
            dialogs.tell(self, "Cannot show workspace", "This data could not be displayed. Your session is unchanged.")
            return False

        self.toast.clear()
        self.switches.changed.disconnect(self._show_state)
        self.space.clear_session()
        for name, page in zip((SWITCHES, RESULTS, MAP, COMPARE), fresh):
            old = self.pages[name]
            old.setEnabled(False)
            for field in old.findChildren(QLineEdit):
                field.blockSignals(True)
                field.setText("")
            self._stack.removeWidget(old)
            old.hide()
            old.deleteLater()
            self.pages[name] = page
            self._stack.addWidget(page)
        self.space = space
        self.switches, self.results, self.map_page, self.comparison = fresh
        self.switches.changed.connect(self._show_state)
        self.workspaces.protected = protected
        self.workspaces.saved_targets = self.workspaces.targets() if protected else []
        self._file = filename
        self._folder = Path(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation))
        self._done = self._read = self._due = 0
        self._first_part = {}
        self._changed_failure = False
        self._export_thread = None
        self._show_state()
        self._show_unpolled()
        self.go(RESULTS if space.results else SWITCHES)
        return True

    def choose_workspace(self) -> Path | None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Open encrypted workspace", str(self._folder), WORKSPACES, options=QFileDialog.DontResolveSymlinks)
        return Path(path) if path else None

    def confirm_plain_copy(self) -> bool:
        return self.workspaces.confirm_plain("Copy the selected switch data as unencrypted text?")

    def _sidebar(self) -> QWidget:
        self.nav = {
            SWITCHES: NavButton("switches", "Switches"), RESULTS: NavButton("results", "Results"),
            MAP: NavButton("map", "Map"), COMPARE: NavButton("compare", "Compare"), SETTINGS: NavButton("settings", "Settings"),
        }
        group = QButtonGroup(self)
        for name, button in self.nav.items():
            group.addButton(button)
            # VoiceOver and other accessibility tools check the button without clicking it.
            button.toggled.connect(lambda on, name=name: on and self.go(name))
            button.clicked.connect(lambda _, name=name: self.go(name))
        self._poll_label = Label("Polling", weight=SEMIBOLD)
        self._poll_count = Label(size=12, tone="muted")
        self._poll_bar = QProgressBar(textVisible=False)
        self._poll_stop = Button(icon="stop", kind="icon", on_click=self.stop, tip_text="Stop polling", icon_size=14)
        self._poll_card = Card(column(
            row(self._poll_label, None, self._poll_count, self._poll_stop, spacing=4), self._poll_bar,
            spacing=5, margins=(12, 5, 6, 13)))
        self._poll_bar.setContentsMargins(0, 0, 6, 0)
        self.update_button = NavButton("download", "", kind="update")
        self.update_button.clicked.connect(lambda: self.go(SETTINGS))
        self.update_button.hide()
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(212)
        sidebar.setLayout(column(
            _Brand(), 14, self.nav[SWITCHES], self.nav[RESULTS], self.nav[MAP], self.nav[COMPARE], None, self._poll_card, 4,
            self.workspaces.button, self.update_button, self.nav[SETTINGS], spacing=4, margins=(12, _TITLE_BAR if _MAC else 20, 12, 14)))
        return sidebar

    def _actions(self) -> None:
        def action(text: str, run, keys="", role=None) -> QAction:
            item = QAction(text, self)
            if keys:
                item.setShortcut(QKeySequence(keys))
            if role is not None:
                item.setMenuRole(role)
            # A sheet is over the window, so its question comes first.
            item.triggered.connect(lambda: None if self.sheets or self.workspaces.busy else run())
            self.addAction(item)
            return item

        self._poll_action = action("Poll switches", self.poll, "Ctrl+R")
        self._stop_action = action("Stop polling", self.stop, "Ctrl+.")
        self._save_action = action("Save poll…", self.save_poll, QKeySequence.Save)
        self._export_action = action("Export all rows to Excel…", lambda: self.export(False), "Ctrl+E")
        self._export_action.setToolTip(EXPORT_SCOPE)
        self._open_action = action("Open poll…", self.open_poll, QKeySequence.Open)
        workspace_actions = self.workspaces.actions(action)
        find = action("Find", self._find, QKeySequence.Find)
        places = [
            action(name.title(), lambda name=name: self.go(name), f"Ctrl+{number}")
            for number, name in enumerate((SWITCHES, RESULTS, COMPARE, MAP), start=1)
        ]
        settings = action("Settings…", lambda: self.go(SETTINGS), "Ctrl+,", QAction.PreferencesRole)
        if QApplication.platformName() != "cocoa":
            return                              # a menu bar inside the window would only repeat its buttons
        about = action("About PiNT Live", lambda: self.go(SETTINGS), role=QAction.AboutRole)
        bar = QMenuBar(self)
        for title, items in {
            "File": [self._open_action, self._save_action, None, *workspace_actions, None,
                     self._export_action, settings, about],
            "Switches": [self._poll_action, self._stop_action],
            "View": [*places, None, find],
            "Help": [action("PiNT Live website", lambda: open_link(WEBSITE))],
        }.items():
            shown = bar.addMenu(title)
            for item in items:
                shown.addSeparator() if item is None else shown.addAction(item)

    def go(self, name: str) -> None:
        page = self.pages[name]
        self.nav[name].setChecked(True)
        self._stack.setCurrentWidget(page)
        # Onto the page's list, or the page itself. Otherwise Qt picks out its first button.
        if not self.sheets:                     # an open sheet keeps the keyboard
            (page.main if page.main.isVisibleTo(page) else page).setFocus()

    def show_map_port(self, switch, port):
        self.go(MAP)
        self.map_page.show_port(switch, port)

    def _show_port(self, switch, port: str) -> None:
        self.go(RESULTS)
        self.results.show_port(switch, port)

    def _find(self) -> None:
        if self._stack.currentWidget() is self.map_page and self.map_page.graph.switches:
            self.map_page.search.setFocus()
            self.map_page.search.selectAll()
        elif self.space.results:
            self.go(RESULTS)
            self.results.search.setFocus()
            self.results.search.selectAll()

    def _show_state(self) -> None:
        """Offer only what can be done now."""
        have = bool(self.space.results)
        idle = not self.polling
        self.nav[SWITCHES].set_badge(f"{len(self.space.switches):,}" if self.space.switches else "")
        self.nav[RESULTS].set_badge(f"{len(self.space.results):,}" if have else "")
        for control in (
            self.results.open_button, self.switches.open_button, self.map_page.open_button,
            self.comparison.open_button, self._open_action,
        ):
            control.setEnabled(idle)
        for control in (
            self.results.save_button, self.results.compare_button, self.comparison.choose_button,
            self.comparison.empty_button, self._save_action,
        ):
            control.setEnabled(have and idle)
        self.results.set_failed(len(self.space.failed))
        can_export = have and idle and not self.exporting
        self.results.suspect_button.setEnabled(can_export)
        self.results.export_button.setEnabled(can_export)
        self.results.export_button.setText("Exporting…" if self.exporting else "Export")
        self._export_action.setEnabled(can_export)
        self.results.raw_action.setEnabled(any(switch.raw_outputs for switch in self.space.results))
        self._poll_action.setEnabled(idle and bool(self.space.switches))
        self._stop_action.setEnabled(self.polling)
        self._poll_card.setVisible(self.polling)
        self.results.set_subtitle(self._describe())
        self.workspaces.refresh()

    def _describe(self) -> str:
        if not self.space.results:
            return "Polling now" if self.polling else "Nothing polled yet"
        taken = when(self.space.poll.taken_at)
        if self.space.opened:
            by = f", read by PiNT Live {self.space.app_version}" if self.space.app_version != __version__ else ""
            prefix = "Unsaved changes to poll" if self.space.unsaved else "Saved poll"
            return f"{prefix} from {taken}{by}  ·  {self._file}"
        return f"Polled {taken}  ·  {'Not saved' if self.space.unsaved else 'Saved'}"

    def _unkept(self, *, exported_is_enough: bool = True) -> str:
        """Say how clearing the results would lose them, or nothing if they have been kept."""
        space = self.space
        if space.at_risk:
            why = "are still being exported" if self.exporting is space.results else "have not been saved or exported"
        elif space.unsaved and not exported_is_enough:
            why = "have been exported, but not saved as a poll"
        else:
            return ""
        return f"The results of your last poll {why}."

    def _may_lose(self, what: str, title: str, how: str, action: str) -> bool:
        """Ask first, if there is anything to lose."""
        return not what or dialogs.ask(self, title, f"{what} {how}", action, danger=True)

    # ── Polling ────────────────────────────────────────────────────────────

    def retry(self) -> None:
        self.poll(retry=True)

    def poll(self, *, retry: bool = False, av: bool = False, approved: set[str] | None = None) -> None:
        selected = approved
        vlans, expected = (), ()
        due = self.space.to_poll(retry=retry)
        if approved is not None:
            due = [switch for switch in due if switch.row_id in approved]
        elif av or (retry and self.space.av_vlans):
            selected = {switch.row_id for switch in self.switches.table.selection()}
            if av and not selected:
                selected = {switch.row_id for switch in due}
            due = [switch for switch in due if switch.row_id in selected]
            if not due:
                self.go(SWITCHES)
                self.toast.say("Select the switches to retry." if retry else "Add switches for an AV poll.")
                return
        if self.polling or not due:
            return
        self._carry_on()
        have_logins = all(map(self.space.has_login, due))
        if not retry and have_logins and not self._may_lose(
            self._unkept(), "Poll again?", "Polling again clears them.", "Poll",
        ):
            return
        if not have_logins:
            self.go(SWITCHES)
        if not self.switches.ready_to_poll(retry=retry, selected=selected):
            return
        if av and not retry:
            form = AvScope(self, len(due), everything=len(due) == len(self.space.switches))
            scope = form.run(form.vlans)
            if not scope:
                return
            vlans, expected = scope
        keep_addresses = False
        review = self.space.needs_address_review(retry=retry, selected=selected)
        if review:
            title = "Retry a changed switch address?" if retry else "Start a new poll?"
            keep_addresses = self._review_addresses(title)
            if keep_addresses is None:
                return
        jobs = self.space.start(retry=retry, selected=selected, av_vlans=vlans, expect_querier=expected,
                                keep_addresses=keep_addresses,
                                power=self.switches.power.isChecked(), fibre=self.switches.fibre.isChecked())
        if not jobs:
            return
        self.go(SWITCHES)
        if not retry:
            self.switches.power.setChecked(False)
            self.switches.fibre.setChecked(False)
        self.polling = True
        self._stop.clear()
        self._done, self._read, self._due = 0, 0, len(jobs)
        if approved is None:
            self._first_part = {}
        self._changed_failure = False
        self.results.banner.hide()
        if not retry or (review and not keep_addresses):
            # Previous successful rows remain visible during a retry. Drop old matches now.
            self.results.clear_filters()
            self.results.show_results(polling=True)
        if not retry:
            self._file = ""
            self.map_page.set_poll(self.space.poll)
            self.comparison.reset(False)
        self.switches.start([job["row_id"] for job in jobs], retry=retry)
        self._show_progress()
        self._show_state()
        try:
            threading.Thread(target=self._poll_worker, args=(jobs, self.space.at_once), daemon=True).start()
        except RuntimeError:
            reason = NOT_STARTED
            failures = {job["row_id"]: (None, reason) for job in jobs}
            for row_id in failures:
                self.switches.show_stage(row_id, Stage.FAILED, reason)
            self._on_polled(failures, False)

    def _poll_worker(self, jobs: list[dict], at_once: int) -> None:
        reviews = {}
        try:
            *_, stopped, outcomes = run_poll(
                jobs, self._stop, at_once, open_session, self._staged.emit, lambda _: None,
                on_key=reviews.__setitem__,
            )
        except Exception as error:
            stopped = self._stop.is_set()
            outcomes = {job["row_id"]: (None, friendly_poll_error(error)) for job in jobs}
        _emit(self._polled, outcomes, stopped, reviews)

    def stop(self) -> None:
        """Finish the command each switch is on, and keep what has been read."""
        self._stop.set()
        for button in (self._poll_stop, self.switches.stop_button):
            button.setEnabled(False)
        self._poll_label.setText("Stopping…")

    def _on_stage(self, row_id: str, stage, detail: str) -> None:
        self.switches.show_stage(row_id, stage, detail)
        if stage in (stage.COLLECTED, stage.INCOMPLETE, stage.FAILED):
            self._done += 1
            if stage is not stage.FAILED:
                self._read += 1
            elif self.space.failure_changes_poll(row_id, detail):
                self._changed_failure = True
            self._show_progress()

    def _show_progress(self) -> None:
        self._poll_label.setText("Stopping…" if self._stop.is_set() else "Polling")
        self._poll_count.setText(f"{self._done:,} of {self._due:,}")
        self._poll_bar.setMaximum(self._due)
        self._poll_bar.setValue(self._done)

    def _on_polled(self, outcomes: dict, stopped: bool, reviews=None) -> None:
        self.polling = False
        self._poll_stop.setEnabled(True)
        self.space.finish(outcomes)
        self.switches.finish()
        self.results.show_results()
        self.map_page.set_poll(self.space.poll)
        self.comparison.reset(bool(self.space.results))
        self._show_state()
        self._show_unpolled()
        # A retry with newly approved keys ends the same poll, so count both parts.
        outcomes = self._first_part | outcomes
        self._first_part = {}
        if reviews and not stopped:
            approved = self._review_keys(reviews)
            if approved:
                self._first_part = outcomes
                self.poll(retry=True, approved=approved)
                return
        self._show_outcome(outcomes, stopped)

    def _review_keys(self, reviews: dict[str, KeyReview]) -> set[str]:
        """Only retry unchanged SSH destinations, even if the list was edited mid-poll."""
        def current():
            if self.space.protocol != "SSH" or self._stop.is_set() or not self.isVisible():
                return {}
            return {
                switch.row_id: reviews[switch.row_id]
                for switch in self.space.to_poll(retry=True)
                if switch.row_id in reviews and switch.host.lower() == reviews[switch.row_id].address
            }

        pending = current()
        if not pending:
            return set()
        self._carry_on()
        approved = dialogs.review_host_keys(self, pending)
        # A menu opened during the poll can still edit rows in the sheet's event loop.
        approved = approved.intersection(pending, current())
        if not approved:
            return set()
        try:
            save_approved([key for row_id, key in pending.items() if row_id in approved])
        except HostKeyError as error:
            dialogs.tell(self, "SSH host keys were not saved", str(error))
            return set()
        return approved

    def _show_outcome(self, outcomes: dict, stopped: bool) -> None:
        """Move on to the results, or say how the poll went if that would interrupt something."""
        read = sum(parsed is not None for parsed, _ in outcomes.values())
        failed = sum(error is not None for _, error in outcomes.values())
        page = self._stack.currentWidget()
        if not read and stopped:
            self.toast.say("Stopped before any switch finished", icon="info")
        elif not read:
            self.toast.say("No switch could be read. The reasons are in the list", icon="warning")
        elif page is self.switches and not self.sheets and not _in_use():
            self.go(RESULTS)
        elif page is not self.results:
            show = () if self.sheets else ("Show results", lambda: self.go(RESULTS))      # not behind a dialog
            self.toast.say(
                f"{switches(read)} read" + (f", {failed:,} not read" if failed else ""),
                *show, icon="warning" if failed else "check")

    def _show_unpolled(self) -> None:
        """Say which switches are missing from the results, and why."""
        missing = self.space.unpolled
        if not missing or not self.space.results:
            self.results.banner.hide()
            return
        named = "; ".join(f"{item.host} ({item.reason})" for item in missing[:3])
        more = f"; and {len(missing) - 3:,} more" if len(missing) > 3 else ""
        self.results.show_missing(
            f"{switches(len(missing))} not read: {named}{more}", show=not self.space.opened)

    # ── Saved polls ────────────────────────────────────────────────────────

    def open_poll(self) -> None:
        """Show a saved poll in place of the results on screen."""
        if self.polling or self.workspaces.busy or (self.workspaces.protected and not self.workspaces.ready()):
            return
        previous_folder = self._folder
        chosen = self._choose_poll("Open a saved poll")
        if chosen is None:
            return
        if self.workspaces.protected:
            # A plain JSON open must never inherit credentials, targets or imports.
            self._folder = previous_folder
            self.workspaces.busy = True
            try:
                if not dialogs.ask(self, "Leave the encrypted workspace?",
                                   "Opening plain JSON clears all targets, logins and imports. "
                                   "Save will write unencrypted JSON again.", "Continue", danger=True):
                    return
                if self.workspaces.may_leave("Leave this workspace?"):
                    space = Workspace()
                    space.open(chosen[0])
                    self.replace_session(space, chosen[1], protected=False)
            finally:
                self.workspaces.busy = False
                self.workspaces.refresh()
            return
        # Only a saved poll can be opened again or compared, and Open is easily taken for Compare.
        what = self._unkept(exported_is_enough=False)
        if not self._may_lose(what, "Replace these results?", "Opening this poll replaces them.", "Replace"):
            self._folder = previous_folder
            return
        keep_addresses = self._review_addresses("Open this saved poll?")
        if keep_addresses is None:
            self._folder = previous_folder
            return
        poll, self._file = chosen
        self.space.open(poll, keep_addresses=keep_addresses)
        self.switches.forget_status()
        self.results.clear_filters()
        self.results.show_results()
        self.map_page.set_poll(self.space.poll)
        self.comparison.reset(True)
        self._show_state()
        self._show_unpolled()
        self.go(RESULTS)

    def _choose_poll(self, title: str) -> tuple[Poll, str] | None:
        self._carry_on()
        path, _ = QFileDialog.getOpenFileName(self, title, str(self._folder), _POLLS)
        if not path:
            return None
        try:
            poll = load_poll(Path(path))
        except SavedPollError as error:
            dialogs.tell(self, "This poll could not be opened", f"{Path(path).name}\n\n{error}")
            return None
        self._folder = Path(path).parent
        return poll, Path(path).name

    def save_poll(self) -> None:
        if self.workspaces.protected:
            self.workspaces.save()
        else:
            self.export_json()

    def export_json(self) -> None:
        if self.polling or self.workspaces.busy or not self.space.results:
            return
        poll = self.space.poll
        path = self._save_as("Save poll", f"pint_live_poll_{poll.taken_at:%Y%m%d_%H%M%S}", "json", _POLLS)
        if path is None:
            return
        if not self.workspaces.confirm_plain("Export the complete poll as JSON, including hidden rows and "
                                             "failed hosts? Imported addresses and raw output are excluded.", path):
            return
        try:
            saved = save_poll(poll, path)
        except Exception as error:
            dialogs.tell(self, "The poll was not saved", str(error))
            return
        if not self.workspaces.protected:
            self.space.unsaved = self.space.at_risk = False
            self._file = saved.name
        self._show_state()
        self.toast.say(f"Saved {saved.name}", _SHOW, lambda: reveal(saved))

    def compare(self) -> None:
        """Compare the results on screen with a saved poll, whichever came first."""
        if self.polling or not self.space.results:
            return
        chosen = self._choose_poll("Compare with a saved poll")
        if chosen is not None:
            self.comparison.show_comparison(compare_polls(chosen[0], self.space.poll))
            self.go(COMPARE)

    def _save_as(self, title: str, name: str, suffix: str, kind: str) -> Path | None:
        self._carry_on()
        dialog = QFileDialog(self, title, str(self._folder), kind)
        dialog.setAcceptMode(QFileDialog.AcceptSave)
        if kind == WORKSPACES:
            dialog.setOption(QFileDialog.DontConfirmOverwrite, True)  # New copies only. Never promise replacement.
            dialog.setOption(QFileDialog.DontResolveSymlinks, True)
        dialog.setDefaultSuffix(suffix)
        dialog.selectFile(f"{name}.{suffix}")
        if not dialog.exec():
            return None
        path = Path(dialog.selectedFiles()[0])
        self._folder = path.parent
        return path

    # ── Address files ──────────────────────────────────────────────────────

    def _review_addresses(self, title: str) -> bool | None:
        if self.space.addresses is None:
            return False
        form = dialogs.AddressReview(self, self.space.addresses, title)
        return form.run(form.accept_button)

    def address_data(self) -> None:
        dialogs.AddressData(
            self, self.space, load_arp=self._load_arp, load_dhcp=self._load_dhcp, clear=self._clear_addresses).run()

    def _load_arp(self) -> None:
        paths = self._choose_files("Load ARP lists", _WORKBOOKS)
        if paths:
            self._add_addresses(*load_arp_xlsx_many(paths))

    def _load_dhcp(self, assignment: str) -> None:
        paths = self._choose_files(
            "Load DHCP exports", f"DHCP exports (*.txt *.csv *.tsv *.xlsx);;Text or CSV (*.txt *.csv *.tsv);;{_WORKBOOKS}")
        if paths:
            self._add_addresses(*load_dhcp_many(paths, default_assignment=assignment))

    def _choose_files(self, title: str, kind: str) -> list[str]:
        self._carry_on()
        paths, _ = QFileDialog.getOpenFileNames(self, title, str(self._folder), kind)
        if paths:
            self._folder = Path(paths[0]).parent
        return paths

    def _add_addresses(self, table: ArpTable, errors: list) -> None:
        """Keep the usable files and explain the rest."""
        self.space.add_addresses(table)
        if table.entries:
            self.results.show_results()
        if errors:
            dialogs.tell(self, "Some files could not be loaded", "\n\n".join(f"{path.name}\n{reason}" for path, reason in errors))
        elif not table.entries:
            dialogs.tell(self, "Nothing to load", "No rows with both an IP address and a MAC were found.")

    def _clear_addresses(self) -> None:
        self.space.addresses = None
        self.results.show_results()

    # ── Export ─────────────────────────────────────────────────────────────

    def export(self, raw: bool) -> None:
        if self.polling or self.exporting or not self.space.results:
            return
        if raw and self.space.av_vlans:
            return
        if raw and not dialogs.ask(
            self, "Include raw CLI output?",
            "Raw output may include running configurations, password hashes, SNMP "
            "communities, usernames, IP addresses and other sensitive client data.\n\n" + EXPORT_SCOPE,
            "Include it", danger=True,
        ):
            return
        title = "Export all rows to Excel"
        if self.space.addresses is not None:
            title += " with ARP/DHCP matches"
        path = self._save_as(title, f"pint_live_export_{datetime.now():%Y%m%d_%H%M%S}", "xlsx", _WORKBOOKS)
        if path is None:
            return
        scope = "Export all rows to Excel, including hidden rows"
        if self.space.addresses is not None:
            scope += ", imported ARP/DHCP matches"
        if self.space.port_baseline:
            scope += ", comparison data"
        if raw:
            scope += ", raw CLI output"
        if not self.workspaces.confirm_plain(scope + "?", path):
            return
        # Loading another address file changes the table in place, so export a copy of it.
        addresses = ArpTable(entries=self.space.addresses.entries) if self.space.addresses is not None else None
        self.exporting = self.space.results
        self._show_state()
        # Not a daemon: closing the app waits for a complete workbook.
        baseline = self.space.port_baseline
        # The whole poll, so that the workbook also lists the switches that failed.
        self._export_thread = threading.Thread(
            target=self._export_worker, args=(self.space.poll, path, addresses, raw, baseline), daemon=False)
        try:
            self._export_thread.start()
        except RuntimeError:
            self._export_thread = None
            self._on_exported(None, "Could not start the export. Please try again.")

    def _export_worker(self, results, path: Path, addresses: ArpTable | None, raw: bool, baseline: Poll | None) -> None:
        try:
            options = {"port_baseline": baseline} if baseline else {}
            saved = excel.export(results, path, arp_table=addresses, include_raw_outputs=raw, **options)
        except Exception as error:
            _emit(self._exported, None, str(error))
        else:
            _emit(self._exported, saved, "")

    def _on_exported(self, saved: Path | None, problem: str) -> None:
        leaving, self._leaving = self._leaving, False
        if saved is not None and self.exporting is self.space.results and not self.workspaces.protected:
            self.space.at_risk = False
        self.exporting = None
        self._show_state()
        if saved is None:
            if leaving:
                self._come_forward()
            dialogs.tell(self, "The workbook was not saved", problem)
        elif leaving:
            self.close()
        else:
            self.toast.say(f"Saved {saved.name}", "Open", lambda: open_file(saved))

    # ── Settings ───────────────────────────────────────────────────────────

    def _set_appearance(self, choice: str) -> None:
        theme.apply(choice)
        try:
            update_settings.save_appearance(choice)
        except (OSError, ValueError, RuntimeError):
            self.toast.say("The appearance could not be remembered for next time", icon="warning")

    def _show_update(self) -> None:
        release = self.updates.release
        self.update_button.setVisible(release is not None)
        if release is not None:
            self.update_button.setText(f"Update to {release.version}")

    def _download_update(self) -> None:
        self._carry_on()
        folder = QFileDialog.getExistingDirectory(self, "Choose where to save the update", str(self._folder))
        if folder:
            self.updates.download(Path(folder))

    def _licences(self) -> None:
        notices = Path(asset("licences.txt"))   # written into each packaged build
        dialogs.Licences(
            self, notices.read_text(encoding="utf-8") if notices.is_file()
            else "This copy is running from source, so each package's licence is installed beside it.",
        ).run()

    # ── Window ─────────────────────────────────────────────────────────────

    def _on_title_bar(self, event) -> bool:
        return _MAC and event.button() == Qt.LeftButton and event.position().y() < _TITLE_BAR and not self.sheets

    def mousePressEvent(self, event) -> None:
        if self._on_title_bar(event):
            self.windowHandle().startSystemMove()

    def mouseDoubleClickEvent(self, event) -> None:
        if self._on_title_bar(event):
            self.showNormal() if self.isMaximized() else self.showMaximized()

    def closeEvent(self, event) -> None:
        if self.workspaces.busy:
            event.ignore()
            if self.sheets:
                self.sheets[-1].close_with(None)
            return
        if self.space.stop_counter_check:
            self.space.stop_counter_check()
        if not self._sure and (self.exporting or self._losing()[0]):
            # Turn this down first. Qt would destroy the window if it were closed again during a question.
            event.ignore()
            if self.exporting:      # or nobody would hear that it had failed
                self._leaving = True
                self.toast.say("Closing once the export has finished", icon="info")
            elif self._asking:
                self._come_forward()
            else:
                self._asking = True
                QTimer.singleShot(0, self._ask_to_close)
            return
        self._stop.set()
        self.updates.shutdown()
        for sheet in list(self.sheets):
            sheet.close_with(None)
        super().closeEvent(event)

    def _carry_on(self) -> None:
        """Stay open after all, if the window was closed during an export and is being used again."""
        if self._leaving:
            self._leaving = False
            self.toast.hide()

    def _losing(self) -> tuple[str, str]:
        """What closing now would lose, and how. The first is empty if there is nothing."""
        if self.polling and self._read:
            return "The poll is still running.", "Closing loses what it has read."
        if self.polling and self._changed_failure:
            return "Retry is still running.", "Closing loses the updated failure details."
        if self.workspaces.protected and self.workspaces.pending():
            return f"You have unsaved {self.workspaces.pending()}.", "Closing loses them."
        return self._unkept(), "Closing loses them."

    def _ask_to_close(self) -> None:
        try:
            self._come_forward()
            what, how = self._losing()
            if self.workspaces.protected and not self.polling and not self.sheets:
                self.workspaces.busy = True
                try:
                    leave = self.workspaces.may_leave("Close PiNT Live?")
                finally:
                    self.workspaces.busy = False
                    self.workspaces.refresh()
            else:
                leave = self._may_lose(what, "Close PiNT Live?", how, "Close")
            if leave:
                self._sure = True
                self.close()
        finally:
            self._asking = False

    def _come_forward(self) -> None:
        """In a minimised window, a question would look as if nothing had happened."""
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.raise_()
        self.activateWindow()

    def wait_for_export(self) -> None:
        if self._export_thread is not None:
            self._export_thread.join()


_SHOW = "Show in Finder" if _MAC else "Show in folder"


def _in_use() -> bool:
    """Whether someone is typing or has a menu open, so the page should stay where it is."""
    return isinstance(QApplication.focusWidget(), QLineEdit) or QApplication.activePopupWidget() is not None


def _emit(signal, *args) -> None:
    """Tell the window something, if it is still open."""
    try:
        signal.emit(*args)
    except RuntimeError:
        pass


def open_file(path: Path) -> None:
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def reveal(path: Path) -> None:
    """Show a file where it is saved."""
    if _MAC:
        subprocess.Popen(["open", "-R", str(path)])
    elif sys.platform == "win32":
        subprocess.Popen(f'explorer /select,"{path}"')
    else:
        open_file(path.parent)


def _tidy_memory(window: MainWindow) -> QTimer:
    """Collect garbage on the main thread only. A worker thread that collected a widget would crash Qt."""
    gc.disable()
    gc.collect()
    gc.freeze()
    turn = 0

    def collect() -> None:
        nonlocal turn
        turn += 1
        busy = window.polling or window.exporting or window.workspaces.busy
        gc.collect(2 if turn % 60 == 0 and not busy else 1 if turn % 10 == 0 else 0)

    timer = QTimer(window, interval=1000)
    timer.timeout.connect(collect)
    timer.start()
    return timer


def start(*, allow_launch_check: bool = True) -> tuple[QApplication, MainWindow]:
    """Open the window in the middle of the screen."""
    app = QApplication(sys.argv)
    app.setApplicationName("PiNT Live")
    app.setApplicationDisplayName("PiNT Live")
    app.setApplicationVersion(__version__)
    app.setWindowIcon(QIcon(asset("pint-live.png")))
    theme.prepare(app)
    theme.apply(update_settings.appearance((theme.MIDNIGHT, theme.DAYLIGHT, theme.SYSTEM), theme.MIDNIGHT))
    window = MainWindow(allow_launch_check=allow_launch_check)
    room = window.screen().availableGeometry()
    size = QSize(min(1440, room.width() - 40), min(900, room.height() - 60))
    window.setMinimumSize(window.minimumSize().boundedTo(size))
    window.setGeometry(QStyle.alignedRect(Qt.LeftToRight, Qt.AlignCenter, size, room))
    window.show()
    _tidy_memory(window)
    return app, window


def main() -> int:
    app, window = start()
    result = app.exec()
    window.wait_for_export()
    return result


if __name__ == "__main__":
    sys.exit(main())
