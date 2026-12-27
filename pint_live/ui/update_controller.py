"""Check for and download updates in the background. The Settings page shows the progress."""

from __future__ import annotations

from http.client import HTTPException
from pathlib import Path
from threading import Event, Thread

from PySide6.QtCore import QObject, Signal

from pint_live import update_settings
from pint_live.updates import Cancelled, Release, UpdateError, check_for_updates, download_update

IDLE, CHECKING, AVAILABLE, DOWNLOADING, CANCELLING, SAVED = (
    "idle", "checking", "available", "downloading", "cancelling", "saved",
)


class UpdateController(QObject):
    changed = Signal()
    _checked = Signal(object, bool)         # workers only emit; Qt delivers these on the main thread
    _progressed = Signal(object)
    _finished = Signal(object)

    def __init__(self, *, allow_launch_check: bool = True):
        super().__init__()
        self.state = IDLE
        self.message = ""
        self.problem = False                # whether the message reports a failure
        self.release: Release | None = None
        self.received = 0
        self.path: Path | None = None
        self.automatic = allow_launch_check and update_settings.automatic_checks()
        self._stop = Event()
        self._checked.connect(self._on_checked)
        self._progressed.connect(self._on_progress)
        self._finished.connect(self._on_finished)

    def _set(self, state: str, message: str = "", *, problem: bool = False) -> None:
        self.state, self.message, self.problem = state, message, problem
        self.changed.emit()

    def set_automatic(self, enabled: bool) -> None:
        try:
            update_settings.save_automatic_checks(enabled)
        except (OSError, ValueError, RuntimeError):
            self._set(self.state, "Could not save this preference.", problem=True)
        else:
            self.automatic = enabled
            self.changed.emit()

    # ── Checking ───────────────────────────────────────────────────────────

    def check(self, *, automatic: bool = False) -> None:
        if self.state not in (IDLE, AVAILABLE) or automatic and not self.automatic:
            return
        self._set(CHECKING, "Checking for updates…")
        try:
            Thread(target=self._check, args=(automatic,), daemon=True).start()
        except RuntimeError:
            self._on_checked("Could not start the update check. Try again.", automatic)

    def _check(self, automatic: bool) -> None:
        try:
            result = check_for_updates()
        except UpdateError as error:
            result = str(error)
        except (OSError, HTTPException, ValueError, RecursionError):
            result = "Could not check GitHub. Check your connection and try again."
        self._emit(self._checked, result, automatic)

    def _on_checked(self, result, automatic: bool) -> None:
        if isinstance(result, Release) and (not automatic or self.automatic):
            self.release = result
            self._set(AVAILABLE, f"PiNT Live {result.version} is available.")
        elif automatic:
            self._set(IDLE)                 # nobody asked, so a failure is not worth mentioning
        else:
            self._set(IDLE, result or "PiNT Live is up to date.", problem=result is not None)

    # ── Downloading ────────────────────────────────────────────────────────

    def download(self, folder: Path) -> None:
        self._stop = Event()
        self.received = 0
        self._set(DOWNLOADING)
        # Not a daemon, so closing the app lets it clear up its unfinished file.
        try:
            Thread(target=self._download, args=(self.release, folder, self._stop), daemon=False).start()
        except RuntimeError:
            self._set(AVAILABLE, "Could not start the download. Try again.", problem=True)

    def _download(self, release: Release, folder: Path, stop: Event) -> None:
        percent = -1

        def progress(received: int) -> None:
            nonlocal percent
            current = received * 100 // release.size
            if current != percent:          # one update per point is plenty
                percent = current
                self._emit(self._progressed, received)

        try:
            result = download_update(release, folder, stop, progress)
        except Cancelled:
            result = None
        except FileExistsError:
            result = "A file with that name already exists. Choose another folder."
        except UpdateError as error:
            result = str(error)
        except (OSError, HTTPException, ValueError):
            result = "Download failed. Check your connection and choose a writable local folder."
        self._emit(self._finished, result)

    @staticmethod
    def _emit(signal, *args) -> None:
        try:
            signal.emit(*args)
        except RuntimeError:                # the window closed while this was running
            pass

    def _on_progress(self, received: int) -> None:
        if self.state == DOWNLOADING:
            self.received = received
            self.changed.emit()

    def _on_finished(self, result) -> None:
        if isinstance(result, Path):
            self.path = result
            self._set(SAVED, "File size and SHA-256 verified.")
        elif self._stop.is_set():
            self._set(AVAILABLE, "Download cancelled.")
        else:
            self._set(AVAILABLE, result, problem=True)

    def cancel(self) -> None:
        self._stop.set()
        self._set(CANCELLING, "Cancelling download…")

    def shutdown(self) -> None:
        self._stop.set()
