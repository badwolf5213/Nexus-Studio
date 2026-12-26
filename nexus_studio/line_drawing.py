# SPDX-License-Identifier: GPL-2.0-or-later
"""Draw a line point by point, the way 3ds Max does it.

A click places a corner, press and drag bends the line with handles. Clicking the first point
closes the line; a right click, a double-click or Done ends it. The scene changes once, as one
undo step, when the line is finished.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPen

from .splines import controls, curve, record
from .viewport_render import drawing_point, project_world_point

_START = 4.0  # pixels of travel before a drag counts
_CLOSE = 10.0  # pixels around the first point that close the line
_COLOR, _GRIP = QColor("#ffe14d"), QColor("#ffb347")


def _apart(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


class LinePen:
    """The unfinished line. Spots lie on the drawing plane, along its right and up directions."""

    def __init__(self, drawing):
        self.drawing = drawing
        self.window = drawing.window
        self.reset()

    def reset(self):
        self.points = []  # [spot, handle or None]
        self.frame = None
        self.cursor = None
        self.held = None  # "point" while a new point is dragged, "close" on the first point
        self._press = QPointF()
        self.kind = "line"  # what is being drawn; Done ends the drawing before the line is made

    # -- what the user can do ------------------------------------------------

    def can_close(self) -> bool:
        return len(self.points) >= 3

    def undo_point(self):
        if self.points:
            self.points.pop()
            self.held = None
        if not self.points:
            self.reset()
        self._tell()

    def end(self) -> bool:
        """Keep the open line. False when there is not enough of it yet."""
        if len(self.points) < 2:
            self.reset()
            self._tell()
            return False
        return self.finish(False)

    def finish(self, closed: bool) -> bool:
        points, frame = self.points, self.frame
        if closed and not self.can_close():
            return False
        middle = [(min(p[0][i] for p in points) + max(p[0][i] for p in points)) / 2 for i in range(2)]
        kind = self.kind
        plain = "corner" if kind != "line" else self.window.line_click_type.currentData()
        described = []
        for (x, y), handle in points:
            x, y = x - middle[0], y - middle[1]
            dx, dy = handle or (0.0, 0.0)
            described.append(((x, y, 0.0), "bezier" if handle else plain,
                              (x - dx, y - dy, 0.0), (x + dx, y + dy, 0.0)))
        right, up, _normal, turn = frame
        name, generated = self.window._new_shape_name(kind)
        result = self.window._run("create_spline", {
            "name": name, "points": described, "closed": closed, "rotation_degrees": turn,
            **self._made(),
            "position": tuple(right[i] * middle[0] + up[i] * middle[1] for i in range(3))})
        if result is None:
            return False
        if generated:
            self.window._advance_shape_name(kind)
        self.reset()
        self._tell()
        self.drawing.placed()
        return True

    def _made(self) -> dict:
        """What the line becomes when it is finished."""
        return {"wall": {"wall": self.window.wall_box.settings()},
                "railing": {"railing": self.window.stair_box.settings()}}.get(self.kind, {})

    # -- mouse ---------------------------------------------------------------

    def press(self, canvas, point: QPointF, *, square=False, straight=False):
        from .shape_drawing import drawing_frame
        if self.frame is None:
            self.frame, self.kind = drawing_frame(canvas.state), self.drawing.kind
            if self.drawing.kind != "line" and abs(self.frame[2][2]) < 0.5:
                self.frame = None
                self.window.statusBar().showMessage(f"Draw {self.drawing.kind}s in the Perspective or Top view.", 6000)
                return
        if self.can_close() and self._near_first(canvas, point):
            self.held = "close"
            self._show()
            return
        spot = self._spot(canvas, point, square, straight)
        if spot is None:
            if not self.points:
                self.frame = None
                text = "Start on the floor grid, below the horizon."
            else:
                text = "Go on in the view where you started this line."
            self.window.statusBar().showMessage(text, 5000)
            return
        if self.points:
            last = self._screen(canvas, self.points[-1][0])
            if last and _apart(last, (point.x(), point.y())) < _START:  # the second half of a double-click
                if len(self.points) >= 2:
                    self.finish(False)
                return
            if _apart(spot, self.points[-1][0]) <= 1e-9:  # snapped to the same spot
                return
        self.points.append([spot, None])
        self.held, self._press, self.cursor = "point", point, spot
        self._tell()

    def move(self, canvas, point: QPointF, *, square=False, straight=False):
        if self.held == "close":
            return
        if self.held == "point":
            travel = point - self._press
            if self.points[-1][1] is None and math.hypot(travel.x(), travel.y()) < _START:
                return
            here = self._plane(canvas, point)
            if here is None:
                return
            start = self.points[-1][0]
            if straight or square or self.window.angle_snap.isChecked():
                here = self._turned(start, here, straight)
            if _apart(here, start) > 1e-9:
                self.points[-1][1] = (here[0] - start[0], here[1] - start[1])
        else:
            self.cursor = self._spot(canvas, point, square, straight)
            if self.can_close() and self._near_first(canvas, point):
                self.cursor = "close"
        self._show()

    def release(self, canvas, point: QPointF, *, square=False, straight=False):
        if self.held == "point":
            self.move(canvas, point, square=square, straight=straight)
        held, self.held = self.held, None
        if held == "close":
            self.finish(True)
        self._show()

    def _plane(self, canvas, point):
        from .shape_drawing import _size
        right, up, normal, _turn = self.frame
        world = drawing_point(canvas.state, *_size(canvas), point.x(), point.y(), normal)
        return world and self._flat(world)

    def _flat(self, world):
        return tuple(sum(world[i] * axis[i] for i in range(3)) for axis in self.frame[:2])

    def _spot(self, canvas, point, square, straight):
        from .shape_drawing import drawing_frame
        snapping, target = self.window.snapping, None
        if snapping.is_on():
            target = snapping.target(canvas, point)
        starting = self.frame is None
        if starting:  # only showing where the line would start
            self.frame = drawing_frame(canvas.state)
        try:
            spot = self._flat(target.point) if target else self._plane(canvas, point)
        finally:
            if starting:
                self.frame = None
        if spot is None:
            return None
        if snapping.is_on() and target is None:
            spot = tuple(snapping.step(value) for value in spot)
        if self.points and (straight or square or self.window.angle_snap.isChecked()):
            spot = self._turned(self.points[-1][0], spot, straight)
        return spot

    def _turned(self, start, spot, straight):
        """Keep the direction on even steps: quarter turns with Shift, else the Angle Snap step."""
        step = math.radians(90.0 if straight else self.window.angle_step.value())
        dx, dy = spot[0] - start[0], spot[1] - start[1]
        angle = round(math.atan2(dy, dx) / step) * step
        x, y = math.cos(angle), math.sin(angle)
        length = dx * x + dy * y
        return start[0] + length * x, start[1] + length * y

    # -- on screen -----------------------------------------------------------

    def _world(self, spot):
        right, up = self.frame[:2]
        return tuple(right[i] * spot[0] + up[i] * spot[1] for i in range(3))

    def _screen(self, canvas, spot, level: float = 0.0):
        from .shape_drawing import _size
        place = tuple(value + level * way for value, way in zip(self._world(spot), self.frame[2]))
        found = project_world_point(canvas.state, *_size(canvas), place)
        return found[0] if found else None

    def _near_first(self, canvas, point) -> bool:
        first = self._screen(canvas, self.points[0][0])
        return first is not None and _apart(first, (point.x(), point.y())) <= _CLOSE

    def _show(self):
        self.drawing._show()

    def _tell(self):
        self.window._refresh_tool_row()
        if self.drawing.penned:
            self.window.statusBar().showMessage(self.hint())
        self._show()

    def hint(self) -> str:
        if not self.points:
            return {"wall": "Wall: click to place the first corner", "railing": "Railing: click to place its start"}.get(
                self.drawing.kind, "Line: click to place the first point")
        if len(self.points) < 2:
            return "Click for a corner, or press and drag for a curve"
        end = "right-click or Done to finish"
        return f"Click the first point to close, {end}" if self.can_close() else f"Click for more points, {end}"

    def readout(self) -> str:
        if self.cursor == "close" or self.held == "close":
            return {"wall": "Click to close the room", "railing": "Click to close the railing"}.get(
                self.drawing.kind, "Click to close the line")
        if self.held or not self.points or self.cursor is None:
            return ""
        start = self.points[-1][0]
        factor = self.window._unit_to_meters(self.window.display_unit)
        angle = math.degrees(math.atan2(self.cursor[1] - start[1], self.cursor[0] - start[0])) % 360.0
        return f"Length {_apart(self.cursor, start) / factor:.2f} {self.window.display_unit}   Angle {angle:.1f}\u00b0"

    def draw(self, painter, canvas):
        if not self.points:
            return
        kind = self.drawing.kind
        plain = "corner" if kind != "line" else self.window.line_click_type.currentData()
        closing = "close" in (self.cursor, self.held)
        shown = list(self.points)
        if not self.held and not closing and self.cursor is not None:
            shown.append([self.cursor, None])
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if len(shown) > 1:
            rows, types = [], []
            for (x, y), handle in shown:
                dx, dy = handle or (0.0, 0.0)
                rows += [(x, y, 0.0), (x - dx, y - dy, 0.0), (x + dx, y + dy, 0.0)]
                types.append("bezier" if handle else plain)
            line = curve(controls(rows), record(types, closing, 10))
            spots = [self._screen(canvas, spot[:2]) for spot in line.points.tolist()]
            painter.setPen(QPen(_COLOR, 2.0))
            for first, second in zip(spots, spots[1:]):
                if first and second:
                    painter.drawLine(QPointF(*first), QPointF(*second))
            if kind == "railing":
                from .stair_tools import draw_railing
                draw_railing(painter, lambda spot, level: self._screen(canvas, spot, level), line.points, closing,
                             self.window.stair_box.height_in_meters(), 1.0 if self.frame[2][2] > 0.0 else -1.0)
            elif kind == "wall":
                from .wall_tools import draw_wall
                draw_wall(painter, lambda spot, level: self._screen(canvas, spot, level), line.points, closing,
                          self.window.wall_box.settings(), 1.0 if self.frame[2][2] > 0.0 else -1.0)
        for index, (spot, _handle) in enumerate(self.points):
            place = self._screen(canvas, spot)
            if place is None:
                continue
            size = 6 if index == 0 and closing else 4
            painter.setPen(QPen(QColor("#101820"), 1.4))
            painter.setBrush(_GRIP if index == 0 else _COLOR)
            painter.drawRect(QRectF(place[0] - size, place[1] - size, 2 * size, 2 * size))
        spot, handle = self.points[-1]
        if handle and self.held:
            ends = [self._screen(canvas, (spot[0] + way * handle[0], spot[1] + way * handle[1])) for way in (-1, 1)]
            painter.setPen(QPen(_GRIP, 1.4))
            if all(ends):
                painter.drawLine(QPointF(*ends[0]), QPointF(*ends[1]))
                painter.setBrush(_GRIP)
                for end in ends:
                    painter.drawEllipse(QPointF(*end), 4, 4)
