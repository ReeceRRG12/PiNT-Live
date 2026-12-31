"""The controls every page is built from."""

from __future__ import annotations

import re
import sys
from html import escape

from PySide6.QtCore import (
    QEasingCurve, QEvent, QEventLoop, QPoint, QPropertyAnimation, QRectF, QSize, Qt, QTimer,
    QVariantAnimation, Signal,
)
from PySide6.QtGui import QAction, QColor, QFont, QFontMetrics, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QFrame, QGraphicsDropShadowEffect, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QMenu, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from shiboken6 import isValid

from pint_live.ui import icons, theme

MEDIUM, SEMIBOLD = QFont.Weight.Medium, QFont.Weight.DemiBold


def tip(text: str) -> str:
    """Tooltip text shown literally. Qt would otherwise read a switch's '<' as HTML."""
    return f"<p style='white-space: pre-wrap; margin: 0'>{escape(text)}</p>" if text else ""


def row(*items, spacing: int = 8, margins=(0, 0, 0, 0)) -> QHBoxLayout:
    return _fill(QHBoxLayout(), items, spacing, margins)


def column(*items, spacing: int = 8, margins=(0, 0, 0, 0)) -> QVBoxLayout:
    return _fill(QVBoxLayout(), items, spacing, margins)


def _fill(layout, items, spacing, margins):
    """Add widgets and layouts in turn. A number is a fixed gap and None takes up the slack."""
    layout.setSpacing(spacing)
    layout.setContentsMargins(*margins)
    for item in items:
        if item is None:
            layout.addStretch(1)
        elif isinstance(item, int):
            layout.addSpacing(item)
        elif isinstance(item, QWidget):
            layout.addWidget(item)
        else:
            layout.addLayout(item)
    return layout


# ── Text ───────────────────────────────────────────────────────────────────

def protected(widget: QWidget) -> bool:
    controller = getattr(widget.window(), "workspaces", None)
    return controller is not None and controller.protected


class Label(QLabel):
    """Plain text, so nothing a switch sends is ever read as markup."""

    _own_copy = False       # whether copying must go through selectedText, not Qt

    def __init__(self, text: str = "", size: int = 13, weight=QFont.Weight.Normal, tone: str = "",
                 *, wrap: bool = False, mono: bool = False, selectable: bool = False):
        super().__init__()
        self.setTextFormat(Qt.PlainText)
        self.setFont(theme.font(size, weight, mono))
        self.setProperty("tone", tone)
        self.setWordWrap(wrap)
        if selectable:
            self.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.setText(text)

    def _copy(self):
        if self.hasSelectedText() and (not protected(self) or self.window().confirm_plain_copy()):
            QApplication.clipboard().setText(self.selectedText())

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.Copy) and (self._own_copy or protected(self)):
            self._copy()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        if (not (self._own_copy or protected(self))
                or not self.textInteractionFlags() & Qt.TextSelectableByMouse):
            return super().contextMenuEvent(event)
        choices = menu(self)
        choices.setAttribute(Qt.WA_DeleteOnClose)
        choices.addAction("Copy", self._copy).setEnabled(self.hasSelectedText())
        choices.addAction("Select All", lambda: self.setSelection(0, len(self.text())))
        choices.popup(event.globalPos())

    def set_tone(self, tone: str) -> None:
        if self.property("tone") != tone:
            self.setProperty("tone", tone)
            self.style().polish(self)


