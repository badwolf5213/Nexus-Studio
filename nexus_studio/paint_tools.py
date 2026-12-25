# SPDX-License-Identifier: GPL-2.0-or-later
"""The Paint tool: a round brush in the views that pulls, pushes and smooths a model. Used by DragTools."""

from __future__ import annotations

from dataclasses import replace
import math

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPen

from .cuts import place_on
from .mesh_ops import _area_normal
from .sculpt import MODES, STEP, Stroke
from .shape_drawing import _size
from .soft_selection import world_points
from .viewport_render import object_world_matrix, pick_scene, project_world_point, screen_matrix

TIP = "Shape a model with a round brush, like clay"
LABELS = {"pull": ("Pull", "Raise the surface under the brush"),
          "push": ("Push", "Press the surface in"),
          "smooth": ("Smooth Out", "Even out bumps under the brush"),
          "revert": ("Put Back", "Bring back the form the model had when you clicked Paint")}
_COLOR, _LIT = QColor("#ffb347"), QColor("#ffe14d")
MOST = 10_000.0  # brush size in meters


class PaintTool:
    def __init__(self, window):
        self.window = window
        self.mode, self.radius, self.strength = "pull", None, 0.5
        self.stroke = self.over = self._last = self._before = None
        self._original = self._sizing = None

    # -- settings ----------------------------------------------------------------

    def change(self, mode: str | None = None, radius: float | None = None, strength: float | None = None):
        self.mode = mode if mode in MODES else self.mode
        self.radius = self.radius if radius is None else min(MOST, max(0.001, radius))
        self.strength = self.strength if strength is None else min(1.0, max(0.01, strength))
        for canvas in self.window._canvases.values():
            canvas.update()

    def object(self):
        scene = self.window.scene
        return scene.objects.get(scene.component_object_id) if self.window.drag_tools.fits("paint") else None

    def start(self):
        """Remember the form for Put Back, and choose a brush that suits the model."""
        obj = self.object()
        self.stop()
        if obj is None:
            return
        points = world_points(object_world_matrix(self.window.scene, obj.id), obj.mesh.vertices)
        self._original = obj.id, list(obj.mesh.vertices)
        size = float(np.ptp(points, axis=0).max()) if len(points) else 1.0
        if self.radius is None or not 0.01 * size <= self.radius <= size:
            self.radius = float(f"{max(0.001, 0.2 * size):.2g}")

    def stop(self):
        self.cancel()
        self.over = self._original = None

    # -- the place under the mouse ---------------------------------------------------

    def _find(self, canvas, point: QPointF):
        """(place in the world, the way the surface faces there) under the mouse, or ``None``."""
        scene, obj = self.window.scene, self.object()
        if obj is None:
            return None
        hit = pick_scene(scene, canvas.state, *_size(canvas), point.x(), point.y(), "face", validate_scene=False)
        if hit is None or hit[0] != obj.id:
            return None
        world = np.asarray(object_world_matrix(scene, obj.id), dtype=float)
        spot = place_on(obj.mesh, screen_matrix(canvas.state, *_size(canvas), world), hit[1], point.x(), point.y())
        if spot is None:
            return None
        corners = [tuple(world[:3, :3] @ obj.mesh.vertices[index] + world[:3, 3]) for index in obj.mesh.faces[hit[1]]]
        normal = np.array(_area_normal(corners))
        size = np.linalg.norm(normal) * (-1.0 if np.linalg.det(world[:3, :3]) < 0.0 else 1.0)
        return (world[:3, :3] @ spot + world[:3, 3], normal / size) if abs(size) > 1e-30 else None

    def hover(self, canvas, point: QPointF):
        try:
            found = self._find(canvas, point)
        except (ValueError, KeyError):
            found = None
        self.over = (canvas, *found) if found else None
        canvas.update()

    def leave(self, canvas):
        if self.over is not None and self.over[0] is canvas and self.stroke is None:
            self.over = None
            canvas.update()

    # -- painting -----------------------------------------------------------------

    def _mask(self, obj):
        """With points, edges or polygons selected only those change; Soft Selection fades out around them."""
        found = self.window._component_weights()
        if found is None:
            return None
        mask = np.zeros(len(obj.mesh.vertices))
        mask[np.asarray(found[2], dtype=int)] = found[3]
        return mask

    def press(self, canvas, point: QPointF, sizing: bool = False) -> bool:
        window, obj = self.window, self.object()
        if obj is None:
            return False
        if sizing:
            self._sizing = canvas, point, self.radius
            return True
        self.hover(canvas, point)
        if self.over is None:
            return False
        reason = "This object is protected." if obj.id in window.scene.protected_components else (
            "Reset the pose before painting this model." if obj.skin_binding is not None
            and list(obj.skin_binding.rest_vertices) != list(obj.mesh.vertices) else "")
        if reason:
            window.statusBar().showMessage(reason, 5000)
            return True
        world = np.asarray(object_world_matrix(window.scene, obj.id), dtype=float)
        if abs(np.linalg.det(world[:3, :3])) < 1e-15:
            window.statusBar().showMessage("This object is scaled flat, so it cannot be painted.", 5000)
            return True
        if self._original is None or self._original[0] != obj.id or len(self._original[1]) != len(obj.mesh.vertices):
            self._original = obj.id, list(obj.mesh.vertices)
        self._before = obj, obj.mesh
        self._world, self._back = world, np.linalg.inv(world)
        self.stroke = Stroke(world_points(world, obj.mesh.vertices), obj.mesh.faces, self._mask(obj),
                             world_points(world, self._original[1]), np.linalg.det(world[:3, :3]) < 0.0)
        self._canvas, self._last = canvas, point
        if not self._touch():
            window.statusBar().showMessage(
                "The selection does not reach here." if self.stroke.mask.max() > 0.0 and self.stroke.mask.min() == 0.0 else
                "No points under the brush. Make the brush larger, or give the model more segments first.", 7000)
        self._show()
        return True

    def _touch(self) -> int:
        _canvas, place, facing = self.over
        return self.stroke.touch(self.mode, place, facing, self.radius, self.strength)

    def _show(self):
        """Put the painted points in the model, as a preview."""
        obj, before = self._before
        indices, places = self._result()
        vertices = list(before.vertices)
        for index, place in zip(indices, places):
            vertices[index] = place
        obj.mesh = replace(before, vertices=vertices)
        self.window._refresh_transform_preview()

    def _result(self):
        indices = self.stroke.changed()
        places = self.stroke.points[indices] @ self._back[:3, :3].T + self._back[:3, 3]
        return indices.tolist(), list(map(tuple, places.tolist()))

    def move(self, point: QPointF):
        if self._sizing is not None:
            canvas, start, radius = self._sizing
            self.change(radius=radius * 1.01 ** (point.x() - start.x()))
            self.window._refresh_tool_row()
            return
        if self.stroke is None:
            return
        canvas, last, painted = self._canvas, self._last, False
        away = point - last
        pixels = max(2.0, STEP * self._pixels(canvas))
        steps = min(40, int(math.hypot(away.x(), away.y()) / pixels))
        for step in range(1, steps + 1):
            self.hover(canvas, last + away * (step / steps))
            if self.over is not None:
                painted = self._touch() > 0 or painted
        if steps:
            self._last = point
        else:
            self.hover(canvas, point)
        if painted:
            self._show()

    def _pixels(self, canvas) -> float:
        """How large the brush looks at the last place."""
        if self.over is None:
            return 40.0
        place = self.window._gizmo_place(canvas, tuple(self.over[1]))
        return self.radius / place[1] if place and place[1] else 40.0

    def finish(self):
        """One stroke is one undo step."""
        self._sizing = None
        if self.stroke is None:
            return
        indices, places = self._result()
        obj = self._before[0]
        self.cancel()
        if indices:
            self.window._run("set_component_positions", {"object_id": obj.id, "vertex_indices": indices, "positions": places})

    def cancel(self):
        self._sizing = None
        if self.stroke is not None:
            obj, mesh = self._before
            obj.mesh = mesh
            self.stroke = self._before = None
            self.window._refresh_transform_preview()

    # -- drawing ------------------------------------------------------------------

    def draw(self, painter, canvas, pill):
        if self.over is None or self.over[0] is not canvas:
            return
        _canvas, place, facing = self.over
        right = np.cross(facing, np.eye(3)[int(np.argmin(np.abs(facing)))])
        right /= np.linalg.norm(right)
        up = np.cross(facing, right)

        def seen(spot):
            found = project_world_point(canvas.state, *_size(canvas), tuple(map(float, spot)))
            return QPointF(*found[0]) if found else None

        color = _LIT if self.stroke is not None else _COLOR
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for part, width in ((1.0, 2.2), (0.5, 1.0)):
            ring = [seen(place + part * self.radius * (math.cos(turn) * right + math.sin(turn) * up))
                    for turn in np.linspace(0.0, 2.0 * math.pi, 49)]
            painter.setPen(QPen(color, width))
            for start, end in zip(ring, ring[1:]):
                if start is not None and end is not None:
                    painter.drawLine(start, end)
        middle, tip = seen(place), seen(place + facing * 0.35 * self.radius * (-1.0 if self.mode == "push" else 1.0))
        if middle is not None and tip is not None and self.mode in ("pull", "push"):
            painter.setPen(QPen(color, 2.0))
            painter.drawLine(middle, tip)
        if self._sizing is not None and middle is not None:
            factor = self.window._unit_to_meters(self.window.display_unit)
            pill(painter, middle + QPointF(14, 12), f"Size {self.radius / factor:.3g} {self.window.display_unit}")
