"""Line icons on a 24-unit grid, drawn in whichever theme colour is asked for."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from pint_live.ui import theme

_PATHS = {
    "switches": "M4.5 4H19.5Q21 4 21 5.5V8.5Q21 10 19.5 10H4.5Q3 10 3 8.5V5.5Q3 4 4.5 4Z "
                "M4.5 14H19.5Q21 14 21 15.5V18.5Q21 20 19.5 20H4.5Q3 20 3 18.5V15.5Q3 14 4.5 14Z "
                "M7 7H7.01 M11 7H11.01 M7 17H7.01 M11 17H11.01",
    "results": "M5 4H19Q21 4 21 6V18Q21 20 19 20H5Q3 20 3 18V6Q3 4 5 4Z M3 9.5H21 M3 15H21 M9 9.5V20",
    "map": "M8 3H16V9H8Z M3 15H10V21H3Z M14 15H21V21H14Z M12 9V12 M6.5 15V12H17.5V15",
    "compare": "M4 8H19L15 4 M20 16H5L9 20",
    "settings": "M4 7H13 M19 7H20 M16 7m-3 0a3 3 0 1 0 6 0a3 3 0 1 0-6 0 "
                "M4 17H5 M11 17H20 M8 17m-3 0a3 3 0 1 0 6 0a3 3 0 1 0-6 0",
    "play": "M8 5.5V18.5L19 12Z",
    "stop": "M7.5 6H16.5Q18 6 18 7.5V16.5Q18 18 16.5 18H7.5Q6 18 6 16.5V7.5Q6 6 7.5 6Z",
    "retry": "M20 11a8 8 0 1 0-2 6 M20.5 5V11H14.5",
    "plus": "M12 5V19 M5 12H19",
    "minus": "M5 12H19",
    "close": "M6 6L18 18 M18 6L6 18",
    "check": "M5 12.5L10 17.5L19.5 7",
    "warning": "M12 4L21.5 20H2.5Z M12 10V14.5 M12 17.4V17.41",
    "error": "M12 12m-9 0a9 9 0 1 0 18 0a9 9 0 1 0-18 0 M12 7.5V13 M12 16.4V16.41",
    "info": "M12 12m-9 0a9 9 0 1 0 18 0a9 9 0 1 0-18 0 M12 11.5V16.5 M12 7.8V7.81",
    "search": "M10.5 10.5m-6.5 0a6.5 6.5 0 1 0 13 0a6.5 6.5 0 1 0-13 0 M15.3 15.3L20.5 20.5",
    "eye": "M2.5 12Q7 5 12 5T21.5 12Q17 19 12 19T2.5 12Z M12 12m-3 0a3 3 0 1 0 6 0a3 3 0 1 0-6 0",
    "eye_off": "M4 4L20 20 M9.5 5.4Q10.7 5 12 5Q17 5 21.5 12Q20.2 14 18.6 15.5 "
               "M6 7.3Q4 9 2.5 12Q7 19 12 19Q14.4 19 16.6 17.6 M10 10a3 3 0 0 0 4 4",
    "edit": "M4 20L5 15.5L16 4.5Q17.5 3 19 4.5L19.5 5Q21 6.5 19.5 8L8.5 19Z M14 6.5L17.5 10",
    "trash": "M4 6.5H20 M9 6.5V4H15V6.5 M6 6.5L7 20H17L18 6.5 M10 10.5V16 M14 10.5V16",
    "key": "M8 15m-4.5 0a4.5 4.5 0 1 0 9 0a4.5 4.5 0 1 0-9 0 M11.3 11.7L19.5 3.5 M16 7L19 10",
    "open": "M3 18V6Q3 4.5 4.5 4.5H9L11.5 7H18Q19.5 7 19.5 8.5V10 M3 18L6 10H21.5L18.8 18.4Q18.4 19.5 17.2 19.5H4.4Q3 19.5 3 18Z",
    "save": "M5 3.5H16L20.5 8V19Q20.5 20.5 19 20.5H5Q3.5 20.5 3.5 19V5Q3.5 3.5 5 3.5Z M7.5 3.5V8.5H14.5V3.5 M7 20.5V13.5H17V20.5",
    "export": "M12 15V3.5 M7.5 8L12 3.5L16.5 8 M4 14V19Q4 20.5 5.5 20.5H18.5Q20 20.5 20 19V14",
    "download": "M12 3.5V15 M7.5 10.5L12 15L16.5 10.5 M4 14V19Q4 20.5 5.5 20.5H18.5Q20 20.5 20 19V14",
    "addresses": "M5 3.5H18Q19.5 3.5 19.5 5V19Q19.5 20.5 18 20.5H5Z M5 3.5V20.5 M2.5 8H5 M2.5 12H5 M2.5 16H5 "
                 "M12.2 10m-2 0a2 2 0 1 0 4 0a2 2 0 1 0-4 0 M8.7 16Q9 13.8 12.2 13.8T15.7 16",
    "right": "M9 5.5L15.5 12L9 18.5",
    "down": "M5.5 9L12 15.5L18.5 9",
    "arrow": "M4 12H20 M14 6L20 12L14 18",
    "expand": "M7 9.5L12 4.5L17 9.5 M7 14.5L12 19.5L17 14.5",
    "collapse": "M7 4.5L12 9.5L17 4.5 M7 19.5L12 14.5L17 19.5",
    "copy": "M9 8.5H18.5Q20 8.5 20 10V19Q20 20.5 18.5 20.5H9.5Q8 20.5 8 19V9.5 M5 15.5Q4 15.5 4 14V5Q4 3.5 5.5 3.5H14Q15.5 3.5 15.5 5",
    "link": "M13.5 5H19V10.5 M19 5L10.5 13.5 M17 13.5V18Q17 19.5 15.5 19.5H6Q4.5 19.5 4.5 18V8.5Q4.5 7 6 7H10.5",
    "folder": "M3 6Q3 4.5 4.5 4.5H9L11.5 7H19.5Q21 7 21 8.5V18Q21 19.5 19.5 19.5H4.5Q3 19.5 3 18Z",
    "moon": "M20 14.5A8.5 8.5 0 1 1 9.5 4A7 7 0 0 0 20 14.5Z",
    "sun": "M12 12m-4 0a4 4 0 1 0 8 0a4 4 0 1 0-8 0 M12 2.5V4.5 M12 19.5V21.5 M2.5 12H4.5 M19.5 12H21.5 "
           "M5.3 5.3L6.7 6.7 M17.3 17.3L18.7 18.7 M5.3 18.7L6.7 17.3 M17.3 6.7L18.7 5.3",
    "display": "M4.5 4.5H19.5Q21 4.5 21 6V14.5Q21 16 19.5 16H4.5Q3 16 3 14.5V6Q3 4.5 4.5 4.5Z M12 16V20 M8 20H16",
}
_FILLED = {"play", "stop"}
_SCALES = (1, 1.25, 1.5, 2, 3)      # displays seen in practice, so none has to resample


@lru_cache(maxsize=256)
def _renderer(name: str, colour: str) -> QSvgRenderer:
    fill = colour if name in _FILLED else "none"
    return QSvgRenderer(QByteArray(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{_PATHS[name]}" '
        f'fill="{fill}" stroke="{colour}" stroke-width="1.7" stroke-linecap="round" '
        f'stroke-linejoin="round"/></svg>'.encode()
    ))


def draw(painter: QPainter, name: str, x: float, y: float, size: float, role: str) -> None:
    """Draw an icon straight onto a widget."""
    _renderer(name, theme.colour(role).name()).render(painter, QRectF(x, y, size, size))


def pixmap(name: str, role: str, size: int, scale: float = 2, gap: int = 0) -> QPixmap:
    image = QPixmap(QSize(round((size + gap) * scale), round(size * scale)))
    image.fill(Qt.transparent)
    painter = QPainter(image)
    draw(painter, name, 0, 0, image.height(), role)
    painter.end()
    image.setDevicePixelRatio(scale)
    return image


def icon(name: str, role: str = "muted", size: int = 18, *, checked: str = "", gap: int = 0) -> QIcon:
    """``checked`` is the colour while its button is checked. ``gap`` is clear space before the button's text."""
    result = QIcon()
    for scale in _SCALES:
        result.addPixmap(pixmap(name, role, size, scale, gap))
        if checked:
            result.addPixmap(pixmap(name, checked, size, scale, gap), QIcon.Normal, QIcon.On)
        result.addPixmap(pixmap(name, "faint", size, scale, gap), QIcon.Disabled)
    return result