class ElidedLabel(Label):
    """One line that shortens to fit, with the whole text in its tooltip."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def paintEvent(self, event) -> None:
        shown = self.fontMetrics().elidedText(self.text(), Qt.ElideRight, self.width())
        self.setToolTip(tip(self.text()) if shown != self.text() else "")
        painter = QPainter(self)
        painter.setPen(theme.colour(self.property("tone") or "text"))
        painter.drawText(self.rect(), int(self.alignment()) | Qt.TextSingleLine, shown)


# ── Buttons ────────────────────────────────────────────────────────────────

class Button(QPushButton):
    """A push button. ``kind`` is primary, danger, quiet, icon or link; blank is the standard one."""

    def __init__(self, text: str = "", icon: str = "", kind: str = "", on_click=None, tip_text: str = "",
                 icon_size: int = 17):
        super().__init__(text)
        self._icon, self._icon_size = icon, icon_size
        self.setProperty("kind", kind)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)        # so a click does not leave a focus ring behind
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.set_tip(tip_text)
        if on_click is not None:
            self.clicked.connect(lambda: on_click())
        self.retheme()

    def set_tip(self, text: str) -> None:
        self.setToolTip(text)
        if not self.text():
            self.setAccessibleName(text)

    def set_icon(self, name: str) -> None:
        self._icon = name
        self.retheme()

    def set_kind(self, kind: str) -> None:
        self.setProperty("kind", kind)
        self.style().polish(self)
        self.retheme()

    def retheme(self) -> None:
        if self._icon:
            role = {"primary": "on_accent", "danger": "danger"}.get(self.property("kind"), "muted")
            gap = 4 if self.text() else 0       # Qt always leaves 4 more
            self.setIconSize(QSize(self._icon_size + gap, self._icon_size))
            self.setIcon(icons.icon(self._icon, role, self._icon_size, gap=gap))


class MenuButton(Button):
    """A button that opens a menu, marked with a chevron."""

    def __init__(self, text: str, icon: str = "", kind: str = "", menu: QMenu | None = None):
        super().__init__(text, icon, kind)
        self.setStyleSheet("text-align: left; padding-right: 32px;")
        self.clicked.connect(self._open)
        self._menu = menu

    def set_menu(self, menu: QMenu) -> None:
        self._menu = menu

    def _open(self) -> None:
        self._menu.setMinimumWidth(self.width())
        size, window = self._menu.sizeHint(), self.window()
        origin = self.mapTo(window, QPoint())
        x = self.width() - size.width() if origin.x() + size.width() > window.width() else 0
        y = self.height() + 5
        if origin.y() + y + size.height() > window.height() and origin.y() >= size.height() + 5:
            y = -size.height() - 5
        self._menu.popup(self.mapToGlobal(QPoint(x, y)))

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        role = "faint" if not self.isEnabled() else "on_accent" if self.property("kind") == "primary" else "muted"
        icons.draw(QPainter(self), "down", self.width() - 24, (self.height() - 12) / 2, 12, role)


class Select(MenuButton):
    """Choose one of a few options."""
    changed = Signal(str)

    def __init__(self, options, value: str, label: str):
        super().__init__(value)
        self._label = label
        choices = menu(self)
        for option in options:
            choices.addAction(option, lambda option=option: self._choose(option))
        self.set_menu(choices)
        self.set_value(value)

    @property
    def value(self) -> str:
        return self.text()

    def set_value(self, value: str) -> None:
        self.setText(value)
        self.setAccessibleName(f"{self._label}: {value}")

    def _choose(self, option: str) -> None:
        self.set_value(option)
        self.changed.emit(option)


def menu(parent: QWidget) -> QMenu:
    return _rounded(QMenu(parent))


def _rounded(result: QMenu) -> QMenu:
    """Round a menu's corners, which needs a see-through window behind it."""
    result.setProperty("rounded", True)
    flags = Qt.FramelessWindowHint
    if sys.platform != "darwin":        # a Mac's shadow follows the corners, others stay square
        flags |= Qt.NoDropShadowWindowHint
    result.setWindowFlags(result.windowFlags() | flags)
    result.setAttribute(Qt.WA_TranslucentBackground)
    return result


class _Segment(QPushButton):
    """Wide enough for its label in bold, which choosing it brings."""

    def __init__(self, text: str):
        super().__init__(text)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.TabFocus)
        self.setCursor(Qt.PointingHandCursor)

    def sizeHint(self) -> QSize:
        plain, bold = (QFontMetrics(theme.font(weight=weight)).horizontalAdvance(self.text()) for weight in (400, SEMIBOLD))
        return super().sizeHint() + QSize(max(0, bold - plain), 0)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()


