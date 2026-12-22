"""
PiNT Live — comparison view.

Shows what changed between two polls in three lists:
  • Port changes: link, VLAN, speed, LAG, neighbour and description
  • MAC only: ports where nothing else differs
  • Switches: the result for every switch, including any that are unknown
"""

from __future__ import annotations

from collections import Counter

import customtkinter as ctk

from pint_live.compare import (
    COMPARED, NOTHING, ONLY_AFTER, ONLY_BEFORE, UNKNOWN,
    Change, Comparison, PortChange, SwitchComparison,
)
from pint_live.models import Poll
from pint_live.ui import theme
from pint_live.ui.tree_table import Column, TreeTable


# The narrowest widths fill the table in a 1,240-pixel window.
_COLUMNS = {
    "ports": [
        Column("Switch / port", 190), Column("Change", 125), Column("Before", 195, share=2),
        Column("After", 195, share=2), Column("Description", 140, share=1),
    ],
    "macs": [
        Column("Switch / port", 190), Column("MACs gone", 257, share=2),
        Column("New MACs", 257, share=2), Column("Description", 140, share=1),
    ],
    "switches": [Column("Switch", 260), Column("Result", 145), Column("Details", 440, share=1)],
}
# Switches that could not be compared come first, so they are not missed.
_STATUS_ORDER = [UNKNOWN, ONLY_BEFORE, ONLY_AFTER, COMPARED]
# Every comparison has switches, so only the port lists can be empty.
_EMPTY = {
    "ports": "No port changes found",
    "macs": "No ports differ only by MAC address",
}


class CompareTable(TreeTable):
    """The rows of whichever list is selected."""

    def __init__(self, master, on_select, **kwargs):
        self._kind = "ports"    # decides the columns built below
        super().__init__(master, **kwargs)
        self._tree.tag_configure("unknown", foreground=theme.WARNING)
        self._tree.bind("<<TreeviewSelect>>", lambda event: on_select())

    def _columns(self) -> list[Column]:
        return _COLUMNS[self._kind]

    def selected_text(self) -> str:
        """Return the selected row in full, because the columns clip long lists."""
        for row in self._tree.selection():
            heading = [self._tree.item(item, "text") for item in (self._tree.parent(row), row) if item]
            lines = []
            for column, column_id in zip(self._columns()[1:], self._tree["columns"]):
                value = self._tree.set(row, column_id)
                if column.label in ("Change", "Result"):
                    heading.append(value)
                elif value not in ("", NOTHING):
                    lines.append(f"{column.label}: {value}")
            return "\n".join(["  ".join(heading).strip(), *lines])
        return ""

    def show(self, kind: str, switches: list[SwitchComparison]) -> int:
        """Replace the contents and return the number of switches listed."""
        self.clear()
        self._kind = kind
        listed = self._add_rows(kind, switches)
        self._names = [self._tree.item(row, "text") for row in self._tree.get_children()]
        self._configure_columns()   # after the names, because they affect the widths
        self._tree.xview_moveto(0)
        return listed

    def _add_rows(self, kind: str, switches: list[SwitchComparison]) -> int:
        if kind == "switches":
            for switch in sorted(switches, key=lambda item: _STATUS_ORDER.index(item.status)):
                self._tree.insert(
                    "", "end", text=_switch_label(switch),
                    values=(switch.status, _switch_details(switch)),
                    tags=("unknown",) if switch.status in (UNKNOWN, ONLY_BEFORE) else (),
                )
            return len(switches)
        listed = 0
        for switch in switches:
            ports = switch.changed if kind == "ports" else switch.mac_only
            if not ports:
                continue
            listed += 1
            parent = self._tree.insert(
                "", "end", text=_switch_label(switch), open=True, tags=("switch",),
            )
            for port in ports:
                if kind == "macs":
                    self._tree.insert(parent, "end", text=port.port, values=(
                        _mac_list(port.macs_gone), _mac_list(port.macs_new), port.description,
                    ))
                    continue
                for change in _port_rows(port):
                    self._tree.insert(
                        parent, "end", text=port.port,
                        values=(change.kind, change.before, change.after, port.description),
                        tags=_change_tags(change),
                    )
        return listed


