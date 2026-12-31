"""A read-only Qt scene. All selections are shared with the keyboard list."""

from __future__ import annotations

from collections import defaultdict, deque
from math import ceil, sqrt

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QFontMetrics, QPainter, QPainterPath, QPainterPathStroker, QPen
from PySide6.QtWidgets import (
    QApplication, QFrame, QGraphicsItem, QGraphicsPathItem, QGraphicsScene, QGraphicsView,
)

from pint_live.switch_map import Link, SwitchMap
from pint_live.ui import icons, theme
from pint_live.ui.widgets import SEMIBOLD, tip

_WIDTH, _HEIGHT = 206, 76


def _positions(graph: SwitchMap):
    """Put well-connected switches first. Keep isolated rows, including failed polls."""
    peers = defaultdict(set)
    for link in graph.links:
        if link.drawable:
            peers[link.source].add(link.target)
            peers[link.target].add(link.source)
    order = {node: i for i, node in enumerate(graph.switches)}
    levels = defaultdict(list)
    seen = set()
    for root in sorted(graph.switches, key=lambda s: -len(peers[s])):
        if root in seen or not peers[root]:
            continue
        seen.add(root)
        queue = deque([(root, 0)])
        while queue:
            node, depth = queue.popleft()
            levels[depth].append(node)
            for peer in sorted(peers[node], key=order.get):
                if peer not in seen:
                    seen.add(peer)
                    queue.append((peer, depth + 1))
    levels[len(levels)] = [node for node in graph.switches if node not in seen]
    across = max(2, ceil(sqrt(len(order)) * 1.4))
    positions = {}
    y = 0
    for level, nodes in levels.items():
        # Only wrap isolated rows. The next tier's lines would run through
        # the previous row of switches if connected siblings wrapped.
        width = max(across, len(nodes)) if level < len(levels) - 1 else across
        for offset in range(0, len(nodes), width):
            group = nodes[offset:offset + width]
            for index, node in enumerate(group):
                positions[node] = QPointF((index - (len(group) - 1) / 2) * 310, y)
            y += 224 if level < len(levels) - 2 else 158
    return positions


class _Node(QGraphicsItem):
    def __init__(self, node):
        super().__init__()
        self.choice = node
        self.selected = False
        self.setZValue(3)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tip(node.title))

    def boundingRect(self):
        return QRectF(-_WIDTH / 2, -_HEIGHT / 2, _WIDTH, _HEIGHT).adjusted(-2, -2, 2, 2)

    def paint(self, painter, option, widget=None):
        node = self.choice
        rect = self.boundingRect().adjusted(2, 2, -2, -2)
        tone = "warning" if node.unknown else "accent"
        painter.setPen(QPen(theme.colour(tone if self.selected or node.unknown else "scroll"), 2 if self.selected else 1.2))
        painter.setBrush(theme.colour("selection" if self.selected else "panel"))
        painter.drawRoundedRect(rect, 12, 12)
        painter.setPen(Qt.NoPen)
        painter.setBrush(theme.colour(tone, 0.12))
        painter.drawRoundedRect(QRectF(-89, -18, 36, 36), 9, 9)
        icons.draw(painter, "info" if node.unknown else "switches", -82, -11, 22, tone)
        subtitle = "Unknown · not read" if node.unknown else node.record.host
        if not node.unknown and node.short == subtitle:
            subtitle = node.record.model or "Polled switch"
        for text, y, font, role in (
            (node.short, -22, theme.font(15, SEMIBOLD), "text"),
            (subtitle, 1, theme.font(13), "warning" if node.unknown else "muted"),
        ):
            painter.setFont(font)
            painter.setPen(theme.colour(role))
            painter.drawText(QRectF(-42, y, 136, 22), Qt.AlignVCenter | Qt.AlignLeft,
                             QFontMetrics(font).elidedText(text, Qt.ElideRight, 136))


