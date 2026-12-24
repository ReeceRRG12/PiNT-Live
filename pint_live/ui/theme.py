"""Colours, fonts and the style sheet. Anything painted by hand reads ``current()``."""

from __future__ import annotations

import sys
from dataclasses import asdict, dataclass
from functools import lru_cache
from string import Template

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication

MIDNIGHT, DAYLIGHT, SYSTEM = "midnight", "daylight", "system"
PAGE = (26, 24, 26, 24)     # space around each page


@dataclass(frozen=True)
class Theme:
    dark: bool
    window: str
    sidebar: str
    panel: str
    field: str          # text boxes, a step below the panel they sit on
    raised: str
    hover: str
    border: str
    line: str           # fainter than a border, between table rows
    text: str
    muted: str
    faint: str
    accent: str
    accent_hover: str
    on_accent: str
    selection: str
    scroll: str
    success: str
    warning: str
    danger: str
    notice: str         # behind a warning that crosses the page
    notice_border: str


THEMES = {
    MIDNIGHT: Theme(
        dark=True, window="#0E1621", sidebar="#101B29", panel="#152233", field="#0F1926",
        raised="#1D2D41", hover="#1A2A3D", border="#2A3C51", line="#1E2D40",
        text="#F1F5FB", muted="#A3B4C9", faint="#8195AE",
        accent="#58DCCA", accent_hover="#7AE6D8", on_accent="#062A2A", selection="#194044",
        scroll="#49607A", success="#5BD6A2", warning="#F3C06B", danger="#FF989F",
        notice="#2A2519", notice_border="#65522B",
    ),
    DAYLIGHT: Theme(
        dark=False, window="#F3F6FA", sidebar="#E9EFF6", panel="#FFFFFF", field="#F7F9FC",
        raised="#E7EEF6", hover="#F1F5FA", border="#CCD7E4", line="#E6ECF3",
        text="#15263A", muted="#51647B", faint="#62758C",
        accent="#0A7D74", accent_hover="#086A62", on_accent="#FFFFFF", selection="#D3ECE9",
        scroll="#96AAC3", success="#0E7A4F", warning="#8A5A00", danger="#B02D42",
        notice="#FFF7E5", notice_border="#EBCF97",
    ),
}

_theme = THEMES[MIDNIGHT]
_choice = MIDNIGHT


def current() -> Theme:
    return _theme


def colour(name: str, opacity: float = 1.0) -> QColor:
    """A theme colour by name, or any other colour as it is."""
    value = QColor(getattr(_theme, name, name))
    value.setAlphaF(opacity)
    return value


@lru_cache(maxsize=64)
def font(size: int = 13, weight: int = QFont.Weight.Normal, mono: bool = False) -> QFont:
    """A system font in logical pixels. Fixed width is for MAC addresses and file names."""
    result = QFontDatabase.systemFont(QFontDatabase.FixedFont) if mono else QFont(QApplication.font())
    if mono and sys.platform == "win32":        # which still answers Courier New
        result.setFamilies(["Cascadia Mono", "Consolas"])
    result.setPixelSize(size)
    result.setWeight(QFont.Weight(weight))
    return result


def apply(choice: str) -> None:
    """Restyle the app. File dialogs and title bars drawn by the system follow it."""
    global _theme, _choice
    _choice = choice
    app = QApplication.instance()
    hints = app.styleHints()
    if choice == SYSTEM:
        hints.unsetColorScheme()
        choice = DAYLIGHT if hints.colorScheme() == Qt.ColorScheme.Light else MIDNIGHT
    else:
        hints.setColorScheme(Qt.ColorScheme.Dark if choice == MIDNIGHT else Qt.ColorScheme.Light)
    _theme = THEMES[choice]

    palette = QPalette()
    for role, name in {
        QPalette.Window: "window", QPalette.Base: "field", QPalette.AlternateBase: "panel",
        QPalette.Button: "raised", QPalette.Text: "text", QPalette.WindowText: "text",
        QPalette.ButtonText: "text", QPalette.PlaceholderText: "faint", QPalette.Link: "accent",
        QPalette.Highlight: "accent", QPalette.HighlightedText: "on_accent",
        QPalette.ToolTipBase: "raised", QPalette.ToolTipText: "text", QPalette.Accent: "accent",
    }.items():
        palette.setColor(role, colour(name))
    app.setPalette(palette)
    app.setStyleSheet(_STYLE.substitute(
        asdict(_theme), danger_soft=_mix("danger", 0.14), accent_soft=_mix("accent", 0.1), accent_line=_mix("accent", 0.4)))
    for widget in app.allWidgets():
        if hasattr(widget, "retheme"):
            widget.retheme()


def _mix(name: str, amount: float) -> str:
    value = colour(name)
    return f"rgba({value.red()}, {value.green()}, {value.blue()}, {amount})"


def _follow_system() -> None:
    dark = QApplication.instance().styleHints().colorScheme() != Qt.ColorScheme.Light
    if _choice == SYSTEM and dark != _theme.dark:
        apply(SYSTEM)


def prepare(app: QApplication) -> None:
    """Settings that do not change with the theme."""
    app.styleHints().colorSchemeChanged.connect(lambda _: _follow_system())
    app.setStyle("Fusion")
    base = app.font()
    if sys.platform == "win32":
        installed = QFontDatabase.families()
        base.setFamily("Segoe UI Variable Text" if "Segoe UI Variable Text" in installed else "Segoe UI")
    base.setPixelSize(13)
    app.setFont(base)