class CompareView(ctk.CTkFrame):
    """Explains one comparison. The caller supplies what closing it should do."""

    def __init__(self, master, on_close, **kwargs):
        kwargs.setdefault("fg_color", theme.BG)
        kwargs.setdefault("corner_radius", 0)
        super().__init__(master, **kwargs)
        self._comparison: Comparison | None = None
        self._lists: dict[str, str] = {}    # button label -> list shown

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=24, pady=(26, 14))
        ctk.CTkButton(
            header, text="Back to results", width=130, height=34, font=theme.font_body(13),
            fg_color=theme.NAV_INACTIVE_BG, hover_color=theme.NAV_ACTIVE_BG,
            corner_radius=theme.CORNER_R, command=on_close,
        ).pack(side="right", anchor="n")
        ctk.CTkLabel(
            header, text="What changed", font=theme.font_heading(28),
            text_color=theme.TEXT_PRIMARY, anchor="w",
        ).pack(fill="x")
        self._period = ctk.CTkLabel(
            self, text="", font=theme.font_body(13), text_color=theme.TEXT_MUTED, anchor="w",
        )
        self._period.pack(fill="x", padx=24)
        self._warnings = ctk.CTkLabel(
            self, text="", font=theme.font_body(12), text_color=theme.WARNING,
            anchor="w", justify="left", wraplength=600,
        )
        self._buttons = ctk.CTkSegmentedButton(
            self, height=34, font=theme.font_body(13), fg_color=theme.PANEL_BG,
            selected_color=theme.POLL_BTN_BG, selected_hover_color=theme.POLL_BTN_HOVER,
            unselected_color=theme.PANEL_BG, unselected_hover_color=theme.NAV_ACTIVE_BG,
            text_color=theme.TEXT_PRIMARY, command=self._select,
        )
        self._buttons.pack(anchor="w", padx=24, pady=(14, 10))

        # Reserve the caption before the expanding table, as in the results view.
        self._caption = ctk.CTkLabel(
            self, text="", font=theme.font_body(12), text_color=theme.TEXT_MUTED, anchor="w",
        )
        self._caption.pack(side="bottom", fill="x", padx=24, pady=(0, 20))
        self._selected = ctk.CTkTextbox(
            self, height=84, wrap="word", border_spacing=6, font=theme.font_body(12),
            fg_color=theme.PANEL_BG, text_color=theme.TEXT_PRIMARY, corner_radius=theme.CORNER_R,
        )
        self._selected.pack(side="bottom", fill="x", padx=24, pady=(0, 10))
        area = ctk.CTkFrame(self, fg_color=theme.PANEL_BG, corner_radius=10)
        area.pack(fill="both", expand=True, padx=24, pady=(0, 12))
        self._table = CompareTable(area, on_select=self._show_selected)
        self._table.pack(fill="both", expand=True)
        self._empty = ctk.CTkLabel(
            area, text="", font=theme.font_body(14), text_color=theme.TEXT_MUTED,
            fg_color=theme.PANEL_BG,
        )

    def show(self, comparison: Comparison) -> None:
        self._comparison = comparison
        switches = comparison.switches
        self._period.configure(
            text=f"Before: {_describe(comparison.before)}   →   After: {_describe(comparison.after)}",
        )
        warnings = comparison_warnings(comparison)
        if warnings:
            self._warnings.configure(text="\n".join(warnings))
            self._warnings.pack(fill="x", padx=24, pady=(8, 0), before=self._buttons)
        else:
            self._warnings.pack_forget()
        self._lists = {
            f"Port changes ({sum(len(s.changed) for s in switches):,})": "ports",
            f"MAC only ({sum(len(s.mac_only) for s in switches):,})": "macs",
            f"Switches ({len(switches):,})": "switches",
        }
        labels = list(self._lists)
        self._buttons.configure(values=labels)
        self._buttons.set(labels[0])
        self._select(labels[0])

    def _select(self, label: str) -> None:
        kind = self._lists[label]
        switches = self._comparison.switches
        if self._table.show(kind, switches):
            self._empty.place_forget()
        else:
            self._empty.configure(text=_EMPTY[kind])
            self._empty.place(relx=0.5, rely=0.5, anchor="center")
        self._show_selected()
        self._caption.configure(text=_summary(kind, switches))

    def _show_selected(self) -> None:
        # Uplinks can list over a hundred MACs, so this scrolls.
        self._selected.configure(state="normal")
        self._selected.delete("1.0", "end")
        self._selected.insert("1.0", self._table.selected_text() or "Select a row to read it in full.")
        self._selected.configure(state="disabled")


