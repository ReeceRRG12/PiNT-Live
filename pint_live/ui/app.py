"""
PiNT Live — main application window.

This file is intentionally slim.  All visual logic lives in the
individual UI modules; this file only:
  • Creates the root window and lays out the top-level frames
  • Wires the sidebar callbacks to the polling logic
  • Runs the background thread and message queue
  • Handles the Excel export flow
  • Saves, opens and compares polls
"""

from __future__ import annotations

import gc
import queue
import sys
import threading
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from pint_live.arp          import ArpTable, load_arp_xlsx_many
from pint_live.compare      import compare_polls
from pint_live.dhcp         import load_dhcp_many
from pint_live.core.session import Credentials, open_session
from pint_live.core.polling import friendly_poll_error, run_poll
from pint_live.exporters    import excel as excel_exporter
from pint_live.models       import ParsedSwitchData, Poll, UnpolledSwitch
from pint_live.saved_poll   import SavedPollError, load_poll, save_poll
from pint_live import __version__
from pint_live.vendors      import REGISTRY as VENDORS

from pint_live.ui            import theme
from pint_live.ui            import assets
from pint_live.ui.scale_manager import initial_window
from pint_live.ui.sidebar       import Sidebar
from pint_live.ui.results_table import ResultsTable
from pint_live.ui.about_panel   import AboutPanel
from pint_live.ui.compare_view  import CompareView, poll_time
from pint_live.ui.update_controller import UpdateController

_LIVE_SUBTITLE = "Live switch data. Clear network documentation."
_POLL_FILES = [("PiNT Live poll", "*.json")]


