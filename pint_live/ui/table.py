"""A table with group headings that stay in view, painted in the app's own style."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from operator import is_
from typing import Any

from PySide6.QtCore import (
    QAbstractTableModel, QEvent, QItemSelection, QItemSelectionModel, QModelIndex, QRect, QRectF, Qt, QTimer, Signal,
)
from PySide6.QtGui import QFontMetrics, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QHeaderView, QStyledItemDelegate, QTableView, QToolTip,
)

from pint_live.ui import icons, theme
from pint_live.ui.widgets import MEDIUM, SEMIBOLD, menu, tip

ROW, HEADING = 38, 48
_LEFT, _RIGHT = 12, 6       # space either side of a cell's text


@dataclass(frozen=True)
class Column:
    title: str
    least: int              # narrower than this and the table scrolls sideways
    usual: int
    share: int = 0          # of any width left over
    drop: int = 0           # in a compact table, the highest goes first when space is short


@dataclass
class Cell:
    text: str = ""
    after: str = ""         # quieter text following the first
    badge: str = ""         # counted extras, such as "+3"
    tone: str = "text"
    icon: str = ""          # "spinner" turns while the table is animated
    pill: bool = False
    dot: str = ""           # a pill's dot
    mono: bool = False
    strong: bool = False
    every: list[str] = field(default_factory=list)      # all the values, when it shows only some

    def __str__(self) -> str:
        return " ".join(part for part in (self.text, self.after, self.badge) if part)

    @property
    def whole(self) -> str:
        """The cell in full, for copying a row. Blanks keep each address in step with its MAC."""
        return ", ".join(self.every) if self.every else str(self)


@dataclass
class Group:
    """A heading and the rows under it."""
    key: Any
    title: str
    notes: list[str] = field(default_factory=list)
    counts: list[tuple[str, str]] = field(default_factory=list)     # (text, tone), from the right
    warning: str = ""
    blocks: list[list[str]] = field(default_factory=list)           # a colour for each port
    rows: list = field(default_factory=list)
    item: Any = None

    def __str__(self) -> str:
        return ", ".join([self.title, *self.notes, *(text for text, _ in self.counts), *filter(None, [self.warning])])


class _Model(QAbstractTableModel):
    def __init__(self, columns: list[Column], cells):
        super().__init__()
        self.columns, self._describe = columns, cells
        self.rows: list = []        # Group headings and the items between them
        self._cells: dict[int, list[Cell]] = {}

    def show(self, rows: list) -> None:
        self.beginResetModel()
        self.rows, self._cells = rows, {}
        self.endResetModel()

    def cells(self, row: int) -> list[Cell]:
        """Described only when first seen, because a large site has thousands of rows."""
        if row not in self._cells:
            self._cells[row] = self._describe(self.rows[row])
        return self._cells[row]

    def refresh(self, row: int) -> None:
        self._cells.pop(row, None)
        self.dataChanged.emit(self.index(row, 0), self.index(row, len(self.columns) - 1))

    def refresh_all(self) -> None:
        self._cells = {}
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, len(self.columns) - 1))

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.columns)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.columns[section].title
        return None

    def data(self, index, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        item = self.rows[index.row()]
        if isinstance(item, Group):
            return str(item) if index.column() == 0 else ""
        return str(self.cells(index.row())[index.column()])


class _Delegate(QStyledItemDelegate):
    def paint(self, painter, option, index) -> None:
        self.parent().paint_cell(painter, option.rect, index.row(), index.column())


class Table(QTableView):
    """``cells`` turns one of the page's items into a Cell for each column."""

    picked = Signal(object)         # the item or Group now selected, or None
    opened = Signal(object)         # double-clicked, or Enter pressed
    folded = Signal()               # headings were opened or closed

    def __init__(self, columns: list[Column], cells, label: str, *, several: bool = False):
        super().__init__()
        self.setAccessibleName(label)
        self._model = _Model(columns, cells)
        self.setModel(self._model)
        self.setItemDelegate(_Delegate(self))
        self.groups: list[Group] = []
        self.actions_for = None         # item -> [(icon, tip, run)], shown on the row under the mouse
        self.dimmed = lambda item: False
        self.same = id                  # item -> what makes it the same one after a refresh
        self._closed: set = set()
        self._closed_in_search: set | None = None       # a search starts with every heading open
        self._headings: list[int] = []
        self._hover = -1
        self._over_heading: Group | None = None
        self._angle = 0
        self._fitting = self._dragged = self._compact = False
        self._hidden: set[int] = set()

        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setTabKeyNavigation(False)
        self.setMouseTracking(True)
        self.setAlternatingRowColors(False)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection if several else QAbstractItemView.SingleSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.viewport().setAutoFillBackground(False)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)
        self.verticalHeader().hide()
        self.verticalHeader().setMinimumSectionSize(ROW)
        self.verticalHeader().setDefaultSectionSize(ROW)
        header = self.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionsClickable(False)
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        header.setFixedHeight(38)
        header.setMinimumSectionSize(40)
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.sectionResized.connect(self._resized)
        header.sectionHandleDoubleClicked.connect(lambda _: self.fit(reset=True))
        self.selectionModel().selectionChanged.connect(lambda *_: self._picked())
        self.doubleClicked.connect(lambda index: self._open(index.row()))
        self._spin = QTimer(self, interval=40)
        self._spin.timeout.connect(self._turn)

    # ── Contents ───────────────────────────────────────────────────────────

    def show_items(self, items: list) -> None:
        """Show plain rows, without headings."""
        self.groups = []
        self._show(items)

    def show_groups(self, groups: list[Group], *, all_open: bool = False) -> None:
        """Show rows under headings. A search opens every group without forgetting which were closed."""
        self.groups, self._closed_in_search = groups, set() if all_open else None
        self._show_open()

    def _show_open(self) -> None:
        self._show([
            row for group in self.groups for row in (group, *(group.rows if self.is_open(group) else ()))
        ])
        self.folded.emit()

    def _identity(self, item):
        # Headings are made afresh each time.
        return (Group, item.key) if isinstance(item, Group) else self.same(item)

    def _show(self, rows: list) -> None:
        old = self._model.rows
        if len(rows) == len(old) and all(map(is_, rows, old)):
            self._model.refresh_all()       # the same rows, so everything else can stay as it is
            self._picked()
            return
        chosen = {self._identity(item) for item in self.selection()}
        current = self.currentIndex().row()
        current = self._identity(old[current]) if 0 <= current < len(old) else None
        places = [(bar, bar.value()) for bar in (self.verticalScrollBar(), self.horizontalScrollBar())]
        self.selectionModel().blockSignals(True)
        self._model.show(rows)
        before, self._headings = self._headings, [index for index, row in enumerate(rows) if isinstance(row, Group)]
        for index in before:            # Qt keeps the height of a row whatever is now on it
            self.setRowHeight(index, ROW)
        for index in self._headings:
            self.setRowHeight(index, HEADING)
        self.selectionModel().blockSignals(False)
        restored, last = QItemSelection(), len(self._model.columns) - 1
        for index, row in enumerate(rows):
            identity = self._identity(row)
            if identity in chosen:
                restored.select(self._model.index(index, 0), self._model.index(index, last))
            if identity == current:         # where the arrow keys and Shift start from
                self.selectionModel().setCurrentIndex(self._model.index(index, 0), QItemSelectionModel.NoUpdate)
        self.selectionModel().select(restored, QItemSelectionModel.Select)
        self.updateGeometries()
        for bar, place in places:
            bar.setValue(place)
        self._hover = -1
        self._picked()

    @property
    def items(self) -> list:
        return self._model.rows

    def selection(self) -> list:
        return [self._model.rows[index.row()] for index in self.selectionModel().selectedRows()]

    def select(self, item) -> None:
        for index, row in enumerate(self._model.rows):
            if row is item:
                self._select_only(self._model.index(index, max(self.columnAt(0), 0)))
                return

    def _select_only(self, index: QModelIndex) -> None:
        """Select one row and scroll to it. Qt's selectRow does something else while Shift or Ctrl is held."""
        self.selectionModel().setCurrentIndex(index, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
        self.scrollTo(index)

    def refresh(self, item) -> None:
        """Describe an item again after it has changed."""
        for index, row in enumerate(self._model.rows):
            if row is item:
                self._model.refresh(index)
                return

    def _picked(self) -> None:
        chosen = self.selection()
        self.picked.emit(chosen[0] if len(chosen) == 1 else None)
        self.viewport().update()

    def _open(self, row: int) -> None:
        item = self._model.rows[row]
        if not isinstance(item, Group):
            self.opened.emit(item)

    # ── Headings ───────────────────────────────────────────────────────────

    def _closed_now(self) -> set:
        return self._closed if self._closed_in_search is None else self._closed_in_search

    def is_open(self, group: Group) -> bool:
        return group.key not in self._closed_now()

    def toggle(self, group: Group) -> None:
        self._closed_now().symmetric_difference_update({group.key})
        self._show_open()

    def open_all(self, is_open: bool) -> None:
        self._closed = set() if is_open else {group.key for group in self.groups}
        self.show_groups(self.groups)

    def keep_closed(self, keys) -> None:
        """Forget which headings were closed, apart from these, when the results change."""
        self._closed &= set(keys)

    @property
    def any_open(self) -> bool:
        return any(self.is_open(group) for group in self.groups)

    def _pinned(self) -> tuple[Group, QRect] | None:
        """The heading of the first row in view, pushed up as the next heading arrives."""
        first = self.rowAt(0)
        place = bisect_right(self._headings, first) - 1
        if first < 0 or place < 0:
            return None
        heading = self._headings[place]
        if heading == first and self.rowViewportPosition(first) == 0:
            return None
        top = 0
        if place + 1 < len(self._headings):
            top = min(0, self.rowViewportPosition(self._headings[place + 1]) - HEADING)
        return self._model.rows[heading], QRect(0, top, self.viewport().width(), HEADING)

    def scrollTo(self, index, hint=QAbstractItemView.EnsureVisible) -> None:
        """Keep the row clear of the heading that stays in view."""
        super().scrollTo(index, hint)
        if self._headings and index.isValid() and not isinstance(self._model.rows[index.row()], Group):
            covered = HEADING - self.rowViewportPosition(index.row())
            if covered > 0:
                self.verticalScrollBar().setValue(self.verticalScrollBar().value() - covered)

    def _heading_at(self, position) -> Group | None:
        pinned = self._pinned()
        if pinned and pinned[1].contains(position):
            return pinned[0]
        row = self.rowAt(position.y())
        item = self._model.rows[row] if row >= 0 else None
        return item if isinstance(item, Group) else None

    # ── Columns ────────────────────────────────────────────────────────────

    def set_hidden(self, columns: set[int]) -> None:
        self._hidden = columns
        self.fit()

    def set_compact(self, compact: bool) -> None:
        """Leave out columns that do not fit, for when their details are shown elsewhere."""
        if compact != self._compact:
            self._compact, self._dragged = compact, False
            self.fit()

    def fit(self, *, reset: bool = False) -> None:
        """Share the width out, until the user sets a column by hand."""
        if reset:
            self._dragged = False
        room = self.viewport().width()
        shown = [pair for pair in enumerate(self._model.columns) if pair[0] not in self._hidden]
        while self._compact and sum(column.least for _, column in shown) > room:
            least_needed = max(shown, key=lambda pair: pair[1].drop)
            if not least_needed[1].drop:
                break
            shown.remove(least_needed)
        self._fitting = True        # or a click that hides columns would count as dragging one
        for index in range(len(self._model.columns)):
            self.setColumnHidden(index, all(index != place for place, _ in shown))
        if not self._dragged:
            self._share(shown, room)
        self._fitting = False

    def _share(self, shown: list[tuple[int, Column]], room: int) -> None:
        usual = sum(column.usual for _, column in shown)
        spare = room - usual
        shares = sum(column.share for _, column in shown) or 1
        slack = sum(column.usual - column.least for _, column in shown) or 1
        used = 0
        for position, (index, column) in enumerate(shown):
            if spare >= 0:
                width = column.usual + spare * column.share // shares
            else:
                width = max(column.least, column.usual + spare * (column.usual - column.least) // slack)
            if position == len(shown) - 1:
                width = max(width, room - used)
            self.setColumnWidth(index, width)
            used += width

    def _resized(self, *_) -> None:
        if not self._fitting and QApplication.mouseButtons() & Qt.LeftButton:
            self._dragged = True

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.fit()

    # ── Painting ───────────────────────────────────────────────────────────

    def animate(self, running: bool) -> None:
        self._spin.start() if running else self._spin.stop()

    def _turn(self) -> None:
        self._angle = (self._angle + 14) % 360
        self.viewport().update()

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        super().scrollContentsBy(dx, dy)
        self.viewport().update()        # the pinned heading does not move with the rows

    def paintEvent(self, event) -> None:
        painter = QPainter(self.viewport())
        width = self.viewport().width()
        first, last = self.rowAt(0), self.rowAt(self.viewport().height() - 1)
        last = len(self._model.rows) - 1 if last < 0 else last
        rows = range(max(first, 0), last + 1) if self._model.rows else ()
        chosen = {index.row() for index in self.selectionModel().selectedRows()}
        for row in rows:
            top, height = self.rowViewportPosition(row), self.rowHeight(row)
            if not isinstance(self._model.rows[row], Group):
                if row in chosen:
                    painter.fillRect(0, top, width, height, theme.colour("selection"))
                    painter.fillRect(0, top, 3, height, theme.colour("accent"))
                elif row == self._hover:
                    painter.fillRect(0, top, width, height, theme.colour("hover"))
            painter.fillRect(0, top + height - 1, width, 1, theme.colour("line"))
        painter.end()
        super().paintEvent(event)

        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.Antialiasing)
        if self.actions_for is not None and 0 <= self._hover < len(self._model.rows):
            self._paint_actions(painter, self._hover, self._hover in chosen)
        for row in rows:
            if isinstance(self._model.rows[row], Group):
                self._paint_heading(
                    painter, QRect(0, self.rowViewportPosition(row), width, HEADING),
                    self._model.rows[row], row in chosen,
                )
        pinned = self._pinned()
        if pinned:
            group, rect = pinned
            painter.fillRect(rect, theme.colour("panel"))
            self._paint_heading(painter, rect, group, False)

    def paint_cell(self, painter: QPainter, rect: QRect, row: int, column: int) -> None:
        item = self._model.rows[row]
        if isinstance(item, Group):
            return
        cell = self._model.cells(row)[column]
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        if self.dimmed(item):
            painter.setOpacity(0.72)
        area = QRect(rect.x() + _LEFT, rect.y(), rect.width() - _LEFT - _RIGHT, rect.height() - 1)
        if cell.pill:
            _paint_pill(painter, area, cell)
        else:
            if cell.icon:
                self._paint_icon(painter, area, cell)
                area.setLeft(area.left() + 24)
            _paint_text(painter, area, cell)
        painter.restore()

    def _paint_icon(self, painter: QPainter, area: QRect, cell: Cell) -> None:
        middle = area.center().y() + 0.5
        if cell.icon != "spinner":
            icons.draw(painter, cell.icon, area.x(), middle - 8, 16, cell.tone)
            return
        circle = QRectF(area.x() + 2, middle - 6, 12, 12)
        painter.setPen(QPen(theme.colour("raised"), 2))
        painter.drawEllipse(circle)
        painter.setPen(QPen(theme.colour("accent"), 2, Qt.SolidLine, Qt.RoundCap))
        painter.drawArc(circle, -self._angle * 16, 100 * 16)

    def _paint_heading(self, painter: QPainter, rect: QRect, group: Group, chosen: bool) -> None:
        painter.save()
        painter.setClipRect(rect)
        painter.fillRect(rect, theme.colour("raised", 0.75 if group is self._over_heading else 0.5))
        painter.fillRect(rect.x(), rect.bottom(), rect.width(), 1, theme.colour("border"))
        if chosen and self.hasFocus():
            painter.fillRect(rect.x(), rect.y(), 3, rect.height(), theme.colour("accent"))
        icons.draw(painter, "down" if self.is_open(group) else "right", 13, rect.center().y() - 6, 13, "muted")

        right = rect.right() - 16
        for text, tone in reversed(group.counts):
            right = _paint_right(painter, rect, right, text, tone) - 16
        if group.warning:
            right = _paint_warning(painter, rect, right, group.warning) - 16

        x = 36
        painter.setFont(theme.font(14, SEMIBOLD))
        painter.setPen(theme.colour("text"))
        x += _paint_run(painter, rect, x, right, group.title) + 14
        painter.setFont(theme.font(12))
        painter.setPen(theme.colour("muted"))
        for note in group.notes:
            x += _paint_run(painter, rect, x, right, note) + 14
        plate = _plate_width(group.blocks)
        if plate and x + plate + 10 < right:
            _paint_plate(painter, right - plate, rect.center().y() - 6, group.blocks)
        painter.restore()

    # ── Row buttons ────────────────────────────────────────────────────────

    def _buttons(self, row: int) -> list[tuple[QRect, tuple]]:
        item = self._model.rows[row]
        actions = [] if isinstance(item, Group) else self.actions_for(item)
        top = self.rowViewportPosition(row) + (ROW - 28) // 2
        left = self.viewport().width() - 10 - 30 * len(actions)
        return [(QRect(left + 30 * place, top, 28, 28), action) for place, action in enumerate(actions)]

    def _paint_actions(self, painter: QPainter, row: int, chosen: bool) -> None:
        buttons = self._buttons(row)
        if not buttons:
            return
        area = buttons[0][0].united(buttons[-1][0]).adjusted(-6, -3, 10, 3)
        painter.fillRect(area, theme.colour("selection" if chosen else "hover"))
        mouse = self.viewport().mapFromGlobal(self.cursor().pos())
        for rect, (name, *_rest) in buttons:
            over = rect.contains(mouse)
            if over:
                painter.setPen(Qt.NoPen)
                painter.setBrush(theme.colour("raised"))
                painter.drawRoundedRect(rect, 7, 7)
            icons.draw(painter, name, rect.x() + 6, rect.y() + 6, 16, "text" if over else "muted")

    def _button_at(self, position):
        if self.actions_for is None or self._hover < 0:
            return None
        return next((action for rect, action in self._buttons(self._hover) if rect.contains(position)), None)

    # ── Mouse and keys ─────────────────────────────────────────────────────

    def mouseMoveEvent(self, event) -> None:
        position = event.position().toPoint()
        self._over_heading = self._heading_at(position)
        self._hover = -1 if self._over_heading else self.rowAt(position.y())
        over = self._over_heading or self._button_at(position)
        self.viewport().setCursor(Qt.PointingHandCursor if over else Qt.ArrowCursor)
        self.viewport().update()
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event) -> None:
        position = event.position().toPoint()
        if event.button() == Qt.LeftButton:
            heading, button = self._heading_at(position), self._button_at(position)
            if heading is not None:
                self.toggle(heading)
                return
            if button is not None:
                QTimer.singleShot(0, self, lambda: button[2]() if self.isEnabled() else None)
                return
            if self.rowAt(position.y()) < 0:
                self.clearSelection()
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        position = event.position().toPoint()
        if self._heading_at(position) is None and self._button_at(position) is None:
            super().mouseDoubleClickEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover, self._over_heading = -1, None
        self.viewport().update()
        super().leaveEvent(event)

    def keyPressEvent(self, event) -> None:
        row = self.currentIndex().row()
        item = self._model.rows[row] if 0 <= row < len(self._model.rows) else None
        key = event.key()
        if event.matches(QKeySequence.Copy):
            self.copy()
        elif isinstance(item, Group) and (
            key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space)
            or key == Qt.Key_Left and self.is_open(item) or key == Qt.Key_Right and not self.is_open(item)
        ):
            self.toggle(item)
            self.select(item)
        elif key in (Qt.Key_Return, Qt.Key_Enter) and item is not None:
            self._open(row)
        elif key == Qt.Key_Escape and self.selection():
            self.clearSelection()
        else:
            super().keyPressEvent(event)

    def viewportEvent(self, event) -> bool:
        if event.type() == QEvent.ToolTip:
            QToolTip.showText(event.globalPos(), tip(self._tip(event.pos())), self.viewport())
            return True
        return super().viewportEvent(event)

    def _tip(self, position) -> str:
        """A button's name, a heading's warning, or the whole of a cell cut short."""
        button, heading = self._button_at(position), self._heading_at(position)
        if button is not None:
            return button[1]
        if heading is not None:
            return heading.warning
        index = self.indexAt(position)
        if not index.isValid():
            return ""
        cell = self._model.cells(index.row())[index.column()]
        room = self.columnWidth(index.column()) - _LEFT - _RIGHT - (24 if cell.icon else 0)
        return str(cell) if _width(cell) > room else ""

    # ── Copying ────────────────────────────────────────────────────────────

    def _copy_text(self, text: str) -> None:
        confirm = getattr(self.window(), "confirm_plain_copy", None)
        if confirm is None or confirm():
            QApplication.clipboard().setText(text)

    def copy(self) -> None:
        # Including any columns that only a narrow window has left out.
        shown = [index for index in range(len(self._model.columns)) if index not in self._hidden]
        lines = [
            "\t".join(self._model.cells(index.row())[column].whole for column in shown)
            for index in sorted(self.selectionModel().selectedRows(), key=lambda index: index.row())
            if not isinstance(self._model.rows[index.row()], Group)
        ]
        if lines:
            self._copy_text("\n".join(lines))

    def _context_menu(self, position) -> None:
        index = self.indexAt(position)
        if self._heading_at(position) is not None or not index.isValid():
            return
        if not self.selectionModel().isSelected(index):
            self._select_only(index)
        item, cell = self._model.rows[index.row()], self._model.cells(index.row())[index.column()]
        choices = menu(self)
        choices.setAttribute(Qt.WA_DeleteOnClose)
        if cell.text or cell.every:
            title, every = self._model.columns[index.column()].title, [value for value in cell.every if value]
            choices.addAction(
                f"Copy {title}" + (f" (all {len(every):,})" if len(every) > 1 else ""),
                lambda: self._copy_text(", ".join(every) or cell.text))
        choices.addAction("Copy row", self.copy)
        if self.actions_for is not None:
            choices.addSeparator()
            for name, text, run in self.actions_for(item):
                choices.addAction(icons.icon(name, "muted", 16), text, run)
        choices.popup(self.viewport().mapToGlobal(position))