class _Line(QGraphicsPathItem):
    def __init__(self, link, start, finish, index, total):
        super().__init__()
        self.choice = link
        self.setToolTip(tip(f"{link.caption}\n{link.status} · {link.protocols}"))
        self.setCursor(Qt.PointingHandCursor)
        # Route each parallel link separately, even when reported in reverse.
        if (start.y(), start.x()) > (finish.y(), finish.x()):
            start, finish = finish, start
            near, far = link.remote, link.local
        else:
            near, far = link.local, link.remote
        shift = (index - (total - 1) / 2) * min(68, 150 / total)
        if start.y() == finish.y():
            bend = QPointF(0, -98 - index * 40)
            path = QPainterPath(start)
            path.cubicTo(start + bend, finish + bend, finish)
        else:
            dx = max(-55, min(55, (finish.x() - start.x()) / 4))
            a = start + QPointF(dx + shift / 2, _HEIGHT / 2)
            b = finish + QPointF(-dx + shift / 2, -_HEIGHT / 2)
            dy = (b.y() - a.y()) / 2
            path = QPainterPath(a)
            path.cubicTo(a + QPointF(shift, dy), b + QPointF(shift, -dy), b)
        self.setPath(path)
        self.label = f"{near.port if near else '?'}  ·  {far.port if far else '?'}"
        self.centre = path.pointAtPercent(0.5 if total == 1 or start.y() == finish.y()
                                          else 0.23 + 0.54 * index / (total - 1))
        self.box = QRectF(self.centre.x() - 78, self.centre.y() - 14, 156, 28)
        self.highlight(False)

    def highlight(self, selected):
        self.selected = selected
        self.setZValue(1 if selected else 0)
        self.tone = "accent" if self.choice.status == "Reciprocal" else "warning"
        pen = QPen(theme.colour(self.tone, 1 if selected else 0.72), 3.5 if selected else 2)
        if self.tone == "warning":
            pen.setStyle(Qt.DashLine)
        self.setPen(pen)

    def boundingRect(self):
        return self.path().boundingRect().adjusted(-8, -8, 8, 8).united(self.box)

    def shape(self):
        stroke = QPainterPathStroker()
        stroke.setWidth(14)
        path = stroke.createStroke(self.path())
        path.addRect(self.box)
        path.setFillRule(Qt.WindingFill)
        return path

    def paint(self, painter, option, widget=None):
        super().paint(painter, option, widget)
        font = theme.font(12, SEMIBOLD)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        text = metrics.elidedText(self.label, Qt.ElideMiddle, 134)
        box = QRectF(0, 0, metrics.horizontalAdvance(text) + 20, 26)
        box.moveCenter(self.centre)
        painter.setBrush(theme.colour("panel"))
        painter.setPen(QPen(theme.colour(self.tone if self.selected else "border"), 1.5))
        painter.drawRoundedRect(box, 7, 7)
        painter.setPen(theme.colour(self.tone))
        painter.drawText(box, Qt.AlignCenter, text)


class MapCanvas(QGraphicsView):
    picked = Signal(object)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setFrameShape(QFrame.NoFrame)
        self.setAccessibleName("Switch map. Drag to pan or scroll to zoom.")
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setFocusPolicy(Qt.NoFocus)
        self._items = {}
        self._fitted = True
        self._bounds = QRectF(0, 0, 1, 1)
        self._press = None
        self.retheme()

    def retheme(self):
        self.setBackgroundBrush(theme.colour("field"))
        for item in self._items.values():
            if isinstance(item, _Line):
                item.highlight(item.selected)
        self.viewport().update()

    def set_graph(self, graph):
        self._items.clear()
        self.scene().clear()
        positions = _positions(graph)
        for node, point in positions.items():
            item = _Node(node)
            item.setPos(point)
            self._items[node] = item
        groups = defaultdict(list)
        for link in graph.links:
            if link.drawable:
                groups[frozenset((link.source, link.target))].append(link)
        for links in groups.values():
            for index, link in enumerate(links):
                self._items[link] = _Line(link, positions[link.source], positions[link.target], index, len(links))
        for item in self._items.values():
            self.scene().addItem(item)
        self._bounds = self.scene().itemsBoundingRect().adjusted(-26, -28, 26, 28)
        # Leave room for dragging even when all the switches fit on screen.
        pad = max(1600, self._bounds.width(), self._bounds.height())
        self.scene().setSceneRect(self._bounds.adjusted(-pad, -pad, pad, pad))
        self.fit()

    def select(self, choice):
        for obj, item in self._items.items():
            if isinstance(item, _Node):
                item.selected = obj is choice or isinstance(choice, Link) and obj in (choice.source, choice.target)
                item.update()
            elif item.selected != (obj is choice):
                item.highlight(obj is choice)
        item = self._items.get(choice)
        if not item and isinstance(choice, Link):
            item = self._items.get(choice.source)
        if item and not self._fitted:
            self.centerOn(item)

    def fit(self):
        self._fitted = True
        rect = self._bounds
        self.resetTransform()
        factor = min(1.35, (self.width() - 8) / rect.width(), (self.height() - 8) / rect.height())
        if factor > 0:
            self.scale(factor, factor)
        self.centerOn(rect.center())

    def zoom(self, factor):
        self._fitted = False
        current = self.transform().m11()
        target = max(min(0.1, current), min(4, current * factor))
        self.scale(target / current, target / current)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._fitted:
            self.fit()

    def wheelEvent(self, event):
        # One notch of a wheel is 120. A trackpad sends many small steps instead.
        delta = event.angleDelta().y() or event.pixelDelta().y()
        if delta:
            self.zoom(1.2 ** (delta / 120))
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._press = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.button() == Qt.LeftButton and self._press is not None:
            if (event.position().toPoint() - self._press).manhattanLength() < QApplication.startDragDistance():
                item = self.itemAt(event.position().toPoint())
                if item:
                    self.picked.emit(item.choice)
            else:
                self._fitted = False
            self._press = None