class Segmented(QFrame):
    """A row of choices with one selected. ``options`` pairs each value with its label."""
    changed = Signal(str)

    def __init__(self, options, value: str, label: str = ""):
        super().__init__()
        self.setAccessibleName(label)
        self._thumb = QWidget(self)
        self._thumb.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._slide = QPropertyAnimation(self._thumb, b"geometry", self)
        self._slide.setDuration(140)
        self._slide.setEasingCurve(QEasingCurve.OutCubic)
        self._labels = dict(options)
        self._buttons: dict[str, QPushButton] = {}
        group = QButtonGroup(self)
        layout = row(spacing=2, margins=(3, 3, 3, 3))
        self.setLayout(layout)
        for key, text in self._labels.items():
            button = _Segment(text)
            button.clicked.connect(lambda _, key=key: self._choose(key))
            group.addButton(button)
            layout.addWidget(button)
            self._buttons[key] = button
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.value = value
        self._buttons[value].setChecked(True)
        self.retheme()

    def retheme(self) -> None:
        colours = theme.current()
        self.setStyleSheet(
            f"Segmented {{ background: {colours.field}; border: 1px solid {colours.border}; border-radius: 9px; }}"
            f"QPushButton {{ background: transparent; border: 1px solid transparent; border-radius: 6px;"
            f" color: {colours.muted}; min-height: 24px; padding: 0 12px; }}"
            f"QPushButton:hover {{ color: {colours.text}; }}"
            f"QPushButton:checked {{ color: {colours.text}; font-weight: 600; }}"
            f"QPushButton:focus {{ border-color: {colours.accent}; }}"
            f"QPushButton:disabled {{ color: {colours.faint}; }}"
        )
        self._thumb.setStyleSheet(f"background: {colours.raised}; border: 1px solid {colours.border}; border-radius: 6px;")

    def set_value(self, value: str) -> None:
        self.value = value
        self._buttons[value].setChecked(True)
        self._move(animated=self.isVisible())

    def set_counts(self, counts: dict[str, int]) -> None:
        for key, count in counts.items():
            self._buttons[key].setText(f"{self._labels[key]}  {count:,}")

    def _choose(self, key: str) -> None:
        if key != self.value:
            self.set_value(key)
            self.changed.emit(key)

    def _move(self, animated: bool) -> None:
        target = self._buttons[self.value].geometry()
        self._slide.stop()
        if animated and self._thumb.geometry().isValid():
            self._slide.setStartValue(self._thumb.geometry())
            self._slide.setEndValue(target)
            self._slide.start()
        else:
            self._thumb.setGeometry(target)

    def event(self, event) -> bool:
        # The buttons move whenever a count changes width, and the thumb has to follow.
        if event.type() in (QEvent.LayoutRequest, QEvent.Resize, QEvent.Show):
            result = super().event(event)
            self.layout().activate()
            self._move(animated=False)
            self._thumb.lower()
            return result
        return super().event(event)


