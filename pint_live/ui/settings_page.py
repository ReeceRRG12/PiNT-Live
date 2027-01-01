"""Appearance, updates and what the app is."""

from __future__ import annotations

import sys

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QTextDocument
from PySide6.QtWidgets import QProgressBar, QTextBrowser, QWidget

from pint_live import __version__
from pint_live.ui import theme
from pint_live.ui import update_controller as updates
from pint_live.ui.widgets import (
    SEMIBOLD, Button, Card, Label, Segmented, Toggle, column, row, rule, scrolling,
)

WEBSITE = "https://pinetworktools.com/live"
SOURCE = "https://github.com/ReeceRRG12/PiNT-Live"
EMAIL = "reece@pinetworktools.com"


def open_link(url: str) -> None:
    QDesktopServices.openUrl(QUrl(url))


class Notes(QTextBrowser):
    """Release notes from GitHub. Nothing they refer to is fetched, and only web links open."""

    def __init__(self):
        super().__init__()
        self.setAccessibleName("Release notes")
        self.setFixedHeight(230)
        self.setOpenLinks(False)
        self.anchorClicked.connect(lambda url: open_link(url.toString()) if url.scheme() == "https" else None)
        self._markdown = None

    def loadResource(self, kind, url):
        return None

    def show_notes(self, markdown: str) -> None:
        if markdown != self._markdown:      # or each step of a download would scroll back to the top
            self._markdown = markdown
            self.document().setMarkdown(
                markdown, QTextDocument.MarkdownDialectGitHub | QTextDocument.MarkdownNoHTML)


class SettingsPage(QWidget):
    def __init__(self, controller: updates.UpdateController, *, appearance: str, set_appearance, download, show_file, licences):
        super().__init__()
        self.setObjectName("page")
        self._updates = controller
        self.appearance = Segmented(
            [(theme.MIDNIGHT, "Midnight"), (theme.DAYLIGHT, "Daylight"), (theme.SYSTEM, "Match system")],
            appearance, "Appearance",
        )
        self.appearance.changed.connect(set_appearance)
        look = Card(row(
            column(Label("Appearance", 14, SEMIBOLD), Label("Dark, light, or whichever the computer is using.", tone="muted"), spacing=3),
            None, self.appearance, margins=(20, 16, 20, 16),
        ))

        self.check_button = Button("Check for updates", "retry", on_click=controller.check)
        self.status = Label(tone="muted", wrap=True)
        self.automatic = Toggle("Check for updates when PiNT Live opens", controller.automatic)
        self.automatic.toggled.connect(controller.set_automatic)
        self.notes = Notes()
        self.saved = Label(wrap=True, selectable=True)
        self.heading = Label(size=15, weight=SEMIBOLD, tone="accent")
        self.progress = QProgressBar(textVisible=False)
        self.detail = Label(size=12, tone="muted", wrap=True)
        self.unsigned = Label(
            "Open the disk image and drag PiNT Live into Applications. Follow macOS security prompts."
            if sys.platform == "darwin" else
            "This update is unsigned. Install it manually and follow your system's security prompts.",
            12, tone="warning", wrap=True)
        self.download_button = Button("Download…", "download", "primary", on_click=download)
        self.cancel_button = Button("Cancel", on_click=controller.cancel)
        self.show_button = Button("Show in Finder" if sys.platform == "darwin" else "Show in folder", "folder", on_click=show_file)
        self._release = QWidget()
        self._release.setLayout(column(
            rule(), 4, self.heading, self.saved, self.notes, self.progress, self.detail, self.unsigned,
            row(None, self.show_button, self.cancel_button, self.download_button), spacing=10,
        ))
        updating = Card(column(
            row(column(Label("Updates", 14, SEMIBOLD), self.status, spacing=3), self.check_button),
            row(Label("Check when PiNT Live opens"), None, self.automatic),
            self._release, spacing=14, margins=(20, 16, 20, 18),
        ))
        updating.layout().itemAt(0).layout().setStretch(0, 1)

        about = Card(column(
            Label("About PiNT Live", 14, SEMIBOLD),
            Label("Network documentation for Ruckus, Cisco IOS and HP/Aruba switches. PiNT Live reads each "
                  "switch's ports, VLANs, MAC addresses and neighbours, then exports them as a clear Excel "
                  "workbook. It never changes a switch's configuration.", tone="muted", wrap=True),
            Label(f"Version {__version__}, built by Reece Rainer", tone="muted"),
            row(Button("Website", "link", on_click=lambda: open_link(WEBSITE)),
                Button("Source code", "link", on_click=lambda: open_link(SOURCE)),
                Button("Email", "link", on_click=lambda: open_link(f"mailto:{EMAIL}"), tip_text=EMAIL),
                Button("Licences", on_click=licences), None),
            spacing=10, margins=(20, 16, 20, 18),
        ))
        content = QWidget()
        content.setMaximumWidth(760)
        content.setLayout(column(look, updating, about, None, spacing=14, margins=(0, 0, 12, 0)))
        area = scrolling(content)
        left, top, right, bottom = theme.PAGE
        self.setLayout(column(Label("Settings", 22, SEMIBOLD), area, spacing=16, margins=(left, top, right - 12, bottom)))
        controller.changed.connect(self._refresh)
        self._refresh()

    @property
    def main(self) -> QWidget:
        return self

    def _refresh(self) -> None:
        state, release = self._updates.state, self._updates.release
        busy = state in (updates.DOWNLOADING, updates.CANCELLING)
        saved = state == updates.SAVED
        about_release = release is not None and state != updates.CHECKING
        self.check_button.setEnabled(state in (updates.IDLE, updates.AVAILABLE))
        self.automatic.blockSignals(True)
        self.automatic.setChecked(self._updates.automatic)
        self.automatic.blockSignals(False)
        self.status.setText(self._updates.message or "Stable releases from GitHub. Downloads are optional.")
        self.status.set_tone("danger" if self._updates.problem else "success" if saved else "muted")
        self._release.setVisible(about_release)
        if not about_release:
            return
        path = self._updates.path
        if saved:
            how = ("Open the DMG in Finder and drag PiNT Live to Applications." if path.suffix == ".dmg"
                   else "Open the new portable EXE from File Explorer.")
            self.saved.setText(f"{path}\n\nExport any results you want to keep, then quit PiNT Live. {how}")
        else:
            self.notes.show_notes(release.notes or "No release notes were provided.")
        self.saved.setVisible(saved)
        self.notes.setVisible(not saved)
        self.heading.setText("Download complete" if saved else f"PiNT Live {release.version}")
        size, received = release.size, self._updates.received
        self.progress.setMaximum(100)
        self.progress.setValue(received * 100 // size)
        self.progress.setVisible(busy)
        if not busy:
            self.detail.setText(f"{release.filename}, {size / 1_000_000:.1f} MB")
        elif received < size:
            self.detail.setText(f"{received / size:.0%}, {received / 1_000_000:.1f} of {size / 1_000_000:.1f} MB")
        else:
            self.detail.setText("Checking the file size and SHA-256…")
        self.unsigned.setVisible(not saved)
        self.download_button.setVisible(not busy and not saved)
        self.cancel_button.setVisible(busy)
        self.cancel_button.setEnabled(state == updates.DOWNLOADING)
        self.show_button.setVisible(saved)
