# SPDX-License-Identifier: GPL-2.0-or-later
"""The mouse for Swift Loop and Create. Used by DragTools."""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPen, QPolygonF

from .cuts import Surface, position
from .loops import held, open_points, swift_row
from .mesh_ops import _edge, _edge_uses
from .scene import SceneError
from .shape_drawing import _size
from .viewport_render import object_world_matrix, pick_scene, screen_matrix

SWIFT_TIP = "Point at the model and click to add a loop of edges right there"
CREATE_TIP = "Make a new polygon by clicking its corners, for example to close a gap"
_LINE, _LIT, _FAINT = QColor("#ffb347"), QColor("#ffe14d"), QColor(255, 225, 77, 90)
_REACH = 14.0


class _OnModel:
    """What both tools need: the model being edited, and how a view shows it."""

    def __init__(self, window):
        self.window = window
        self._owner = self._known = None
        self.clear()

    def _changed(self):
        """The model that is edited, or ``None``. Anything half done is dropped when it changed."""
        scene = self.window.scene
        obj = scene.objects.get(scene.component_object_id)
        if obj is None or obj.spline is not None or not self.window.drag_tools.fits("cut"):
            obj = None
        owner = None if obj is None else (obj.id, id(obj.mesh), self.window.engine.generation)
        if owner != self._owner:
            self.clear()
            self._owner, self._known = owner, None
        return obj

    def _surface(self, canvas, obj) -> Surface:
        """The model as this view shows it. What does not depend on the view is kept until the model changes."""
        links = self._known["links"] if self._known else None
        surface = Surface(obj.mesh, screen_matrix(canvas.state, *_size(canvas), object_world_matrix(
            self.window.scene, obj.id)), links)
        if self._known is None:
            self._known = {"links": surface.links, "uses": _edge_uses(obj.mesh)}
        return surface

    def _redraw(self):
        for canvas in self.window._canvases.values():
            canvas.update()


class SwiftLoop(_OnModel):
    """A preview of the new loop follows the mouse; a click makes it."""

    def clear(self):
        self.over = None  # (canvas, edge, part, lines to draw, whether it is on the middle)
        self.why = ""

    def _find(self, canvas, obj, point: QPointF):
        try:
            hit = pick_scene(self.window.scene, canvas.state, *_size(canvas), point.x(), point.y(), "face", validate_scene=False)
        except (ValueError, KeyError):
            return None
        if hit is None or hit[0] != obj.id or hit[1] >= len(obj.mesh.faces):
            return None
        surface = self._surface(canvas, obj)
        spot = surface.nearest_edge(hit[1], point.x(), point.y(), self.window.snap_toggle.isChecked())
        if spot is None:
            return None
        edge, part = spot[1:3], held(spot[3])
        rows = self._known.setdefault("rows", {})
        if edge not in rows:
            rows[edge] = swift_row(obj.mesh, edge, self._known["uses"])
        edges, crossed, forward = rows[edge]
        places = {}
        for item in edges:
            along = part if forward[item] == forward[edge] else 1.0 - part
            places[item] = surface.on_screen(position(obj.mesh, ("edge", *item, along)))
        lines = []
        for index, one, two in crossed:
            if places[one] and places[two]:
                flat = surface.flat[list(obj.mesh.faces[index])]
                after = np.roll(flat, -1, axis=0)
                front = float((flat[:, 0] * after[:, 1] - flat[:, 1] * after[:, 0]).sum()) < 0.0  # y goes down
                lines.append((QPointF(*places[one]), QPointF(*places[two]), front))
        return canvas, edge, part, lines, places[edge]

    def hover(self, canvas, point: QPointF):
        obj, self.over, self.why = self._changed(), None, ""
        if obj is not None:
            try:
                self.over = self._find(canvas, obj, point)
            except SceneError as exc:
                self.why = str(exc)
        self._redraw()

    def press(self, canvas, point: QPointF) -> bool:
        self.hover(canvas, point)
        obj = self._changed()
        if obj is None:
            return False
        if self.over is None:
            if self.why:
                self.window.statusBar().showMessage(self.why, 7000)
            return bool(self.why)
        _canvas, edge, part = self.over[:3]
        result = self.window._run("swift_loop", {"object_id": obj.id, "edge": list(edge), "part": part})
        if result is not None:
            count = len(result.details["edges"])
            self.window.statusBar().showMessage(f"Added a loop of {count} edge{'' if count == 1 else 's'}. Click for "
                                                "another one, or right-click to stop.", 6000)
        self.clear()
        self._redraw()
        return True

    def draw(self, painter, canvas, pill):
        if self._changed() is None or self.over is None or self.over[0] is not canvas:
            return
        _canvas, _edge_here, part, lines, spot = self.over
        for front in (False, True):  # the far side is faint
            painter.setPen(QPen(_LIT if front else _FAINT, 2.8 if front else 1.4))
            for start, end, own in lines:
                if own == front:
                    painter.drawLine(start, end)
        if spot is not None:
            painter.setPen(QPen(QColor("#101820"), 1.2))
            painter.setBrush(_LIT)
            painter.drawEllipse(QPointF(*spot), 4.5, 4.5)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            pill(painter, QPointF(spot[0] + 14, spot[1] + 12), f"{100.0 * min(part, 1.0 - part):.0f}%")


