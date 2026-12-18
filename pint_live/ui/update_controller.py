"""Run update work away from Tk and deliver results through the app queue."""

from __future__ import annotations

from http.client import HTTPException
from pathlib import Path
from queue import Queue
from threading import Event, Thread
from tkinter import filedialog

from pint_live import update_settings
from pint_live.updates import Cancelled, Release, UpdateError, check_for_updates, download_update
from pint_live.ui.update_dialog import UpdateDialog


def _check(messages: Queue, automatic: bool) -> None:
    try:
        result = check_for_updates()
    except UpdateError as error:
        result = str(error)
    except (OSError, HTTPException, ValueError, RecursionError):
        result = "Could not check GitHub. Check your connection and try again."
    messages.put(("update", "checked", result, automatic))


def _download(messages: Queue, release: Release, folder: Path, stop: Event) -> None:
    percent = -1

    def progress(received: int) -> None:
        # One event per percentage point keeps fast transfers from flooding Tk.
        nonlocal percent
        current = received * 100 // release.size
        if current != percent:
            percent = current
            messages.put(("update", "progress", received))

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
    messages.put(("update", "finished", result))


class UpdateController:
    def __init__(self, root, about, messages: Queue, *, allow_launch_check: bool = True):
        self.root = root
        self.about = about
        self.messages = messages
        self.dialog = None
        self._checking = False
        self._stop = Event()
        self._automatic = allow_launch_check and update_settings.automatic_checks()
        about.on_check = self.check
        about.on_auto_change = self._set_automatic
        about.set_automatic(self._automatic)
        if self._automatic:
            root.after_idle(lambda: self.check(automatic=True))

    def _set_automatic(self, enabled: bool) -> None:
        try:
            update_settings.save_automatic_checks(enabled)
        except (OSError, ValueError, RuntimeError):
            self.about.set_automatic(self._automatic)
            self.about.set_check_status("Could not save this preference.", self._checking)
        else:
            self._automatic = enabled

    def check(self, automatic: bool = False) -> None:
        if self._checking or (automatic and not self._automatic):
            return
        if self.dialog is not None:
            self.dialog.lift()
            return
        self._checking = True
        self.about.set_check_status("Checking for updates…", True)
        Thread(target=_check, args=(self.messages, automatic), daemon=True).start()

    def handle(self, kind: str, result, automatic: bool = False) -> None:
        """Called only on the Tk thread by PintLiveApp."""
        if kind == "checked":
            self._checking = False
            if isinstance(result, Release) and (not automatic or self._automatic):
                self.about.set_check_status(f"PiNT Live {result.version} is available.", False)
                self.dialog = UpdateDialog(
                    self.root, result, lambda: self._download(result), self._cancel, self._close,
                )
            elif automatic:
                self.about.set_check_status("", False)
            else:
                self.about.set_check_status(result or "PiNT Live is up to date.", False)
        elif kind == "progress":
            self.dialog.show_progress(result)
        elif kind == "finished":
            if isinstance(result, Path):
                self.dialog.show_complete(result)
            elif self._stop.is_set():
                self._close()
                self.about.set_check_status("Download cancelled.", False)
            else:
                self.dialog.show_error(result)

    def _download(self, release: Release) -> None:
        folder = filedialog.askdirectory(
            parent=self.dialog, title="Choose where to save the update", mustexist=True,
        )
        if not folder:
            return
        self._stop = Event()
        self.dialog.show_progress(0)
        # Allow the worker to clean up its staging directory on application exit.
        Thread(target=_download, args=(self.messages, release, Path(folder), self._stop),
               daemon=False).start()

    def _cancel(self) -> None:
        self._stop.set()
        self.dialog.show_cancelling()

    def _close(self) -> None:
        self.dialog.destroy()
        self.dialog = None

    def shutdown(self) -> None:
        self._stop.set()
