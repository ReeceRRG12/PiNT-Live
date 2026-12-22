"""
PiNT Live — the table style shared by the results and comparison views.

ttk.Treeview draws thousands of rows quickly, but sits outside CTk's theming
and automatic scaling, so this keeps its colours, fonts and sizes in step.
"""

from functools import cache
from tkinter import font as tkfont, ttk
from typing import NamedTuple

import customtkinter as ctk

from pint_live.ui import theme


class Column(NamedTuple):
    """A column's label and how it uses the window. Widths are in logical pixels."""

    label: str
    narrowest: int
    share: int = 0      # of the width left when every column has what it wants
    usual: int = 0      # wanted before that, if wider than the narrowest


class TreeTable(ctk.CTkFrame):
    """A themed, scrollable Treeview. Subclasses supply _columns(), _names and the rows."""

    _names: list[str] = []      # switch names, which the first column fits before anything else
    _headings: list[str] = []   # the same with extra detail, if there is any
    _widths: list[int] = []     # as last set here, to notice a column dragged by hand

    def __init__(self, master, **kwargs):
        kwargs.setdefault("fg_color", theme.PANEL_BG)
        kwargs.setdefault("corner_radius", theme.CORNER_R)
        super().__init__(master, **kwargs)
        self._build_tree()

    def clear(self) -> None:
        """Remove all rows without rebuilding any widgets."""
        children = self._tree.get_children()
        if children:
            self._tree.delete(*children)

    def _columns(self) -> list[Column]:
        """Return the columns, tree column first."""
        raise NotImplementedError

    def _build_tree(self) -> None:
        """Create the one table widget and its two scrollbars."""
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        style = self._style = ttk.Style(self)
        # Aqua and Windows native heading renderers ignore dark background
        # colours. Clam gives the embedded table the same palette on both.
        style.theme_use("clam")
        style.layout("Pint.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        style.configure(
            "Pint.Treeview",
            background=theme.PANEL_BG,
            fieldbackground=theme.PANEL_BG,
            foreground=theme.TEXT_PRIMARY,
            rowheight=32,
            borderwidth=0,
            font=(theme.FONT_FAMILY, 11),
        )
        style.map(
            "Pint.Treeview",
            background=[("selected", theme.NAV_ACTIVE_BG)],
            foreground=[("selected", theme.TEXT_PRIMARY)],
        )
        style.configure(
            "Pint.Treeview.Heading",
            background=theme.NAV_INACTIVE_BG,
            foreground=theme.TEXT_PRIMARY,
            relief="flat",
            font=(theme.FONT_FAMILY, 11, "bold"),
            padding=(10, 9),
        )
        style.map(
            "Pint.Treeview.Heading",
            background=[("active", theme.NAV_ACTIVE_BG)],
        )

        self._tree = ttk.Treeview(
            self,
            show="tree headings",
            style="Pint.Treeview",
            selectmode="browse",
        )
        scrollbar_style = dict(
            fg_color=theme.PANEL_BG, button_color=theme.SEPARATOR,
            button_hover_color=theme.ACCENT_HOVER,
        )
        y_scroll = ctk.CTkScrollbar(self, orientation="vertical", command=self._tree.yview, **scrollbar_style)
        x_scroll = ctk.CTkScrollbar(self, orientation="horizontal", command=self._tree.xview, **scrollbar_style)
        self._tree.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)

        self._tree.grid(row=0, column=0, sticky="nsew", padx=(4, 0), pady=(4, 0))
        y_scroll.grid(row=0, column=1, sticky="ns", padx=(0, 4), pady=(4, 0))
        x_scroll.grid(row=1, column=0, sticky="ew", padx=(4, 0), pady=(0, 4))

        self._tree.tag_configure("switch", foreground=theme.ACCENT, background=theme.NAV_INACTIVE_BG, font=(theme.FONT_FAMILY, 11, "bold"))
        self._tree.tag_configure("up", foreground=theme.LINK_UP)
        self._tree.tag_configure("down", foreground=theme.LINK_DOWN)
        self._tree.tag_configure("disabled", foreground=theme.LINK_DISABLED)
        self._apply_tree_scaling()
        self._configure_columns()
        self._tree.bind("<Configure>", lambda event: self._fill_width())

    def _set_scaling(self, *args, **kwargs) -> None:
        super()._set_scaling(*args, **kwargs)
        if "_tree" in self.__dict__:
            self._apply_tree_scaling()
            self._configure_columns()

    def _apply_tree_scaling(self) -> None:
        # ttk is outside CTk's automatic widget scaling. Keep rows, headings
        # and fonts in the same logical units, including monitor DPI changes.
        scale = self._get_widget_scaling()
        font = (theme.FONT_FAMILY, -round(13 * scale))
        self._style.configure("Pint.Treeview", rowheight=round(32 * scale), font=font)
        self._style.configure(
            "Pint.Treeview.Heading", font=(*font, "bold"),
            padding=(round(10 * scale), round(9 * scale)),
        )
        self._tree.tag_configure("switch", font=(*font, "bold"))
        # Resizing the window asks for every name again, and measuring is slow on Windows.
        self._text_width = cache(tkfont.Font(self, (*font, "bold")).measure)

    def _configure_columns(self) -> None:
        columns = self._columns()
        scale = self._get_widget_scaling()
        value_ids = tuple(f"value_{idx}" for idx in range(1, len(columns)))
        self._tree.configure(columns=value_ids)

        first_width = round(columns[0].narrowest * scale)
        self._widths = [first_width]
        self._tree.heading("#0", text=columns[0].label, anchor="w")
        self._tree.column("#0", width=first_width, minwidth=first_width, stretch=False)

        for column_id, column in zip(value_ids, columns[1:]):
            width = round(column.narrowest * scale)
            self._tree.heading(column_id, text=column.label, anchor="w")
            self._tree.column(column_id, width=width, minwidth=round(40 * scale), stretch=False)
            self._widths.append(width)
        self._fill_width()

    def _fill_width(self) -> None:
        """Use a wide window's spare width for the text that is otherwise cut off."""
        column_ids = ("#0", *self._tree["columns"])
        if [self._tree.column(column_id, "width") for column_id in column_ids] != self._widths:
            return      # dragged by hand, so leave the widths alone until the columns change
        columns, scale = self._columns(), self._get_widget_scaling()
        widths = [round(column.narrowest * scale) for column in columns]
        spare = self._tree.winfo_width() - sum(widths)
        if spare > 0:
            names, headings = (
                max(map(self._text_width, texts), default=0) + round(28 * scale)    # 28 covers the indent
                for texts in (self._names, self._headings)
            )
            # Names come first because they need a known amount. A list can use any amount.
            usual = [(index, round(column.usual * scale)) for index, column in enumerate(columns)]
            for index, wanted in [(0, names), *usual, (0, headings)]:
                extra = min(spare, max(wanted - widths[index], 0))
                widths[index] += extra
                spare -= extra
            for index, column in enumerate(columns):
                if column.share:    # the last one takes any odd pixels
                    part = spare * column.share // sum(other.share for other in columns[index:])
                    widths[index] += part
                    spare -= part
        for column_id, width in zip(column_ids, widths):
            self._tree.column(column_id, width=width)
        self._widths = widths
