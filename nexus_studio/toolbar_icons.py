# SPDX-License-Identifier: GPL-2.0-or-later
"""Icons for the top row. They are drawn by Nexus, so they stay sharp and follow the dark and light looks."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

from .appearance import style_color

# Every icon is drawn on a square of 24 by 24. The extra sizes are for enlarged Windows displays.
_SIZES = (20, 25, 30, 35, 40, 60)


class _Pen:
    """A few short drawing helpers: line color for shapes, accent color for the part that matters."""

    def __init__(self, painter: QPainter, line: QColor, accent: QColor):
        self.painter, self.line, self.accent = painter, line, accent

    def _use(self, accent: bool, filled: bool, dashed: bool = False):
        color = self.accent if accent else self.line
        pen = QPen(color, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        if dashed:
            pen.setDashPattern([1.2, 1.9])
        self.painter.setPen(pen)
        self.painter.setBrush(color if filled else Qt.BrushStyle.NoBrush)

    def path(self, *points, accent=False, closed=False, filled=False):
        self._use(accent, filled)
        polygon = QPolygonF([QPointF(*point) for point in points])
        (self.painter.drawPolygon if closed or filled else self.painter.drawPolyline)(polygon)

    def box(self, x, y, width, height, accent=False, filled=False, dashed=False):
        self._use(accent, filled, dashed)
        self.painter.drawRect(QRectF(x, y, width, height))

    def oval(self, x, y, rx, ry, accent=False, filled=False):
        self._use(accent, filled)
        self.painter.drawEllipse(QPointF(x, y), rx, ry)

    def arc(self, x, y, rx, ry, start, span, accent=False):
        self._use(accent, False)
        self.painter.drawArc(QRectF(x - rx, y - ry, 2 * rx, 2 * ry), round(start * 16), round(span * 16))

    def corners(self):
        for x, y, dx, dy in ((3, 3, 5, 5), (21, 3, -5, 5), (3, 21, 5, -5), (21, 21, -5, -5)):
            self.path((x + dx, y), (x, y), (x, y + dy))


def _undo(p):
    p.path((8, 4), (3.5, 8.5), (8, 13))
    p.path((4, 8.5), (14, 8.5))
    p.arc(14, 13.75, 5.5, 5.25, 90, -180)
    p.path((14, 19), (8, 19))


def _redo(p):
    p.path((16, 4), (20.5, 8.5), (16, 13))
    p.path((20, 8.5), (10, 8.5))
    p.arc(10, 13.75, 5.5, 5.25, 90, 180)
    p.path((10, 19), (16, 19))


def _select(p):
    p.path((6, 3), (6, 18.5), (10, 14.8), (12.6, 20.5), (15.2, 19.3), (12.6, 13.8), (18, 13.4), closed=True)


def _move(p):
    p.path((12, 4), (12, 20))
    p.path((4, 12), (20, 12))
    for a, b, c in (((12, 1.8), (9.4, 5.2), (14.6, 5.2)), ((12, 22.2), (9.4, 18.8), (14.6, 18.8)),
                    ((1.8, 12), (5.2, 9.4), (5.2, 14.6)), ((22.2, 12), (18.8, 9.4), (18.8, 14.6))):
        p.path(a, b, c, accent=True, filled=True)


def _rotate(p):
    p.arc(12, 12.5, 8, 8, 60, 300)
    p.path((15.2, 1.9), (20.4, 5.2), (15, 8.4), accent=True, filled=True)


def _scale(p):
    p.box(3, 3, 18, 18, dashed=True)
    p.box(3, 13, 8, 8, accent=True, filled=True)
    p.path((13, 11), (18, 6))
    p.path((14, 6), (18, 6), (18, 10))


def _rotate_view(p):
    p.path((12, 6.2), (17, 9), (17, 14.6), (12, 17.4), (7, 14.6), (7, 9), closed=True)
    p.path((7, 9), (12, 11.8), (17, 9))
    p.path((12, 11.8), (12, 17.4))
    p.arc(12, 12, 10.3, 10.3, 115, 130, accent=True)
    p.arc(12, 12, 10.3, 10.3, -65, 130, accent=True)
    p.path((9.6, 0.9), (9.6, 4.6), (6.2, 3.6), accent=True, filled=True)
    p.path((14.4, 23.1), (14.4, 19.4), (17.8, 20.4), accent=True, filled=True)


def _frame_selected(p):
    p.corners()
    p.box(8.5, 8.5, 7, 7, accent=True, filled=True)


def _frame_all(p):
    p.corners()
    p.box(6.8, 6.8, 4.6, 4.6, accent=True, filled=True)
    p.oval(15, 9.2, 2.4, 2.4, accent=True, filled=True)
    p.path((12, 13.2), (8.4, 18), (15.6, 18), accent=True, filled=True)


def _isolate(p):
    p.box(7.5, 7.5, 9, 9, accent=True, filled=True)
    for x, y in ((3.5, 3.5), (20.5, 3.5), (3.5, 20.5), (20.5, 20.5)):
        p.oval(x, y, 0.7, 0.7)


def _knife(p):
    p.path((20.5, 3), (8, 12.2), (11.8, 16), closed=True)
    p.path((8.4, 14.4), (4.5, 18.3), (6, 19.8), (9.9, 15.9), filled=True)
    p.path((12.5, 20.5), (20.5, 20.5), accent=True)


def _loop(p):
    p.path((3.5, 8), (14.5, 8), (14.5, 20), (3.5, 20), closed=True)
    p.path((3.5, 8), (9, 3.5), (20.5, 3.5), (14.5, 8))
    p.path((20.5, 3.5), (20.5, 15), (14.5, 20))
    p.path((3.5, 14), (14.5, 14), (20.5, 9.2), accent=True)


def _measure(p):
    p.path((2.5, 9), (21.5, 9), (21.5, 16.5), (2.5, 16.5), closed=True)
    for x, length in ((6.3, 3.6), (10.1, 2.2), (13.9, 3.6), (17.7, 2.2)):
        p.path((x, 9), (x, 9 + length))
    p.path((3, 4.5), (21, 4.5), accent=True)
    p.path((5.6, 2.2), (2.8, 4.5), (5.6, 6.8), accent=True)
    p.path((18.4, 2.2), (21.2, 4.5), (18.4, 6.8), accent=True)


def _pictures(p):
    p.box(2.5, 4.5, 19, 15)
    p.oval(8, 9.5, 1.7, 1.7, accent=True, filled=True)
    p.path((4.5, 17), (10, 12.5), (13, 15), (17, 10), (19.7, 13), accent=True)


def _display(p):
    outline = QPainterPath(QPointF(2.5, 12))
    outline.quadTo(12, 1.5, 21.5, 12)
    outline.quadTo(12, 22.5, 2.5, 12)
    p._use(False, False)
    p.painter.drawPath(outline)
    p.oval(12, 12, 2.6, 2.6, accent=True, filled=True)


def _light(p):
    p.oval(12, 12, 4, 4, accent=True, filled=True)
    for dx, dy in ((1, 0), (0.707, 0.707), (0, 1), (-0.707, 0.707), (-1, 0), (-0.707, -0.707), (0, -1), (0.707, -0.707)):
        p.path((12 + 7 * dx, 12 + 7 * dy), (12 + 9.6 * dx, 12 + 9.6 * dy))


def _dark(p):
    moon = QPainterPath()
    moon.addEllipse(QPointF(11.5, 12.5), 8.5, 8.5)
    bite = QPainterPath()
    bite.addEllipse(QPointF(16, 8.5), 7.2, 7.2)
    p._use(False, True)
    p.painter.drawPath(moon.subtracted(bite))


def _views(count):
    """The same places the views get in the window: left and right first, then the row below."""
    def draw(p):
        p.box(3, 4, 18, 16)
        if count > 1:
            p.path((12, 4), (12, 12 if count == 3 else 20), accent=True)
        if count > 2:
            p.path((3, 12), (21, 12), accent=True)
    return draw


def _maximize(p):
    p.box(3, 4, 18, 16)
    p.path((13.5, 10.5), (17.5, 7.2), accent=True)
    p.path((13.8, 7.2), (17.5, 7.2), (17.5, 10.6), accent=True)
    p.path((10.5, 13.5), (6.5, 16.8), accent=True)
    p.path((10.2, 16.8), (6.5, 16.8), (6.5, 13.4), accent=True)


# A see-through cube: its front is the lower left square, its back the upper right one.
_SIDES = {"front": ((3, 9), (15, 9), (15, 21), (3, 21)), "back": ((9, 3), (21, 3), (21, 15), (9, 15)),
          "top": ((3, 9), (9, 3), (21, 3), (15, 9)), "bottom": ((3, 21), (9, 15), (21, 15), (15, 21)),
          "left": ((3, 9), (9, 3), (9, 15), (3, 21)), "right": ((15, 9), (21, 3), (21, 15), (15, 21))}


def _side(name):
    """The cube with the side filled in that the view looks at."""
    def draw(p):
        p.path(*_SIDES[name], accent=True, filled=True)
        for side in ("front", "back") if name in ("back", "bottom", "left") else ("front",):
            p.path(*_SIDES[side], closed=True)
        p.path((3, 9), (9, 3), (21, 3), (21, 15), (15, 21))
        p.path((15, 9), (21, 3))
    return draw


def _side_perspective(p):
    """A floor that gets narrower with distance."""
    p.path((8, 6), (16, 6), (22, 19), (2, 19), closed=True)
    p.path((12, 6), (12, 19), accent=True)
    p.path((5.7, 11), (18.3, 11), accent=True)


def _page_create(p):
    p.path((12, 4), (12, 20), accent=True)
    p.path((4, 12), (20, 12), accent=True)
    p.path((6.5, 6.5), (17.5, 17.5))
    p.path((17.5, 6.5), (6.5, 17.5))


def _page_modify(p):
    p.arc(12, 19, 8.5, 14, 0, 180)
    p.path((3.5, 19), (20.5, 19))
    p.arc(12, 19, 4, 14, 0, 180, accent=True)


def _page_uv(p):
    p.box(4, 4, 16, 16)
    p.box(4, 4, 8, 8, accent=True, filled=True)
    p.box(12, 12, 8, 8, accent=True, filled=True)


def _page_hierarchy(p):
    p.box(9, 3.5, 6, 5, accent=True)
    p.path((12, 8.5), (12, 12), (6, 12), (6, 15.5))
    p.path((12, 12), (18, 12), (18, 15.5))
    p.box(3, 15.5, 6, 5)
    p.box(15, 15.5, 6, 5)


def _page_motion(p):
    p.oval(14, 12, 6.5, 6.5)
    p.oval(14, 12, 1.5, 1.5, accent=True, filled=True)
    p.path((2.5, 8), (6, 8), accent=True)
    p.path((1.5, 12), (5, 12), accent=True)
    p.path((2.5, 16), (6, 16), accent=True)


def _page_display(p):
    p.box(3, 4.5, 18, 12)
    p.path((12, 16.5), (12, 20))
    p.path((8, 20), (16, 20))
    p.oval(12, 10.5, 2.5, 2.5, accent=True, filled=True)


def _page_utilities(p):
    p.path((10.5, 10.5), (4.5, 19.5))
    p.path((8, 4), (17, 4), (20.5, 7.5), accent=True)
    p.path((7, 8), (10, 4), (14, 8), (11, 11.5), closed=True)


def _page_avatar(p):
    p.oval(12, 7, 3.6, 3.6, accent=True)
    p.arc(12, 20.5, 7.5, 7.5, 0, 180)
    p.path((4.5, 20.5), (19.5, 20.5))


_DRAWINGS = {
    "page_create": _page_create, "page_modify": _page_modify, "page_uv": _page_uv, "page_hierarchy": _page_hierarchy,
    "page_motion": _page_motion, "page_display": _page_display, "page_utilities": _page_utilities, "page_avatar": _page_avatar,
    "undo": _undo, "redo": _redo, "select": _select, "move": _move, "rotate": _rotate, "scale": _scale,
    "rotate_view": _rotate_view, "frame_selected": _frame_selected, "frame_all": _frame_all, "isolate": _isolate,
    "knife": _knife, "loop": _loop, "measure": _measure, "pictures": _pictures, "display": _display, "light": _light, "dark": _dark,
    "views_1": _views(1), "views_2": _views(2), "views_3": _views(3), "views_4": _views(4),
    "maximize": _maximize, "side_perspective": _side_perspective,
    **{f"side_{name}": _side(name) for name in _SIDES},
}


def toolbar_icon(name: str, light: bool = False) -> QIcon:
    """Draw one icon. A switched-on or dimmed button gets its own version, so it stays easy to see."""
    line, accent, dimmed = (QColor(style_color(color, light)) for color in ("#e4eef3", "#38c5b3", "#5b6f7a"))
    icon = QIcon()
    for mode, state, colors in ((QIcon.Mode.Normal, QIcon.State.Off, (line, accent)),
                                (QIcon.Mode.Normal, QIcon.State.On, (line, line)),
                                (QIcon.Mode.Disabled, QIcon.State.Off, (dimmed, dimmed))):
        for size in _SIZES:
            pixmap = QPixmap(size, size)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.scale(size / 24, size / 24)
            _DRAWINGS[name](_Pen(painter, *colors))
            painter.end()
            icon.addPixmap(pixmap, mode, state)
    return icon