# ── Drawing ────────────────────────────────────────────────────────────────

def _cell_font(cell: Cell):
    return theme.font(12 if cell.mono else 13, SEMIBOLD if cell.strong else 400, cell.mono)


def _width(cell: Cell) -> int:
    main, small = QFontMetrics(_cell_font(cell)), QFontMetrics(theme.font(12))
    width = main.horizontalAdvance(cell.text)
    width += small.horizontalAdvance(cell.after) + 7 if cell.after else 0
    return width + (small.horizontalAdvance(cell.badge) + 20 if cell.badge else 0)


def _paint_text(painter: QPainter, area: QRect, cell: Cell) -> None:
    small = QFontMetrics(theme.font(12))
    badge = small.horizontalAdvance(cell.badge) + 12 if cell.badge else 0
    room = area.width() - (badge + 7 if badge else 0)
    font = _cell_font(cell)
    painter.setFont(font)
    painter.setPen(theme.colour(cell.tone))
    metrics = QFontMetrics(font)
    text = metrics.elidedText(cell.text, Qt.ElideRight, max(room, 0))
    painter.drawText(area, Qt.AlignVCenter | Qt.TextSingleLine, text)
    used = metrics.horizontalAdvance(text)
    spare = room - used - 7
    # The start of a long name still helps. The start of a word such as "Reserved" does not.
    if cell.after and (spare > 50 or spare > small.horizontalAdvance(cell.after)):
        painter.setFont(theme.font(12))
        painter.setPen(theme.colour("muted"))
        after = small.elidedText(cell.after, Qt.ElideRight, spare)
        painter.drawText(area.adjusted(used + 7, 0, 0, 0), Qt.AlignVCenter | Qt.TextSingleLine, after)
        used += 7 + small.horizontalAdvance(after)
    if badge:
        chip = QRect(area.x() + used + 7, area.center().y() - 9, badge, 19)
        painter.setPen(Qt.NoPen)
        painter.setBrush(theme.colour("raised"))
        painter.drawRoundedRect(chip, 6, 6)
        painter.setFont(theme.font(11, MEDIUM))
        painter.setPen(theme.colour("muted"))
        painter.drawText(chip, Qt.AlignCenter, cell.badge)