class PintLiveApp(ctk.CTk):
    """
    Root window for PiNT Live.

    Layout
    ──────
    ┌─────────────┬───────────────────────────────┐
    │  Sidebar    │  Content area                 │
    │  (fixed)    │  (fills remaining space)      │
    │             │                               │
    │  Logo       │  ResultsTable  ← poll view    │
    │  Config     │  CompareView   ← compare view │
    │  form       │  AboutPanel    ← about view   │
    │  Nav        │  [ Poll files ]  [ Export ]   │
    └─────────────┴───────────────────────────────┘
    """

    def __init__(self, *, allow_launch_check: bool = True):
        super().__init__()

        self.title("PiNT Live")
        width, height, position = initial_window(self)
        self.geometry(f"{width}x{height}{position}")
        self.minsize(min(980, width), min(620, height))
        self.resizable(True, True)
        self.configure(fg_color=theme.BG)

        # App state
        self._poll_results: list[ParsedSwitchData] = []
        self._results_by_row: dict[str, ParsedSwitchData] = {}
        self._failed_row_ids: set[str] = set()
        self._poll_order: list[str] = []
        self._job_hosts: dict[str, str] = {}
        self._unpolled_by_row: dict[str, UnpolledSwitch] = {}
        self._unpolled: list[UnpolledSwitch] = []    # failed or never reached
        self._poll_version = __version__             # a saved poll keeps its own
        self._unsaved = False
        self._arp_table: ArpTable | None = None
        self._msg_queue: queue.Queue = queue.Queue()
        self._stop_event = threading.Event()
        self._search_after = None
        self._polling = False
        self._exporting = False

        self._build_layout()
        assets.set_taskbar_icon(self)

        # Start with the poll view active
        self._navigate("poll")
        modifier = "Command" if sys.platform == "darwin" else "Control"
        self.bind(f"<{modifier}-f>", self._focus_search)
        self.bind(f"<{modifier}-e>", lambda event: self._export())

        # Begin draining the background thread's message queue
        self._drain_message_queue()
        self._updates = UpdateController(
            self, self._about_view, self._msg_queue, allow_launch_check=allow_launch_check,
        )

    def destroy(self) -> None:
        self._updates.shutdown()
        super().destroy()

    # ── Layout construction ────────────────────────────────────────────────

    def _build_layout(self) -> None:
        # ── Sidebar (left, fixed width) ────────────────────────────────────
        self._sidebar = Sidebar(self)
        self._sidebar.pack(side="left", fill="y")

        # Wire sidebar callbacks
        self._sidebar.on_poll_requested = self._start_poll
        self._sidebar.on_navigate       = self._navigate
        self._sidebar.on_arp_load       = self._load_arp_file
        self._sidebar.on_dhcp_load      = self._load_dhcp_file
        self._sidebar.on_arp_clear      = self._clear_arp_table
        self._sidebar.on_stop_requested = self._stop_poll

        # ── Content area (right, fills remaining space) ────────────────────
        self._content = ctk.CTkFrame(self, fg_color=theme.BG, corner_radius=0)
        self._content.pack(side="left", fill="both", expand=True)

        # Results view = table + file actions
        self._results_view = ctk.CTkFrame(self._content, fg_color=theme.BG, corner_radius=0)
        self._results_view.place(relwidth=1, relheight=1)

        header = ctk.CTkFrame(self._results_view, fg_color="transparent")
        header.pack(fill="x", padx=24, pady=(26, 18))
        ctk.CTkLabel(
            header, text=f"v{__version__}", font=theme.font_body(12),
            text_color=theme.ACCENT, fg_color=theme.NAV_ACTIVE_BG,
            corner_radius=8, width=94, height=30,
        ).pack(side="right", anchor="n", pady=4)
        ctk.CTkLabel(
            header, text="Network overview", font=theme.font_heading(28),
            text_color=theme.TEXT_PRIMARY, anchor="w",
        ).pack(fill="x")
        self._subtitle = ctk.CTkLabel(
            header, text=_LIVE_SUBTITLE,
            font=theme.font_body(13), text_color=theme.TEXT_MUTED, anchor="w",
        )
        self._subtitle.pack(fill="x", pady=(4, 0))

        metrics = ctk.CTkFrame(self._results_view, fg_color="transparent")
        metrics.pack(fill="x", padx=24, pady=(0, 20))
        self._metric_values = {}
        for column, (key, label, color) in enumerate([
            ("switches", "SWITCHES", theme.TEXT_PRIMARY),
            ("ports", "PORTS", theme.TEXT_PRIMARY),
            ("up", "LINKS UP", theme.LINK_UP),
            ("macs", "MAC ENTRIES", theme.ACCENT),
        ]):
            metrics.grid_columnconfigure(column, weight=1, uniform="metric")
            card = ctk.CTkFrame(metrics, fg_color=theme.PANEL_BG, corner_radius=10)
            card.grid(row=0, column=column, sticky="ew", padx=(0, 10 if column < 3 else 0))
            value = ctk.CTkLabel(card, text="—", text_color=color, font=theme.font_heading(26), anchor="w")
            value.pack(fill="x", padx=16, pady=(12, 0))
            ctk.CTkLabel(card, text=label, text_color=theme.TEXT_MUTED, font=theme.font_bold(11), anchor="w").pack(fill="x", padx=16, pady=(0, 10))
            self._metric_values[key] = value

        toolbar = ctk.CTkFrame(self._results_view, fg_color="transparent")
        toolbar.pack(fill="x", padx=24, pady=(0, 10))
        self._search = ctk.CTkEntry(
            toolbar, placeholder_text="Search switch, port, VLAN, MAC or description…",
            font=theme.font_body(13), height=38, fg_color=theme.PANEL_BG,
            border_color=theme.SEPARATOR,
        )
        self._search.pack(side="left", fill="x", expand=True, padx=(0, 12))
        self._search.bind("<KeyRelease>", self._schedule_filter)
        self._link_filter = ctk.CTkOptionMenu(
            toolbar, values=["All ports", "Up", "Down", "Disabled"], width=132, height=38,
            font=theme.font_body(13), fg_color=theme.NAV_INACTIVE_BG,
            button_color=theme.SEPARATOR, button_hover_color=theme.NAV_ACTIVE_BG,
            command=lambda value: self._refresh_results(),
        )
        self._table_area = ctk.CTkFrame(self._results_view, fg_color=theme.PANEL_BG, corner_radius=10)
        self._table_area.pack(fill="both", expand=True, padx=24, pady=(0, 12))
        self._results_table = ResultsTable(self._table_area)
        self._results_table.pack(fill="both", expand=True)
        self._link_filter.pack(side="right")

        self._empty_state = ctk.CTkFrame(self._table_area, fg_color=theme.PANEL_BG, corner_radius=10)
        self._empty_title = ctk.CTkLabel(self._empty_state, text="Your network, at a glance", font=theme.font_heading(22), text_color=theme.TEXT_PRIMARY)
        self._empty_title.pack(pady=(0, 10))
        self._empty_description = ctk.CTkLabel(
            self._empty_state,
            text="1  Add your switches and choose their vendors.\n2  Set credentials, then start polling.\n3  Review your ports and export an Excel workbook.",
            font=theme.font_body(14), text_color=theme.TEXT_MUTED,
            justify="left", wraplength=440,
        )
        self._empty_description.pack()
        self._empty_state.place(relx=0.5, rely=0.5, anchor="center")

        footer = ctk.CTkFrame(self._results_view, fg_color="transparent")
        # Reserve the footer before the expanding table so export stays
        # reachable even when the window is reduced to its minimum height.
        footer.pack(side="bottom", fill="x", padx=24, pady=(0, 20), before=self._table_area)
        self._results_caption = ctk.CTkLabel(
            footer, text="Ready for your first poll", anchor="w", justify="left",
            font=theme.font_body(12), text_color=theme.TEXT_MUTED,
        )
        self._results_caption.pack(side="left", fill="x", expand=True)

        self._export_btn = ctk.CTkButton(
            footer,
            text="Export to Excel",
            height=40,
            width=160,
            font=theme.font_bold(13),
            fg_color=theme.EXPORT_BTN_BG,
            hover_color=theme.EXPORT_BTN_HOVER,
            corner_radius=theme.CORNER_R,
            state="disabled",
            command=self._export,
        )
        self._export_btn.pack(side="right", padx=(12, 0), before=self._results_caption)
        self._compare_btn = self._add_footer_button(footer, "Compare…", self._compare_poll)
        self._save_btn = self._add_footer_button(footer, "Save poll…", self._save_poll)
        self._open_btn = self._add_footer_button(footer, "Open poll…", self._open_poll)

        # Compare view
        self._compare_view = CompareView(self._content, on_close=lambda: self._navigate("poll"))
        self._compare_view.place(relwidth=1, relheight=1)

        # About view
        self._about_view = AboutPanel(self._content)
        self._about_view.place(relwidth=1, relheight=1)
        self._refresh_actions()

    def _add_footer_button(self, footer, text: str, command) -> ctk.CTkButton:
        """Add a poll file action to the left of those already in the footer."""
        button = ctk.CTkButton(
            footer, text=text, width=90, height=40, font=theme.font_body(13),
            fg_color=theme.NAV_INACTIVE_BG, hover_color=theme.NAV_ACTIVE_BG,
            corner_radius=theme.CORNER_R, command=command,
        )
        button.pack(side="right", padx=(8, 0), before=self._results_caption)
        return button

    def _refresh_actions(self) -> None:
        """Enable the file actions that suit what is on screen."""
        ready = "normal" if self._poll_results and not self._polling else "disabled"
        for button in (self._save_btn, self._compare_btn):
            button.configure(state=ready)
        self._export_btn.configure(
            state="disabled" if self._exporting else ready,
            text="Exporting…" if self._exporting else "Export to Excel",
        )
        self._open_btn.configure(state="disabled" if self._polling else "normal")

    # ── Navigation ─────────────────────────────────────────────────────────

    def _navigate(self, key: str) -> None:
        """Raise the correct content panel and update the sidebar nav highlight."""
        self._sidebar.set_nav_active(key)
        if key == "about":
            self._about_view.tkraise()
        elif key == "compare":
            self._compare_view.tkraise()
        else:
            self._results_view.tkraise()

    # ── Polling ────────────────────────────────────────────────────────────

    def _focus_search(self, event=None):
        self._navigate("poll")
        self._search.focus_set()
        self._search.select_range(0, "end")
        return "break"

    def _schedule_filter(self, event=None) -> None:
        if self._search_after is not None:
            self.after_cancel(self._search_after)
        self._search_after = self.after(180, self._refresh_results)

    def _clear_filters(self) -> None:
        # CTkEntry loses its hint if it is cleared before it has ever had focus.
        if self._search.get():
            self._search.delete(0, "end")
        self._link_filter.set("All ports")

    def _refresh_results(self) -> None:
        if self._search_after is not None:
            self.after_cancel(self._search_after)
        self._search_after = None
        if self._polling:
            return
        shown = self._results_table.populate(
            self._poll_results, self._search.get(), self._link_filter.get(),
        )
        ports = sum(len(switch.interfaces) for switch in self._poll_results)
        total = sum(len(switch.ports_and_lags) for switch in self._poll_results)
        rows = "ports" if total == ports else "ports and LAGs"
        self._results_caption.configure(text=f"{shown:,} of {total:,} {rows} shown\nExport includes all results")
        if shown:
            self._empty_state.place_forget()
        elif self._poll_results:
            self._empty_title.configure(text="No matching ports")
            self._empty_description.configure(text="Try a different search or choose All ports.")
            self._empty_state.place(relx=0.5, rely=0.5, anchor="center")

    def _update_metrics(self) -> None:
        values = {
            "switches": len(self._poll_results),
            "ports": sum(len(s.interfaces) for s in self._poll_results),
            "up": sum(i.link.lower() == "up" for s in self._poll_results for i in s.interfaces),
            "macs": sum(len(s.mac_table) for s in self._poll_results),
        }
        for key, value in values.items():
            self._metric_values[key].configure(text=f"{value:,}")

    def _start_poll(self, config: dict) -> None:
        """Snapshot current settings, retaining earlier successes for a retry."""
        if self._polling:
            return
        retry_failed = config.get("retry_failed", False)
        max_workers = config.get("max_workers", 1)
        if type(max_workers) is not int or not 1 <= max_workers <= 20:
            messagebox.showwarning(
                "Polling Settings", "Choose between 1 and 20 simultaneous switches.",
                parent=self,
            )
            return

        # Resolve everything on the main thread before starting workers.
        jobs = []
        for index, sw in enumerate(config["switches"]):
            row_id = sw.get("row_id", str(index))
            if retry_failed and row_id not in self._failed_row_ids:
                continue
            vendor_cfg = VENDORS[sw["vendor"]]
            device_type = (
                vendor_cfg["device_type_telnet"]
                if config["protocol"] == "Telnet"
                else vendor_cfg["device_type_ssh"]
            )
            jobs.append({
                "row_id": row_id,
                "host": sw["host"],
                "vendor": sw["vendor"],
                "device_type": device_type,
                "collector": vendor_cfg["collector"],
                "parser": vendor_cfg["parser"],
                "credentials": Credentials(sw["username"], sw["password"]),
            })
        if not jobs:
            return
        self._job_hosts = {job["row_id"]: job["host"] for job in jobs}

        if not retry_failed:
            self._results_by_row = {}
            self._failed_row_ids = set()
            self._poll_order = [job["row_id"] for job in jobs]
            self._poll_results = []
            # Whatever Stop leaves unreached keeps this reason.
            self._unpolled_by_row = {
                row_id: UnpolledSwitch(host, "The poll was stopped first")
                for row_id, host in self._job_hosts.items()
            }
            self._unpolled = []
            self._poll_version = __version__
            self._unsaved = False
            self._subtitle.configure(text=_LIVE_SUBTITLE)
            self._results_table.clear()
            self._clear_filters()
            self._sidebar.set_failed_switches(set())
            self._update_metrics()

        self._polling = True
        self._stop_event.clear()
        self._sidebar.set_busy(True)
        self._sidebar.set_progress(0)
        self._sidebar.set_status(
            f"{'Retrying' if retry_failed else 'Polling'} {len(jobs)} switch(es), "
            f"up to {max_workers} at once…", theme.ACCENT,
        )
        self._refresh_actions()
        if not self._poll_results:
            self._empty_title.configure(
                text="Retrying failed switches…" if retry_failed else "Discovering your network…",
            )
            self._empty_description.configure(
                text="Results appear when polling finishes.\nYou can stop at any time and keep completed switches.",
            )
            self._empty_state.place(relx=0.5, rely=0.5, anchor="center")
        self._results_caption.configure(
            text="Retrying failed switches\nPrevious results retained" if retry_failed else "Polling in progress",
        )
        self._navigate("poll")
        threading.Thread(
            target=self._poll_worker, args=(jobs, max_workers), daemon=True,
        ).start()

    def _poll_worker(self, jobs: list[dict], max_workers: int = 1) -> None:
        """Run bounded background polling; only the queue communicates with Tk."""
        colours = {
            "info": theme.ACCENT, "success": theme.LINK_UP,
            "warning": theme.WARNING, "error": theme.LINK_DOWN,
        }
        try:
            results, errors, stopped, outcomes = run_poll(
                jobs, self._stop_event, max_workers, open_session,
                lambda text, level: self._msg_queue.put(("status", text, colours[level])),
                lambda progress: self._msg_queue.put(("progress", progress)),
            )
        except Exception as exc:
            results, errors, stopped, outcomes = (
                [], [("Poll worker", self._friendly_poll_error(exc))],
                self._stop_event.is_set(), {},
            )
        self._msg_queue.put(("done", results, errors, stopped, outcomes))

    @staticmethod
    def _friendly_poll_error(exc: Exception) -> str:
        return friendly_poll_error(exc)

    def _stop_poll(self) -> None:
        """Request a cooperative stop between CLI commands or switches."""
        self._stop_event.set()
        self._sidebar.set_stop_requested()
        self._sidebar.set_status(
            "Stopping… waiting for the current command to finish.", theme.WARNING,
        )

    def _drain_message_queue(self) -> None:
        """
        Called every 100 ms on the main thread.
        Applies any pending GUI updates posted by the worker thread.
        """
        try:
            while True:
                msg  = self._msg_queue.get_nowait()
                kind = msg[0]
                if kind == "update":
                    self._updates.handle(*msg[1:])
                elif kind == "status":
                    self._sidebar.set_status(msg[1], msg[2])
                elif kind == "progress":
                    self._sidebar.set_progress(msg[1])
                elif kind == "done":
                    self._on_poll_finished(msg[1], msg[2], msg[3], msg[4])
                elif kind == "exported":
                    self._on_export_finished(msg[1], msg[2])
        except queue.Empty:
            pass
        finally:
            # Keep draining after a handler error, which Tk still reports.
            # Otherwise the app would stay on "Polling…" until restarted.
            self.after(100, self._drain_message_queue)

    def _on_poll_finished(
        self,
        results: list[ParsedSwitchData],
        errors: list[tuple[str, str]],
        stopped: bool = False,
        outcomes: dict | None = None,
    ) -> None:
        self._polling = False
        if outcomes is not None:
            for row_id, (parsed, error) in outcomes.items():
                if parsed is not None:
                    self._results_by_row[row_id] = parsed
                    self._failed_row_ids.discard(row_id)
                    self._unpolled_by_row.pop(row_id, None)
                elif error is not None:
                    self._failed_row_ids.add(row_id)
                    self._unpolled_by_row[row_id] = UnpolledSwitch(self._job_hosts[row_id], error)
            self._poll_results = [
                self._results_by_row[row_id] for row_id in self._poll_order
                if row_id in self._results_by_row
            ]
            self._unpolled = [
                self._unpolled_by_row[row_id] for row_id in self._poll_order
                if row_id in self._unpolled_by_row
            ]
        else:
            self._poll_results = results
        self._unsaved = self._unsaved or bool(results)
        self._sidebar.set_failed_switches(self._failed_row_ids)
        self._sidebar.set_busy(False)
        self._update_metrics()
        self._refresh_actions()

        if self._poll_results:
            self._refresh_results()
            summary = (
                f"Stopped: {len(self._poll_results)} switch(es) completed"
                if stopped else f"Done: {len(self._poll_results)} switch(es) collected"
            )
            incomplete = [switch for switch in self._poll_results if switch.warnings]
            if len(incomplete) == 1:
                switch = incomplete[0]
                summary += (
                    f", 1 incomplete: {switch.hostname or switch.host} ({'; '.join(switch.warnings)})"
                )
            elif incomplete:
                summary += f", {len(incomplete)} incomplete (marked ⚠, reasons in the Excel Summary)"
            if errors:
                summary += f", {len(errors)} failed"
            self._sidebar.set_status(
                summary, theme.WARNING if stopped or errors or incomplete else theme.LINK_UP,
            )
        else:
            message = (
                "Stopped: no switches completed."
                if stopped else "No data collected. Check IPs and credentials."
            )
            self._sidebar.set_status(message, theme.WARNING if stopped else theme.LINK_DOWN)
            self._empty_title.configure(text="Poll stopped" if stopped else "No data collected")
            self._empty_description.configure(text=message)
            self._results_caption.configure(text="No results to export")

        if errors:
            error_text = "\n".join(f"• {host}: {msg}" for host, msg in errors)
            messagebox.showerror(
                "Polling Errors",
                f"Some switches failed:\n\n{error_text}\n\n"
                "Correct their IPs, credentials or vendors, then choose Retry failed. "
                "Successful results are kept.", parent=self,
            )

    # Address imports

    def _apply_arp_table(self, table: ArpTable | None) -> None:
        """Push the combined ARP/DHCP address table into the results view."""
        self._results_table.set_arp_table(table)
        if self._polling:
            # A retry keeps earlier results on screen. Redraw their rows to
            # match the new columns without disturbing the polling status.
            self._results_table.populate(
                self._poll_results, self._search.get(), self._link_filter.get(),
            )
        elif self._poll_results:
            self._refresh_results()

    def _load_arp_file(self) -> ArpTable | None:
        """Prompt for one or more ARP .xlsx files and append them to the
        currently loaded set. Returns the merged table (or None on cancel /
        if nothing usable was loaded)."""
        paths = filedialog.askopenfilenames(
            filetypes=[("Excel workbook", "*.xlsx")],
            title="Load ARP lists: select one or more",
        )
        if not paths:
            return None

        new_table, errors = load_arp_xlsx_many(paths)
        return self._merge_address_import(new_table, errors, "ARP")

    def _load_dhcp_file(self) -> ArpTable | None:
        """Load DHCP lease or reservation exports into the shared lookup."""
        paths = filedialog.askopenfilenames(
            filetypes=[
                ("DHCP exports", "*.txt *.csv *.tsv *.xlsx"),
                ("Text or CSV", "*.txt *.csv *.tsv"),
                ("Excel workbook", "*.xlsx"),
            ],
            title="Load DHCP exports: select one or more",
        )
        if not paths:
            return None
        new_table, errors = load_dhcp_many(
            paths, default_assignment=self._sidebar.dhcp_default_assignment,
        )
        return self._merge_address_import(new_table, errors, "DHCP")

    def _merge_address_import(self, new_table, errors, source: str) -> ArpTable | None:
        """Keep existing data on failure and merge the usable files."""

        if errors:
            error_text = "\n".join(f"• {p.name}: {msg}" for p, msg in errors)
            messagebox.showerror(
                f"{source} Import Errors",
                f"Some files could not be loaded:\n\n{error_text}",
            )

        if not new_table.entries:
            if not errors:
                messagebox.showwarning(
                    f"{source} Export Empty",
                    "No usable IP/MAC rows were found in the selected file(s).",
                )
            # Even on full failure, fall through so existing state is unchanged.
            return self._arp_table

        if self._arp_table is None:
            self._arp_table = new_table
        else:
            self._arp_table.extend(new_table)

        self._refresh_arp_status()
        self._apply_arp_table(self._arp_table)
        return self._arp_table

    def _clear_arp_table(self) -> None:
        self._arp_table = None
        self._sidebar.set_arp_status("No address files loaded.", loaded=False)
        self._apply_arp_table(None)

    def _refresh_arp_status(self) -> None:
        """Show the combined address-file and unique-MAC counts."""
        if self._arp_table is None or not self._arp_table.entries:
            self._sidebar.set_arp_status("No address files loaded.", loaded=False)
            return
        n_files = self._arp_table.file_count
        n_rows  = len(self._arp_table)
        if n_files == 1:
            label = f"{self._arp_table.source_paths[0].name} · {n_rows} entries"
        else:
            label = f"{n_files} files · {n_rows} entries"
        self._sidebar.set_arp_status(label, loaded=True)

    # ── Saved polls ────────────────────────────────────────────────────────

    def _current_poll(self) -> Poll:
        return Poll(self._poll_results, self._unpolled, self._poll_version)

    def _save_poll(self) -> None:
        if self._polling or not self._poll_results:
            return
        poll = self._current_poll()
        path = filedialog.asksaveasfilename(
            defaultextension=".json", filetypes=_POLL_FILES, title="Save poll",
            initialfile=f"pint_live_poll_{poll.taken_at:%Y%m%d_%H%M%S}.json",
        )
        if not path:
            return
        try:
            saved = save_poll(poll, Path(path))
        except Exception as exc:
            messagebox.showerror("Poll Not Saved", str(exc), parent=self)
            return
        self._unsaved = False
        messagebox.showinfo("Poll Saved", f"Poll saved:\n{saved}", parent=self)

    def _choose_poll(self, title: str) -> Poll | None:
        path = filedialog.askopenfilename(filetypes=_POLL_FILES, title=title)
        if not path:
            return None
        try:
            return load_poll(Path(path))
        except SavedPollError as exc:
            messagebox.showerror("Poll Not Opened", f"{Path(path).name}\n\n{exc}", parent=self)
            return None

    def _open_poll(self) -> None:
        """Show a saved poll in place of the results on screen."""
        if self._polling:
            return
        poll = self._choose_poll("Open a saved poll")
        if poll is None:
            return
        if self._unsaved and not messagebox.askyesno(
            "Replace Results",
            "The results on screen have not been saved as a poll. Opening this one replaces them."
            "\n\nContinue?",
            icon="warning", parent=self,
        ):
            return
        # The sidebar rows belong to the results being replaced, so nothing
        # here can be retried.
        self._results_by_row, self._poll_order, self._unpolled_by_row = {}, [], {}
        self._failed_row_ids = set()
        self._sidebar.set_failed_switches(set())
        self._poll_results = poll.switches
        self._unpolled = poll.unpolled
        self._poll_version = poll.app_version
        self._unsaved = False
        self._clear_filters()
        summary = f"Saved poll from {poll_time(poll)}"
        if poll.unpolled:
            summary += f" · {len(poll.unpolled)} not polled"
        self._subtitle.configure(text=summary)
        self._sidebar.set_status(f"Opened: {len(poll.switches)} switch(es)")
        self._update_metrics()
        self._refresh_actions()
        self._refresh_results()
        self._navigate("poll")

    def _compare_poll(self) -> None:
        """Compare the results on screen with a saved poll, whichever came first."""
        if self._polling or not self._poll_results:
            return
        saved = self._choose_poll("Compare with a saved poll")
        if saved is None:
            return
        self._compare_view.show(compare_polls(saved, self._current_poll()))
        self._navigate("compare")

    # ── Export ─────────────────────────────────────────────────────────────

    def _export(self) -> None:
        if self._polling or self._exporting or not self._poll_results:
            return

        stamp        = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_name = f"pint_live_export_{stamp}.xlsx"

        path = filedialog.asksaveasfilename(
            defaultextension=".xlsx",
            filetypes=[("Excel workbook", "*.xlsx")],
            initialfile=default_name,
            title="Save PiNT Live Export",
        )
        if not path:
            return

        # An address import changes the table in place, so export a copy of it.
        arp_table = self._resolve_arp_for_export()
        if arp_table is not None:
            arp_table = ArpTable(entries=arp_table.entries)
        self._exporting = True
        self._refresh_actions()
        # Python can collect garbage in any thread, and closed dialogs leave fonts
        # behind. Once the window has gone, Tk holds a thread up for a second over
        # each one, so nothing is collected until the workbook is written.
        gc.disable()
        # Not a daemon: closing the app waits for a complete workbook.
        threading.Thread(target=self._export_worker, args=(
            list(self._poll_results), Path(path), arp_table, self._sidebar.include_raw_outputs,
        )).start()

    def _export_worker(self, results, path: Path, arp_table, include_raw_outputs: bool) -> None:
        """Write the workbook in the background; only the queue communicates with Tk."""
        try:
            saved = excel_exporter.export(
                results, path, arp_table=arp_table, include_raw_outputs=include_raw_outputs,
            )
        except Exception as exc:
            self._msg_queue.put(("exported", False, str(exc)))
            return
        message = f"Workbook saved:\n{saved}"
        if include_raw_outputs and not any(switch.raw_outputs for switch in results):
            message += "\n\nSaved polls do not keep raw CLI output, so there are no raw sheets."
        self._msg_queue.put(("exported", True, message))

    def _on_export_finished(self, saved: bool, message: str) -> None:
        gc.enable()
        self._exporting = False
        self._refresh_actions()
        if saved:
            messagebox.showinfo("Export Complete", message)
        else:
            messagebox.showerror("Export Failed", message)

    def _resolve_arp_for_export(self) -> ArpTable | None:
        """Export the same combined address data shown in the results view."""
        return self._arp_table


# ── Entry point ────────────────────────────────────────────────────────────

def main() -> None:
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")
    app = PintLiveApp()
    app.mainloop()


if __name__ == "__main__":
    main()
