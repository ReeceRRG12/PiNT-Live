"""Non-modal release details and manual download progress."""

from pathlib import Path

import customtkinter as ctk

from pint_live import __version__
from pint_live.ui import theme
from pint_live.updates import Release


class UpdateDialog(ctk.CTkToplevel):
    def __init__(self, master, release: Release, on_download, on_cancel, on_close):
        super().__init__(master, fg_color=theme.SIDEBAR_BG)
        self.title("PiNT Live update")
        self.transient(master.winfo_toplevel())
        self.geometry("560x480")
        self.minsize(480, 400)
        self._size = release.size
        self._on_cancel = on_cancel
        self._on_close = on_close
        self._downloading = False
        self._cancelling = False
        self.protocol("WM_DELETE_WINDOW", self._dismiss)
        self.bind("<Escape>", lambda event: self._dismiss())

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=22, pady=18)
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(3, weight=1)

        self._heading = ctk.CTkLabel(
            body, text=f"PiNT Live {release.version} is available",
            font=theme.font_heading(21), text_color=theme.ACCENT, anchor="w",
        )
        self._heading.grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(
            body, text=f"Installed version {__version__}", anchor="w",
            font=theme.font_body(), text_color=theme.TEXT_MUTED,
        ).grid(row=1, column=0, sticky="ew")
        self._section = ctk.CTkLabel(
            body, text="Release notes", font=theme.font_bold(13),
            text_color=theme.TEXT_PRIMARY, anchor="w",
        )
        self._section.grid(row=2, column=0, sticky="ew", pady=(10, 2))
        self._notes = ctk.CTkTextbox(
            body, wrap="word", border_spacing=10, font=theme.font_body(),
            fg_color=theme.BG, text_color=theme.TEXT_PRIMARY,
        )
        self._notes.grid(row=3, column=0, sticky="nsew")
        self._show_text(release.notes or "No release notes were provided.")

        self._progress = ctk.CTkProgressBar(
            body, height=6, fg_color=theme.SEPARATOR, progress_color=theme.ACCENT,
        )
        self._status = ctk.CTkLabel(
            body, text=f"{release.filename}  ·  {self._size / 1_000_000:.1f} MB",
            wraplength=430, anchor="w", justify="left", font=theme.font_body(12),
            text_color=theme.TEXT_PRIMARY,
        )
        self._status.grid(row=5, column=0, sticky="ew", pady=(6, 0))
        ctk.CTkLabel(
            body, text="This update is unsigned. Install it manually and follow your system’s security prompts.",
            wraplength=430, anchor="w", justify="left", font=theme.font_body(12),
            text_color=theme.WARNING,
        ).grid(row=6, column=0, sticky="ew")
        actions = ctk.CTkFrame(body, fg_color="transparent")
        actions.grid(row=7, column=0, sticky="ew", pady=(16, 0))
        self._dismiss_button = ctk.CTkButton(
            actions, text="Not now", width=118, height=36, font=theme.font_body(),
            fg_color=theme.NAV_INACTIVE_BG, hover_color=theme.NAV_ACTIVE_BG,
            command=self._dismiss,
        )
        self._dismiss_button.pack(side="left")
        self._download_button = ctk.CTkButton(
            actions, text="Download update", width=164, height=36,
            font=theme.font_bold(13), fg_color=theme.POLL_BTN_BG,
            hover_color=theme.POLL_BTN_HOVER, command=on_download,
        )
        self._download_button.pack(side="right")

    def _show_text(self, text: str) -> None:
        # Keep release notes and the saved path selectable, with no active links.
        self._notes.configure(state="normal")
        self._notes.delete("1.0", "end")
        self._notes.insert("1.0", text)
        self._notes.configure(state="disabled")

    def _dismiss(self) -> None:
        if self._cancelling:
            return
        if self._downloading:
            self._on_cancel()
        else:
            self._on_close()

    def show_progress(self, received: int) -> None:
        if self._cancelling:
            return
        if not self._downloading:
            self._downloading = True
            self._download_button.configure(text="Downloading…", state="disabled")
            self._dismiss_button.configure(text="Cancel")
            self._progress.grid(row=4, column=0, sticky="ew", pady=(14, 0))
        fraction = received / self._size
        self._progress.set(fraction)
        message = (
            f"{fraction:.0%}  ·  {received / 1_000_000:.1f} of {self._size / 1_000_000:.1f} MB"
            if received < self._size else "Verifying file size and SHA-256…"
        )
        self._status.configure(text=message, text_color=theme.TEXT_PRIMARY)

    def show_cancelling(self) -> None:
        self._cancelling = True
        self._dismiss_button.configure(state="disabled")
        self._status.configure(text="Cancelling download…")

    def show_error(self, message: str) -> None:
        self._downloading = self._cancelling = False
        self._progress.grid_remove()
        self._status.configure(text=message, text_color=theme.LINK_DOWN)
        self._dismiss_button.configure(text="Close", state="normal")
        self._download_button.configure(text="Try again", state="normal")

    def show_complete(self, path: Path) -> None:
        self._downloading = self._cancelling = False
        self._heading.configure(text="Download complete")
        self._section.configure(text="Saved to")
        instructions = (
            "Open the DMG in Finder and drag PiNT Live to Applications."
            if path.suffix == ".dmg" else "Launch the new portable EXE from File Explorer."
        )
        self._show_text(f"{path}\n\nExport any results you want to keep, then quit PiNT Live. {instructions}")
        self._progress.grid_remove()
        self._status.configure(text="File size and SHA-256 verified.", text_color=theme.LINK_UP)
        self._download_button.pack_forget()
        self._dismiss_button.configure(text="Close", state="normal")