def _paint_pill(painter: QPainter, area: QRect, cell: Cell) -> None:
    font = theme.font(12, MEDIUM)
    metrics = QFontMetrics(font)
    text = metrics.elidedText(cell.text, Qt.ElideRight, area.width() - 26)
    pill = QRectF(area.x(), area.center().y() - 10.5, metrics.horizontalAdvance(text) + 28, 22)
    painter.setPen(Qt.NoPen)
    painter.setBrush(theme.colour(cell.tone, 0.13))
    painter.drawRoundedRect(pill, 11, 11)
    painter.setBrush(theme.colour(cell.dot or cell.tone))
    painter.drawEllipse(QRectF(pill.x() + 9, pill.center().y() - 3, 6, 6))
    painter.setFont(font)
    painter.setPen(theme.colour(cell.tone))
    painter.drawText(pill.adjusted(20, 0, 0, 0), Qt.AlignVCenter | Qt.TextSingleLine, text)


def _paint_run(painter: QPainter, rect: QRect, x: int, right: int, text: str) -> int:
    """Draw one piece of a heading and return its width."""
    text = painter.fontMetrics().elidedText(text, Qt.ElideRight, max(right - x, 0))
    painter.drawText(QRect(x, rect.y(), rect.width(), rect.height()), Qt.AlignVCenter | Qt.TextSingleLine, text)
    return painter.fontMetrics().horizontalAdvance(text)