_STYLE = Template("""
* { outline: none; }
QWidget#window, QWidget#page { background: $window; }
QLabel { color: $text; background: transparent; }
QLabel[tone="muted"] { color: $muted; }
QLabel[tone="faint"] { color: $faint; }
QLabel[tone="warning"] { color: $warning; }
QLabel[tone="danger"] { color: $danger; }
QLabel[tone="success"] { color: $success; }
QLabel[tone="accent"] { color: $accent; }

QFrame#card { background: $panel; border: 1px solid $border; border-radius: 12px; }
QFrame#sheet { background: $panel; border: 1px solid $border; border-radius: 16px; }
QFrame#rule { background: $line; border: none; }
QFrame#banner { background: $notice; border: 1px solid $notice_border; border-radius: 10px; }

QPushButton {
    background: $raised; color: $text; border: 1px solid $border; border-radius: 8px;
    padding: 0 14px; min-height: 32px; font-weight: 500;
}
QPushButton:hover { background: $hover; border-color: $scroll; }
QPushButton:pressed { background: $panel; }
QPushButton:focus { border-color: $accent; }
QPushButton:disabled { color: $faint; background: transparent; border-color: $line; }
QPushButton[kind="primary"] { background: $accent; color: $on_accent; border-color: $accent; font-weight: 600; }
QPushButton[kind="primary"]:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton[kind="primary"]:pressed { background: $accent; }
QPushButton[kind="primary"]:focus { border: 2px solid $text; padding: 0 13px; min-height: 30px; }
QPushButton[kind="primary"]:disabled { background: $raised; color: $faint; border-color: $line; }
QPushButton[kind="danger"] { background: $danger_soft; color: $danger; border-color: $danger; }
QPushButton[kind="danger"]:hover { background: $danger; color: $window; }
QPushButton[kind="quiet"] { background: transparent; border-color: transparent; color: $muted; padding: 0 10px; }
QPushButton[kind="quiet"]:hover { background: $raised; color: $text; }
QPushButton[kind="quiet"]:focus { border-color: $accent; }
QPushButton[kind="quiet"]:disabled { color: $faint; }
QPushButton[kind="icon"] { background: transparent; border-color: transparent; padding: 0; min-width: 30px; min-height: 30px; }
QPushButton[kind="icon"]:hover { background: $raised; }
QPushButton[kind="icon"]:focus { border-color: $accent; }
QPushButton[kind="link"] { background: transparent; border: none; color: $accent; padding: 0; min-height: 22px; }
QPushButton[kind="link"]:hover, QPushButton[kind="link"]:focus { color: $accent_hover; text-decoration: underline; }
QPushButton::menu-indicator { image: none; width: 0; }

QLineEdit, QTextBrowser, QPlainTextEdit, Stepper {
    background: $field; color: $text; border: 1px solid $border; border-radius: 8px;
    padding: 0 10px;
    selection-background-color: $accent; selection-color: $on_accent;
}
QLineEdit:hover { border-color: $scroll; }
QLineEdit:focus, QTextBrowser:focus, QPlainTextEdit:focus, Stepper:focus { border-color: $accent; }
QLineEdit:disabled { color: $faint; border-color: $line; }
QLineEdit, Stepper { min-height: 32px; }
QTextBrowser, QPlainTextEdit { padding: 6px 8px; }
Stepper { padding: 0; }

QMenu { background: $raised; color: $text; border: 1px solid $border; padding: 6px; }
QMenu[rounded="true"] { border-radius: 10px; }
QMenu::item { padding: 7px 26px 7px 12px; border-radius: 6px; }
QMenu::item:selected { background: $selection; }
QMenu::item:disabled { color: $faint; }
QMenu::separator { height: 1px; background: $border; margin: 5px 8px; }
QMenu::icon { padding-left: 8px; }

QToolTip { background: $raised; color: $text; border: 1px solid $border; padding: 6px 8px; }

QTableView { background: transparent; border: none; selection-background-color: transparent; }
QAbstractScrollArea::corner { background: transparent; border: none; }
QHeaderView { background: transparent; border: none; }
QHeaderView::section {
    background: transparent; color: $muted; border: none; border-bottom: 1px solid $border;
    padding: 0 6px 0 12px; font-size: 12px; font-weight: 600;
}

QWidget#sidebar { background: $sidebar; border-right: 1px solid $line; }
NavButton {
    background: transparent; border: 1px solid transparent; border-radius: 8px; color: $muted;
    min-height: 34px; padding: 0 10px; text-align: left; font-weight: 500;
}
NavButton:hover { background: $raised; color: $text; }
NavButton:checked { background: $selection; color: $text; font-weight: 600; }
NavButton[kind="update"] { background: $accent_soft; border-color: $accent_line; color: $accent; }
NavButton[kind="update"]:hover { border-color: $accent; }
NavButton:focus { border-color: $accent; }

QScrollArea, QScrollArea > QWidget > QWidget#scroll { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 12px; margin: 2px; }
QScrollBar:horizontal { background: transparent; height: 12px; margin: 2px; }
QScrollBar::handle { background: $scroll; border-radius: 4px; }
QScrollBar::handle:vertical { min-height: 36px; }
QScrollBar::handle:horizontal { min-width: 36px; }
QScrollBar::handle:hover { background: $muted; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QProgressBar { background: $raised; border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }
QProgressBar::chunk { background: $accent; border-radius: 3px; }
""")