# ── Wording ────────────────────────────────────────────────────────────────

def poll_time(poll: Poll) -> str:
    return f"{poll.taken_at:%d %b %Y, %H:%M}"


def _count(number: int, noun: str, plural: str = "") -> str:
    return f"{number:,} {noun if number == 1 else plural or noun + 's'}"


def _describe(poll: Poll) -> str:
    return f"{poll_time(poll)} ({_count(len(poll.switches), 'switch', 'switches')})"


def comparison_warnings(comparison: Comparison) -> list[str]:
    """Reasons not to read the lists as the whole picture."""
    before, after = comparison.before, comparison.after
    by_status: dict[str, list[SwitchComparison]] = {}
    for switch in comparison.switches:
        by_status.setdefault(switch.status, []).append(switch)
    warnings = []
    unknown = by_status.get(UNKNOWN, [])
    if unknown:
        names = ", ".join(switch.name for switch in unknown[:3])
        more = f" and {len(unknown) - 3:,} more" if len(unknown) > 3 else ""
        warnings.append(
            f"⚠ {_count(len(unknown), 'switch', 'switches')} unknown: {names}{more}. "
            "See Switches for the reasons."
        )
    if not by_status.get(COMPARED) and not unknown:
        warnings.append("⚠ No switch is in both polls. Check that you chose the right file.")
    elif by_status.get(ONLY_BEFORE):
        warnings.append(
            f"⚠ {_count(len(by_status[ONLY_BEFORE]), 'switch', 'switches')} polled before but not after."
        )
    if before.taken_at == after.taken_at:
        warnings.append("⚠ Both polls started at the same moment, so you may have chosen the same poll twice.")
    if before.app_version != after.app_version:
        warnings.append(
            f"⚠ Polled with different versions of PiNT Live ({before.app_version} and "
            f"{after.app_version}), so some differences may come from the app."
        )
    return warnings


def _summary(kind: str, switches: list[SwitchComparison]) -> str:
    if kind == "macs":
        return "MAC tables age out, so a quiet device can look gone without having moved."
    if kind == "switches":
        compared = sum(switch.status == COMPARED for switch in switches)
        return f"{compared:,} of {_count(len(switches), 'switch', 'switches')} compared"
    ports = [port for switch in switches for port in switch.changed]
    total = sum(switch.port_count for switch in switches)
    # A port with several changes counts once under each kind.
    kinds = Counter(
        kind for port in ports
        for kind in {"VLAN" if "VLAN" in change.kind else change.kind for change in port.changes}
    )
    return " · ".join(
        [f"{len(ports):,} of {_count(total, 'port')} changed"]
        + [f"{kind} {number:,}" for kind, number in kinds.most_common()]
    )


def _switch_label(switch: SwitchComparison) -> str:
    return switch.name if switch.name == switch.host else f"{switch.name}  {switch.host}"


def _switch_details(switch: SwitchComparison) -> str:
    details = list(switch.notes)
    if switch.status == COMPARED:
        details.insert(0, (
            f"{_count(len(switch.changed), 'port change')}, {len(switch.mac_only):,} MAC only"
            if switch.changed or switch.mac_only else "No changes"
        ))
    return ". ".join(details)


def _mac_list(macs: list[str]) -> str:
    """List MACs, starting with the number when a cell is likely to be clipped."""
    if not macs:
        return NOTHING
    return (f"{len(macs):,}: " if len(macs) > 1 else "") + ", ".join(macs)


def _port_rows(port: PortChange) -> list[Change]:
    """Every difference on the port, ending with any MACs that moved with it."""
    rows = list(port.changes)
    if port.macs_gone or port.macs_new:
        rows.append(Change(
            "MACs",
            f"Gone {_mac_list(port.macs_gone)}" if port.macs_gone else NOTHING,
            f"New {_mac_list(port.macs_new)}" if port.macs_new else NOTHING,
        ))
    return rows


def _change_tags(change: Change) -> tuple[str, ...]:
    """Colour links that came up or went down, and ports that disappeared."""
    if change.kind == "Link" and change.after.casefold() == "up":
        return ("up",)
    if change.after == "Not present" or (change.kind == "Link" and change.before.casefold() == "up"):
        return ("down",)
    return ()