class Toggle(QCheckBox):
    """An on and off switch."""

    def __init__(self, label: str, on: bool = False):
        super().__init__()
        self.setAccessibleName(label)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setFixedSize(40, 24)
        self._position = float(on)
        self.setChecked(on)
        self._slide = QVariantAnimation(self, duration=140, easingCurve=QEasingCurve.OutCubic)
        self._slide.valueChanged.connect(self._moved)
        self.toggled.connect(self._start)

    def _start(self, on: bool) -> None:
        self._slide.stop()
        self._slide.setStartValue(self._position)
        self._slide.setEndValue(float(on))
        self._slide.start()

    def _moved(self, position: float) -> None:
        self._position = position
        self.update()

    def hitButton(self, position) -> bool:
        return self.rect().contains(position)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        on = self.isChecked()
        painter.setPen(QPen(theme.colour("accent" if on or self.hasFocus() else "border"), 1))
        painter.setBrush(theme.colour("accent" if on else "raised"))
        painter.drawRoundedRect(QRectF(1.5, 2.5, 37, 19), 9.5, 9.5)
        if self.hasFocus():
            painter.setPen(QPen(theme.colour("text"), 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(QRectF(1.5, 2.5, 37, 19), 9.5, 9.5)
        painter.setPen(Qt.NoPen)
        painter.setBrush(theme.colour("on_accent" if on else "muted"))
        painter.drawEllipse(QRectF(5 + 17 * self._position, 6, 12, 12))


# ── Fields ─────────────────────────────────────────────────────────────────

class Field(QLineEdit):
    def __init__(self, placeholder: str = "", label: str = "", icon: str = ""):
        super().__init__()
        self.setPlaceholderText(placeholder)
        self.setAccessibleName(label or placeholder)
        self._icons: list[tuple[QAction, str]] = []
        if icon:
            self._add_icon(icon, QLineEdit.LeadingPosition, label).triggered.connect(lambda: self.setFocus())

    def _add_icon(self, name: str, position, text: str) -> QAction:
        """``text`` is its tooltip, and what a screen reader calls it."""
        action = QAction(text, self)
        self._icons.append((action, name))
        self.addAction(action, position)
        self.retheme()
        return action

    def retheme(self) -> None:
        for action, name in self._icons:
            action.setIcon(icons.icon(name, "muted", 16))

    def _share(self, cut=False):
        if self.hasSelectedText() and self.echoMode() == QLineEdit.Normal and self.window().confirm_plain_copy():
            if cut:
                self.cut()
            else:
                self.copy()

    def keyPressEvent(self, event):
        if protected(self) and (event.matches(QKeySequence.Copy) or event.matches(QKeySequence.Cut)):
            self._share(event.matches(QKeySequence.Cut))
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event) -> None:
        if protected(self):
            choices = menu(self)
            choices.addAction("Undo", self.undo).setEnabled(self.isUndoAvailable())
            choices.addAction("Redo", self.redo).setEnabled(self.isRedoAvailable())
            choices.addSeparator()
            share = self.hasSelectedText() and self.echoMode() == QLineEdit.Normal
            choices.addAction("Cut", lambda: self._share(True)).setEnabled(share)
            choices.addAction("Copy", lambda: self._share()).setEnabled(share)
            choices.addAction("Paste", self.paste)
            choices.addAction("Select All", self.selectAll)
        else:
            choices = _rounded(self.createStandardContextMenu())
        choices.setAttribute(Qt.WA_DeleteOnClose)
        choices.popup(event.globalPos())


class SearchField(Field):
    """Search as you type, with a pause so a long list is not filtered on every key."""
    searched = Signal(str)

    def __init__(self, placeholder: str, label: str):
        super().__init__(placeholder, label, "search")
        clear = self._add_icon("close", QLineEdit.TrailingPosition, "Clear")
        clear.setVisible(False)
        clear.triggered.connect(self.clear)
        self._pause = QTimer(self, interval=120, singleShot=True)
        self._pause.timeout.connect(lambda: self.searched.emit(self.text().strip()))
        self.textChanged.connect(lambda text: (clear.setVisible(bool(text)), self._pause.start()))

    def reset(self) -> None:
        """Empty the box without it searching again."""
        self.clear()
        self._pause.stop()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape and self.text():
            self.clear()
        else:
            super().keyPressEvent(event)


class PasswordField(Field):
    def __init__(self, placeholder: str = "", label: str = ""):
        super().__init__(placeholder, label)
        self.setEchoMode(QLineEdit.Password)
        self._reveal = self._add_icon("eye", QLineEdit.TrailingPosition, "Show password")
        self._reveal.triggered.connect(self._toggle)

    def _toggle(self) -> None:
        hidden = self.echoMode() == QLineEdit.Password
        self.setEchoMode(QLineEdit.Normal if hidden else QLineEdit.Password)
        self._reveal.setText("Hide password" if hidden else "Show password")
        self._icons = [(self._reveal, "eye_off" if hidden else "eye")]
        self.retheme()


class Stepper(QFrame):
    """A small number with buttons on each side. The arrow keys work too."""
    changed = Signal(int)

    def __init__(self, value: int, least: int, most: int, label: str):
        super().__init__()
        self._least, self._most, self._label = least, most, label
        self._number = Label(weight=SEMIBOLD)
        self._number.setAlignment(Qt.AlignCenter)
        self._number.setFixedWidth(34)
        self._less = Button(icon="minus", kind="icon", on_click=lambda: self.set_value(self.value - 1), tip_text="Fewer", icon_size=14)
        self._more = Button(icon="plus", kind="icon", on_click=lambda: self.set_value(self.value + 1), tip_text="More", icon_size=14)
        for button in (self._less, self._more):
            button.setAutoRepeat(True)
            button.setFocusPolicy(Qt.NoFocus)
        self.setLayout(row(self._less, self._number, self._more, spacing=0, margins=(1, 0, 1, 0)))
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.setFocusPolicy(Qt.TabFocus)
        self.set_value(value)

    def set_value(self, value: int) -> None:
        self.value = min(max(value, self._least), self._most)
        self._number.setText(str(self.value))
        self.setAccessibleName(f"{self._label}: {self.value}")
        self._less.setEnabled(self.value > self._least)
        self._more.setEnabled(self.value < self._most)
        self.changed.emit(self.value)

    def keyPressEvent(self, event) -> None:
        step = {Qt.Key_Up: 1, Qt.Key_Right: 1, Qt.Key_Plus: 1, Qt.Key_Down: -1, Qt.Key_Left: -1, Qt.Key_Minus: -1}
        if event.key() in step:
            self.set_value(self.value + step[event.key()])
        else:
            super().keyPressEvent(event)


# ── Panels ─────────────────────────────────────────────────────────────────

class Card(QFrame):
    def __init__(self, layout=None):
        super().__init__()
        self.setObjectName("card")
        if layout is not None:
            self.setLayout(layout)


def rule() -> QFrame:
    line = QFrame()
    line.setObjectName("rule")
    line.setFixedHeight(1)
    return line


def scrolling(content: QWidget) -> QScrollArea:
    area = QScrollArea()
    content.setObjectName("scroll")
    area.setWidget(content)
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    return area


def section(title: str, content) -> QVBoxLayout:
    return column(Label(title, 12, SEMIBOLD, "muted"), rule(), content, spacing=8)


def facts(pairs: list[tuple[str, str]]) -> QGridLayout:
    """Names and values in two columns, leaving out anything blank."""
    grid = QGridLayout()
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(12)
    grid.setVerticalSpacing(7)
    grid.setColumnMinimumWidth(0, 78)
    grid.setColumnStretch(1, 1)
    for line, (name, value) in enumerate(pair for pair in pairs if pair[1]):
        grid.addWidget(Label(name, 12, tone="muted"), line, 0, Qt.AlignTop)
        grid.addWidget(LongLabel(value), line, 1)
    return grid


class LongLabel(Label):
    """A wrapped value that may contain a word wider than its panel, such as a build path."""

    _BREAK = "\u200b"        # invisible, and lets Qt wrap inside a long word
    _own_copy = True         # Qt would copy the breaks too

    def __init__(self, text: str):
        breakable = re.sub(r"\S{25,}", lambda word: re.sub(r"(?<=[/_.,:;()\-])|(?<=\w{24})(?=\w)", self._BREAK, word[0]), text)
        super().__init__(breakable, wrap=True, selectable=True)

    def selectedText(self) -> str:
        return super().selectedText().replace(self._BREAK, "")


class Details(Card):
    """A panel beside a table that shows the selected row in full."""

    def __init__(self, on_close):
        super().__init__()
        self.setFixedWidth(344)
        self._title = ElidedLabel(size=17, weight=SEMIBOLD)
        self._where = ElidedLabel(size=12, tone="muted")
        close = Button(icon="close", kind="icon", on_click=on_close, tip_text="Close details", icon_size=15)
        head = row(column(self._title, self._where, spacing=2), close, margins=(18, 14, 10, 12))
        head.setStretch(0, 1)
        head.setAlignment(close, Qt.AlignTop)
        self._area = scrolling(QWidget())
        self.setLayout(column(head, rule(), self._area, spacing=0, margins=(1, 1, 1, 8)))
        self.hide()

    def show_parts(self, title: str, where: str, parts: list) -> None:
        self._title.setText(title)
        self._where.setText(where)
        body = QWidget()
        body.setObjectName("scroll")
        body.setLayout(column(*parts, None, spacing=18, margins=(18, 16, 14, 14)))
        self._area.setWidget(body)      # and deletes the last one
        self.show()


class IconLabel(QWidget):
    """A single icon that takes the theme's colours."""

    def __init__(self, name: str, role: str = "muted", size: int = 18):
        super().__init__()
        self.name, self.role = name, role
        self.setFixedSize(size, size)

    def paintEvent(self, event) -> None:
        icons.draw(QPainter(self), self.name, 0, 0, self.width(), self.role)


class Banner(QFrame):
    """A warning across the page that stays until it is dealt with."""

    def __init__(self):
        super().__init__()
        self.setObjectName("banner")
        self.text = Label(wrap=True)
        self.text.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self._actions = row(spacing=8)
        self.setLayout(row(IconLabel("warning", "warning"), self.text, self._actions, spacing=12, margins=(14, 9, 9, 9)))
        self.hide()

    def add(self, button: QPushButton) -> QPushButton:
        self._actions.addWidget(button)
        return button

    def show_text(self, text: str) -> None:
        self.text.setText(text)
        self.show()


class _Emblem(QWidget):
    """A large icon in two soft circles."""

    def __init__(self, icon: str):
        super().__init__()
        self._icon = icon
        self.setFixedSize(76, 76)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        for inset, opacity in ((0, 0.07), (10, 0.12)):
            painter.setBrush(theme.colour("accent", opacity))
            painter.drawEllipse(self.rect().adjusted(inset, inset, -inset, -inset))
        icons.draw(painter, self._icon, 25, 25, 26, "accent")


class EmptyState(QWidget):
    """What a page says before it has anything to show."""

    def __init__(self, icon: str, title: str, text: str, *buttons: QPushButton):
        super().__init__()
        self.title = Label(title, 17, SEMIBOLD)
        self.text = Label(text, 13, tone="muted", wrap=True)
        self.text.setAlignment(Qt.AlignHCenter)
        self.text.setFixedWidth(430)
        parts = [row(None, item, None) for item in (_Emblem(icon), self.title, self.text)]
        if buttons:
            parts += [8, row(None, *buttons, None, spacing=10)]
        self.setLayout(column(None, parts[0], 8, *parts[1:], None, spacing=8))


class Meter(QWidget):
    """A thin bar split into coloured parts."""

    def __init__(self, height: int = 6):
        super().__init__()
        self._parts: list[tuple[int, str]] = []
        self.setFixedHeight(height)

    def set_parts(self, *parts: tuple[int, str]) -> None:
        self._parts = [part for part in parts if part[0]]
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        total = sum(amount for amount, _ in self._parts)
        if not total:
            painter.setBrush(theme.colour("raised"))
            painter.drawRoundedRect(self.rect(), self.height() / 2, self.height() / 2)
            return
        gap, x = 2, 0.0
        room = self.width() - gap * (len(self._parts) - 1)
        for amount, role in self._parts:
            width = max(self.height(), room * amount / total)
            painter.setBrush(theme.colour(role))
            painter.drawRoundedRect(QRectF(x, 0, width, self.height()), self.height() / 2, self.height() / 2)
            x += width + gap


# ── Over the window ────────────────────────────────────────────────────────

def _shadow(widget: QWidget) -> None:
    shadow = QGraphicsDropShadowEffect(widget)
    shadow.setBlurRadius(40)
    shadow.setOffset(0, 12)
    shadow.setColor(QColor(0, 0, 0, 130 if theme.current().dark else 60))
    widget.setGraphicsEffect(shadow)


class Sheet(QWidget):
    """A dialog inside the window. ``run()`` waits for it and returns what it was closed with."""

    def __init__(self, window: QWidget, width: int = 460):
        super().__init__(window)
        self.setGeometry(window.rect())
        self._result = None
        self._loop: QEventLoop | None = None
        self.panel = QFrame()
        self.panel.setObjectName("sheet")
        self.panel.setFixedWidth(width)
        self.panel.setAccessibleName("Dialog")
        _shadow(self.panel)
        # Centred by stretches, because an aligned item measures wrapped text at the window's width.
        self.setLayout(column(None, row(None, self.panel, None), None, margins=(24, 24, 24, 24)))
        self.hide()

    def close_with(self, result=None) -> None:
        self._result = result
        if self._loop is not None:
            self._loop.quit()

    def run(self, focus: QWidget | None = None):
        window = self.parentWidget()
        window._carry_on()
        before = QApplication.focusWidget()
        self.setGeometry(window.rect())
        window.installEventFilter(self)
        self.show()
        self.raise_()
        (focus or self.panel).setFocus(Qt.PopupFocusReason)
        self._loop = QEventLoop()
        window.sheets.append(self)
        try:
            self._loop.exec()
        finally:
            window.sheets.remove(self)
            window.removeEventFilter(self)
            self.hide()
            self.deleteLater()
        back = before if before is not None and isValid(before) else window     # the page may have changed since
        back.setFocus(Qt.PopupFocusReason)
        return self._result

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Resize:
            self.setGeometry(watched.rect())
        return False

    def focusNextPrevChild(self, forward: bool) -> bool:
        """Keep Tab inside the dialog."""
        stops = [
            item for item in self.panel.findChildren(QWidget)
            if item.isVisible() and item.isEnabled() and item.focusPolicy() & Qt.TabFocus
        ]
        if stops:
            here = stops.index(self.focusWidget()) if self.focusWidget() in stops else -1 if forward else 0
            stops[(here + (1 if forward else -1)) % len(stops)].setFocus(
                Qt.TabFocusReason if forward else Qt.BacktabFocusReason)
        return True

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self.close_with(None)

    def mousePressEvent(self, event) -> None:
        event.accept()      # the page behind stays out of reach

    def paintEvent(self, event) -> None:
        QPainter(self).fillRect(self.rect(), QColor(3, 8, 15, 165) if theme.current().dark else QColor(21, 38, 58, 95))


class Toast(QFrame):
    """A short message at the foot of the window that leaves by itself."""

    _TONES = {"check": "success", "info": "muted", "warning": "warning"}

    def __init__(self, window: QWidget):
        super().__init__(window)
        self._icon = IconLabel("check", "success")
        self._text = Label()
        self._action = Button(kind="link")
        self._action.clicked.connect(self._act)
        self._run = None
        self.setLayout(row(self._icon, self._text, self._action, spacing=10, margins=(14, 10, 16, 10)))
        self._leave = QTimer(self, singleShot=True, interval=7000)
        self._leave.timeout.connect(self.hide)
        window.installEventFilter(self)
        self.retheme()
        self.hide()

    def say(self, text: str, action: str = "", run=None, *, icon: str = "check") -> None:
        self._icon.name, self._icon.role = icon, self._TONES[icon]
        self._icon.update()
        self._text.setText(self._text.fontMetrics().elidedText(text, Qt.ElideMiddle, 560))      # a file name can be long
        self._action.setText(action)
        self._action.setVisible(bool(action))
        self._run = run
        self.adjustSize()
        self._place()
        self.show()
        self.raise_()
        self._leave.start()

    def clear(self) -> None:
        """Drop actions such as Undo as well as hiding an old session's message."""
        self._leave.stop()
        self.hide()
        self._text.clear()
        self._action.setText("")
        self._run = None

    def _act(self) -> None:
        self.hide()
        if self._run:
            self._run()

    def _place(self) -> None:
        window = self.parentWidget()
        self.move((window.width() - self.width()) // 2, window.height() - self.height() - 26)

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Resize and self.isVisible():
            self._place()
        return False

    def retheme(self) -> None:
        colours = theme.current()
        self.setStyleSheet(f"Toast {{ background: {colours.raised}; border: 1px solid {colours.border}; border-radius: 10px; }}")
        _shadow(self)