class CreatePolygon(_OnModel):
    """Click corners one after the other. The first corner again, or a right click, closes the polygon."""

    def clear(self):
        self.points, self.canvas = [], None  # the canvas of the newest click
        self.over = None  # (canvas, point under the mouse or None, the mouse)

    @property
    def first(self):
        """Like the Cut tool: something when there is a line that has not been used yet."""
        return self.points[0] if self.points else None

    def _open(self, obj) -> list[int]:
        if "open" not in self._known:
            self._known["open"] = open_points(obj.mesh, self._known["uses"])
        return self._known["open"]

    def _at(self, canvas, obj, point: QPointF):
        surface = self._surface(canvas, obj)
        numbers = self._open(obj)
        if not numbers:
            return None
        flat, depth = surface.flat[numbers], surface.depth[numbers]
        with np.errstate(invalid="ignore"):
            away = np.hypot(flat[:, 0] - point.x(), flat[:, 1] - point.y())
            near = np.flatnonzero(away <= _REACH)
        if not len(near):
            return None
        closest = away[near].min()  # of points that lie behind each other the front one counts
        near = [spot for spot in near if away[spot] <= closest + 3.0]
        return numbers[min(near, key=lambda spot: (round(float(depth[spot]), 6), away[spot]))]

    def hover(self, canvas, point: QPointF):
        obj = self._changed()
        self.over = None if obj is None else (canvas, self._at(canvas, obj, point), point)
        self._redraw()

    def press(self, canvas, point: QPointF) -> bool:
        self.hover(canvas, point)
        obj, say = self._changed(), self.window.statusBar().showMessage
        if obj is None:
            return False
        hit = self.over[1]
        if hit is None:
            say("Click one of the marked points. A new polygon can only use points at an open border." if self._open(obj)
                else "This model has no open borders, so there is no gap to close. Delete a polygon first, or use Split.", 8000)
            return bool(self.points) or not self._open(obj)
        if hit in self.points:
            if len(self.points) > 2 and hit in (self.points[0], self.points[-1]):
                self.finish(canvas)
            elif hit != self.points[-1]:
                say("Every corner counts once. Click the first one again to close the polygon.", 6000)
            return True
        self.points.append(hit)
        self.canvas = canvas
        say("Click the next corner." if len(self.points) < 3 else
            "Click the next corner, or the first one again to close the polygon.", 10000)
        self.window._refresh_tool_row()
        self._redraw()
        return True

    def undo_point(self) -> bool:
        if not self.points:
            return False
        self.points.pop()
        self.window._refresh_tool_row()
        self._redraw()
        return True

    def drop(self) -> bool:
        started = bool(self.points)
        self.points = []
        if started:
            self.window._refresh_tool_row()
            self._redraw()
        return started

    def finish(self, canvas=None) -> bool:
        """Make the polygon. The tool stays on for the next one."""
        obj, ring = self._changed(), list(self.points)
        if obj is None or not ring:
            return False
        if len(ring) < 3:
            return self.drop()
        canvas = canvas or self.canvas
        beside = {_edge(*pair) for pair in zip(ring, ring[1:] + ring[:1])}
        if not beside & self._known["uses"].keys():  # nothing beside it to follow, so it faces the user
            flat = self._surface(canvas, obj).flat[ring]
            after = np.roll(flat, -1, axis=0)
            if float((flat[:, 0] * after[:, 1] - flat[:, 1] * after[:, 0]).sum()) > 0.0:
                ring.reverse()
        result = self.window._run("create_polygon", {"object_id": obj.id, "vertex_indices": ring})
        if result is None:
            self.undo_point()  # it may work without the last corner
            return True
        self.window.statusBar().showMessage("Made a polygon. Click the first corner of another one, or right-click to stop.", 6000)
        self.clear()
        self.window._refresh_tool_row()
        return True

    def draw(self, painter, canvas, pill):
        obj = self._changed()
        if obj is None:
            return
        flat = self._surface(canvas, obj).flat
        marked = self._open(obj)
        painter.setPen(QPen(QColor("#101820"), 1.0))
        painter.setBrush(_LINE)
        for index in marked if len(marked) <= 5000 else ():
            if math.isfinite(flat[index][0]) and math.isfinite(flat[index][1]):
                painter.drawRect(QRectF(flat[index][0] - 3.0, flat[index][1] - 3.0, 6.0, 6.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        over = self.over if self.over and self.over[0] is canvas else None
        hit = over[1] if over else None
        ring = [QPointF(*map(float, flat[index])) for index in self.points if math.isfinite(flat[index].sum())]
        closing = len(ring) > 2 and hit is not None and hit in (self.points[0], self.points[-1])
        ahead = [] if not over or closing or hit in self.points else [
            QPointF(*map(float, flat[hit])) if hit is not None else over[2]]
        if ring:
            whole = QPolygonF([*ring, *ahead])
            if len(whole) > 2:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(255, 179, 71, 70))
                painter.drawPolygon(whole)
                painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(_LINE, 2.6))
            painter.drawPolyline(QPolygonF(ring))
            painter.setPen(QPen(_LIT, 1.8, Qt.PenStyle.DashLine))
            painter.drawPolyline(QPolygonF([ring[-1], *ahead, ring[0]]))
            painter.setPen(QPen(_LINE, 2.0))
            painter.drawEllipse(ring[0], 8, 8)
        if hit is not None:
            spot = QPointF(*map(float, flat[hit]))
            painter.setPen(QPen(_LIT, 2.4))
            painter.drawEllipse(spot, 7, 7)
            pill(painter, QPointF(spot.x() + 14, spot.y() + 12), "Close" if closing else
                 "Already used" if hit in self.points else f"Corner {len(self.points) + 1}")
