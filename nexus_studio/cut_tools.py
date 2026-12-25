# SPDX-License-Identifier: GPL-2.0-or-later
"""Clicks for the Cut tool: spots on the model with the line between them. Used by DragTools."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPen

from .cuts import Surface, position, same_place
from .shape_drawing import _size
from .viewport_render import _transform_point, object_world_matrix, pick_scene, project_world_point, screen_matrix

TIP = "Click spots on the model to cut its polygons along a line, across as many as you like"
_LINE, _LIT, _LOOSE = QColor("#ffb347"), QColor("#ffe14d"), QColor("#a9b4bd")
_AROUND = ((0, 0), (-5, 0), (5, 0), (0, -5), (0, 5), (-4, -4), (4, -4), (-4, 4), (4, 4))


class CutTool:
    def __init__(self, window):
        self.window = window
        self.clear()

    def clear(self):
        self.first = None  # the first spot
        self.legs = []  # for every later click, the spots the line runs through to get there
        self.over = None  # (canvas, spot or None, spots on the way, whether the line gets there)
        self._links = None  # (mesh, which polygons touch each edge and point)
        self._owner = None

    # -- what is on the model ----------------------------------------------------

    def _object(self):
        """The model being edited. A line on it is dropped when something else changed it."""
        scene = self.window.scene
        obj = scene.objects.get(scene.component_object_id)
        if obj is None or obj.spline is not None or not self.window.drag_tools.fits("cut"):
            obj = None
        owner = None if obj is None else (obj.id, id(obj.mesh), self.window.engine.generation)
        if owner != self._owner:
            self.clear()
            self._owner = owner
        return obj

    def path(self) -> list:
        return [] if self.first is None else [self.first, *(spot for leg in self.legs for spot in leg)]

    def _surface(self, canvas, obj) -> Surface:
        known = self._links[1] if self._links and self._links[0] is obj.mesh else None
        surface = Surface(obj.mesh, screen_matrix(canvas.state, *_size(canvas), object_world_matrix(
            self.window.scene, obj.id)), known)
        self._links = obj.mesh, surface.links
        return surface

    def _find(self, canvas, obj, point: QPointF):
        """(spot under the mouse, spots the line runs through, whether it gets there)"""
        surface, spot = self._surface(canvas, obj), None
        begin = surface.on_screen(position(obj.mesh, self.first)) if len(self.legs) > 1 else None
        if begin is not None and math.dist(begin, (point.x(), point.y())) <= 10.0:
            spot = self.first  # closes the line
        for dx, dy in _AROUND if spot is None else ():  # a corner at the rim of the model is easy to miss
            hit = pick_scene(self.window.scene, canvas.state, *_size(canvas), point.x() + dx, point.y() + dy, "face",
                             validate_scene=False)
            if hit is not None and hit[0] == obj.id:
                spot = surface.spot_at(hit[1], point.x(), point.y(), 9.0, self.window.snap_toggle.isChecked())
                if spot is not None and (not dx and not dy or spot[0] != "face"):
                    break
                spot = None
        if spot is None or self.first is None:
            return spot, [], spot is not None
        last = self.path()[-1]
        if same_place(obj.mesh, last, spot):
            return last, [], True
        return (spot, *surface.follow(last, spot))

    # -- mouse ---------------------------------------------------------------------

    def hover(self, canvas, point: QPointF):
        obj = self._object()
        try:
            self.over = (canvas, *self._find(canvas, obj, point)) if obj is not None else None
        except (ValueError, KeyError):
            self.over = None
        for other in self.window._canvases.values():
            other.update()

    def press(self, canvas, point: QPointF) -> bool:
        self.hover(canvas, point)
        obj, say = self._object(), self.window.statusBar().showMessage
        spot, way, there = self.over[1:] if self.over else (None, [], False)
        if obj is None or spot is None:
            if self.first is not None:
                say("Click a spot on the model. A right click finishes the cut.", 6000)
                return True
            return False  # a click on another object or beside the model
        if self.first is None:
            self.first = spot
            say("Now click where the cut goes next. A right click finishes it.", 10000)
        elif not way and there:
            self.finish()  # a double click
            return True
        elif not there:
            say("The line leaves the surface on the way there. Click a spot on the edge in between first; "
                "you can turn the view and go on from there.", 9000)
            return True
        else:
            self.legs.append(way)
            if way[-1] == self.first:
                self.finish()
                return True
        self.over = None
        self.window._refresh_tool_row()
        return True

    def undo_point(self) -> bool:
        if self.first is None:
            return False
        if self.legs:
            self.legs.pop()
        else:
            self.first = None
        self.over = None
        self.window._refresh_tool_row()
        return True

    def drop(self) -> bool:
        """Forget the line without cutting."""
        started = self.first is not None
        self.clear()
        if started:
            self.window._refresh_tool_row()
        return started

    def finish(self) -> bool:
        """Cut along the line. The tool stays on for the next one."""
        obj, path = self._object(), self.path()
        if obj is None or not path:
            return False
        if len(path) > 1:
            closed = path[0] == path[-1]
            result = self.window._run("cut_polygons", {
                "object_id": obj.id, "path": [list(spot) for spot in path], "closed": closed})
            if result is None:
                self.undo_point()  # it may work without the last point
                return True
            count = len(result.details["edges"])
            self.window.statusBar().showMessage(f"Made {count} new edge{'' if count == 1 else 's'}. Click to start another cut.", 6000)
        self.clear()
        self.window._refresh_tool_row()
        return True

    # -- drawing -------------------------------------------------------------------

    def draw(self, painter, canvas, pill):
        obj = self._object()
        if obj is None:
            return
        matrix = object_world_matrix(self.window.scene, obj.id)

        def seen(spot):
            found = project_world_point(canvas.state, *_size(canvas), _transform_point(matrix, position(obj.mesh, spot)))
            return QPointF(*found[0]) if found else None

        path = self.path()
        over = self.over if self.over and self.over[0] is canvas and self.over[1] is not None else None
        ahead = over[2] if over and path else []
        whole = [*path, *ahead]
        firm = [number for number, spot in enumerate(whole) if spot[0] != "face"]
        closing = bool(ahead) and ahead[-1] == path[0]
        spots = [seen(spot) for spot in whole]
        for number, (start, end) in enumerate(zip(spots, spots[1:])):
            if start is None or end is None:
                continue
            loose = not closing and (not firm or number < firm[0] or number >= firm[-1])  # these ends are not cut
            color = _LOOSE if loose else _LIT if number >= len(path) - 1 else _LINE
            painter.setPen(QPen(color, 1.6 if loose else 2.6, Qt.PenStyle.DashLine if loose else Qt.PenStyle.SolidLine))
            painter.drawLine(start, end)
        painter.setPen(QPen(QColor("#101820"), 1.2))
        for number, spot in enumerate(spots):
            if spot is not None and whole[number][0] != "face":
                painter.setBrush(_LIT if number >= len(path) else _LINE)
                painter.drawEllipse(spot, 3.6, 3.6)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if path and spots[0] is not None:
            painter.setPen(QPen(_LINE, 2.0))
            painter.drawEllipse(spots[0], 8, 8)
        if over is None:
            return
        end = seen(over[1])
        if end is None:
            return
        if path and not over[3]:
            if spots[-1] is not None:
                painter.setPen(QPen(_LOOSE, 1.4, Qt.PenStyle.DotLine))
                painter.drawLine(spots[-1], end)
        painter.setPen(QPen(_LIT, 2.0))
        painter.drawEllipse(end, 6, 6)
        kind = over[1][0]
        pill(painter, QPointF(end.x() + 14, end.y() + 12),
             "Can't get there in one line" if not over[3] else "Close" if closing else "Finish" if path and not ahead else
             "Corner" if kind == "point" else f"Edge {100 * min(over[1][3], 1 - over[1][3]):.0f}%" if kind == "edge" else "Inside")
