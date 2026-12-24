# SPDX-License-Identifier: GPL-2.0-or-later
"""Measure Distance, as in 3ds Max: click two spots and read how far apart they are.

The tapes stay in the views until the tool is switched off, and their ends can be dragged.
They only belong to the window: nothing here changes the scene.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen

from .shape_drawing import _START, _size, drawing_frame
from .snapping import Snap
from .viewport_render import drawing_point, project_world_point

TIP = "Click two spots to see how far apart they are. It sticks to points, edges and surfaces"
_KINDS = {"vertex", "midpoint", "edge", "face"}
_GRAB = 10.0
_MOST = 100
_COLOR, _LIT = QColor("#ffb347"), QColor("#ffe14d")


class MeasureTool:
    """One per window. A tape is a list of two world spots."""

    def __init__(self, window):
        self.window = window
        self.on = False
        self.action = None  # the icon in the top row
        self.tapes: list[list] = []
        self.start = None  # the first spot of the next tape
        self.spot = None  # the Snap under the mouse
        self.held = None
        self._scene = None

    def set_on(self, wanted: bool):
        window = self.window
        if wanted and not self.on:
            window._leave_view_tools()
        changed, self.on = self.on != bool(wanted), bool(wanted)
        if self.action is not None and self.action.isChecked() != self.on:
            self.action.setChecked(self.on)
        if not changed:
            return
        self.tapes, self.start, self.spot, self.held, self._scene = [], None, None, None, window.scene
        window._refresh_tool_row()
        for canvas in window._canvases.values():
            canvas._edit_gizmos.hover = None
            canvas._edit_gizmos._plain_cursor()
            canvas.update()
        window.statusBar().showMessage("Measure: click the first spot" if self.on else "", 8000)

    def clear(self):
        self.tapes, self.start, self.held = [], None, None
        self._show()

    def step_back(self):
        """Escape drops the unfinished tape first, then ends the tool."""
        if self.start is None:
            self.set_on(False)
        else:
            self.start = None
            self._show()

    def refresh(self):
        """Tapes of another project would mean nothing."""
        if self.on and self._scene is not self.window.scene:
            self._scene = self.window.scene
            self.clear()

    def _show(self):
        self.window._refresh_tool_row()
        for canvas in self.window._canvases.values():
            canvas.update()

    # -- mouse ---------------------------------------------------------------

    def _find(self, canvas, point: QPointF) -> Snap | None:
        found = self.window.snapping.everything().find(canvas.state, *_size(canvas), point.x(), point.y(), _KINDS)
        if found is not None:
            return found
        spot = drawing_point(canvas.state, *_size(canvas), point.x(), point.y(), drawing_frame(canvas.state)[2])
        return None if spot is None else Snap("grid", spot)

    def _end_at(self, canvas, point: QPointF):
        """(tape, end) of a grip under the mouse."""
        for number in range(len(self.tapes) - 1, -1, -1):
            for end in (1, 0):
                seen = project_world_point(canvas.state, *_size(canvas), self.tapes[number][end])
                if seen and math.hypot(seen[0][0] - point.x(), seen[0][1] - point.y()) <= _GRAB:
                    return number, end
        return None

    def hover(self, canvas, point: QPointF):
        self.spot = self._find(canvas, point)
        for shown in self.window._canvases.values():
            shown.update()

    def press(self, canvas, point: QPointF):
        self.spot = self._find(canvas, point)
        grip = self._end_at(canvas, point) if self.start is None else None
        if grip is not None:
            self.held = {"canvas": canvas, "press": point, "grip": grip, "moved": False,
                         "before": self.tapes[grip[0]][grip[1]]}
            return
        if self.spot is None:
            self.window.statusBar().showMessage("Click on a model, or on the floor grid below the horizon.", 5000)
            return
        if self.start is None:
            self.start = self.spot.point
            self.held = {"canvas": canvas, "press": point, "grip": None, "moved": False}
            self.window.statusBar().showMessage("Measure: click the second spot", 8000)
        else:
            self._finish()
        self._show()

    def move(self, point: QPointF):
        held = self.held
        if held is None:
            return
        away = point - held["press"]
        held["moved"] = held["moved"] or math.hypot(away.x(), away.y()) >= _START
        self.hover(held["canvas"], point)
        if held["grip"] and held["moved"] and self.spot is not None:
            number, end = held["grip"]
            self.tapes[number][end] = self.spot.point

    def release(self):
        held, self.held = self.held, None
        if held is None:
            return
        if held["grip"] is None:
            if held["moved"] and self.spot is not None:  # press, drag, let go also measures
                self._finish()
        elif held["moved"]:
            self._tell(self.tapes[held["grip"][0]])
        else:  # a plain click there starts a new tape from the same spot
            self.start = held["before"]
            self.window.statusBar().showMessage("Measure: click the second spot", 8000)
        self._show()

    def cancel(self):
        """Put a dragged end back."""
        held, self.held = self.held, None
        if held is not None and held["grip"]:
            self.tapes[held["grip"][0]][held["grip"][1]] = held["before"]
        elif held is not None:
            self.start = None
        self._show()

    def _finish(self):
        if math.dist(self.start, self.spot.point) <= 1e-9:  # the second half of a double-click
            return
        self.tapes = [*self.tapes, [self.start, self.spot.point]][-_MOST:]
        self.start = None
        self._tell(self.tapes[-1])

    # -- what it says --------------------------------------------------------

    def texts(self, tape) -> tuple[str, str]:
        """The distance, and how much of it goes along X, Y and Z."""
        window = self.window
        factor, unit = window._unit_to_meters(window.display_unit), window.display_unit
        parts = [abs(b - a) / factor for a, b in zip(*tape)]
        return (f"{math.dist(*tape) / factor:.3f} {unit}",
                "   ".join(f"{name} {value:.3f}" for name, value in zip("XYZ", parts)))

    def _tell(self, tape):
        whole, parts = self.texts(tape)
        self.window.statusBar().showMessage(f"Distance {whole}      {parts}", 0)

    def draw(self, painter: QPainter, canvas, pill):
        shown = [(tape, True) for tape in self.tapes]
        if self.start is not None and self.spot is not None:
            shown.append(([self.start, self.spot.point], False))
        for tape, done in shown:
            ends = [project_world_point(canvas.state, *_size(canvas), spot) for spot in tape]
            if None in ends:
                continue
            a, b = (QPointF(*end[0]) for end in ends)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for pen in (QPen(QColor("#101820"), 4.5),
                        QPen(_COLOR if done else _LIT, 2.0, Qt.PenStyle.SolidLine if done else Qt.PenStyle.DashLine)):
                painter.setPen(pen)
                painter.drawLine(a, b)
            painter.setPen(QPen(QColor("#101820"), 1.4))
            painter.setBrush(_COLOR)
            for end in (a, b):
                painter.drawEllipse(end, 4.5, 4.5)
            middle, flat = (a + b) / 2.0, abs(a.y() - b.y()) < 0.35 * abs(a.x() - b.x())
            texts = self.texts(tape)
            widths = [QFontMetricsF(painter.font()).horizontalAdvance(text) + 14 for text in texts]
            falling = (b.x() - a.x()) * (b.y() - a.y()) > 0.0  # then the free side is above the line
            corner = (QPointF(middle.x() - widths[0] / 2, middle.y() + 10) if flat else
                      QPointF(middle.x() + 12, middle.y() + (-52 if falling else 6)))
            pill(painter, corner, texts[0])
            if sum(value > 0.0005 for value in (abs(q - p) for p, q in zip(*tape))) > 1:  # slanted
                pill(painter, QPointF(corner.x(), corner.y() + 22), texts[1])
        if self.start is not None:
            seen = project_world_point(canvas.state, *_size(canvas), self.start)
            if seen:
                painter.setPen(QPen(QColor("#101820"), 1.4))
                painter.setBrush(_LIT)
                painter.drawRect(QRectF(seen[0][0] - 4.5, seen[0][1] - 4.5, 9, 9))
        if self.spot is not None and self.spot.kind != "grid":
            marked = self.window.snapping.draw(painter, canvas, self.spot)
            if marked and self.start is None:
                pill(painter, *marked)