def _paint_right(painter: QPainter, rect: QRect, right: int, text: str, tone: str) -> int:
    painter.setFont(theme.font(12, MEDIUM))
    painter.setPen(theme.colour(tone))
    width = painter.fontMetrics().horizontalAdvance(text)
    painter.drawText(QRect(right - width, rect.y(), width + 2, rect.height()), Qt.AlignVCenter, text)
    return right - width


def _paint_warning(painter: QPainter, rect: QRect, right: int, text: str) -> int:
    painter.setFont(theme.font(12, MEDIUM))
    label = "Incomplete"
    width = painter.fontMetrics().horizontalAdvance(label) + 34
    pill = QRectF(right - width, rect.center().y() - 10.5, width, 22)
    painter.setPen(Qt.NoPen)
    painter.setBrush(theme.colour("warning", 0.14))
    painter.drawRoundedRect(pill, 11, 11)
    icons.draw(painter, "warning", pill.x() + 8, pill.y() + 4, 14, "warning")
    painter.setPen(theme.colour("warning"))
    painter.drawText(pill.adjusted(26, 0, 0, 0), Qt.AlignVCenter, label)
    return round(pill.x())


_PORT, _PITCH, _GAP = 5, 7, 7


def _plate_width(blocks: list[list[str]]) -> int:
    return sum(-(-len(block) // 2) * _PITCH + _GAP for block in blocks) - _GAP if blocks else 0


def _paint_plate(painter: QPainter, x: int, y: int, blocks: list[list[str]]) -> None:
    """The switch's ports as they are laid out on its front: odd above, even below."""
    painter.setPen(Qt.NoPen)
    for block in blocks:
        for place, role in enumerate(block):
            painter.setBrush(theme.colour(role))
            painter.drawRoundedRect(QRectF(x + place // 2 * _PITCH, y + place % 2 * _PITCH, _PORT, _PORT), 1.3, 1.3)
        x += -(-len(block) // 2) * _PITCH + _GAP
