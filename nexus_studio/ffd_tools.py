# SPDX-License-Identifier: GPL-2.0-or-later
"""FFD in the window: moving its control points in the views, and its settings in the Modify tab."""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPen, QPolygonF
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QPushButton, QWidget

from .ffd import NAMES, SIZES, cage, control_points, find
from .groups import selection_target
from .shape_drawing import _size
from .soft_selection import world_points
from .viewport_render import object_world_matrix, pick_scene, project_world_point, viewport_drag_delta

TIP = "Put a cage around the model and drag its points to push the model into another form"
_COLOR, _LIT, _DARK = QColor("#ffb347"), QColor("#ffe14d"), QColor("#101820")
_AXES = (QColor("#ff6159"), QColor("#62d178"), QColor("#589bff"))
_GRAB, _START, _ARROW = 9.0, 4.0, 60.0  # pixels


class FfdTool:
    """One per window. The tool itself is switched on and off by ``DragTools``."""

    def __init__(self, window):
        self.window = window
        self.chosen: set[int] = set()
        self.over = self.drag = None
        self._key = None

    def item(self, size: int | None = None):
        """The one chosen in the Modifier Stack, or the last one."""
        obj = self.window.drag_tools.deforms.model()
        if obj is None:
            return None
        return find(obj, self.window.modifier_stack.currentData(), size) or find(obj, size=size)

    def refresh(self):
        """Forget the chosen points when they belong to another cage."""
        item = self.item()
        key = None if item is None else (item["id"], item["parameters"]["size"])
        if key != self._key:
            self._key, self.chosen, self.over = key, set(), None

    def clear(self):
        self.chosen, self.over, self.drag, self._key = set(), None, None, None

    def change(self, **values) -> bool:
        obj, item = self.window.drag_tools.deforms.model(), self.item()
        return item is not None and self.window._run("ffd_object", {
            "object_id": obj.id, "modifier_id": item["id"], **values}) is not None

    # -- where things are ----------------------------------------------------

    def _spots(self, canvas):
        """Return (object, modifier, places in the world, places on the screen with ``None`` behind the viewer)."""
        obj, item = self.window.drag_tools.deforms.model(), self.item()
        if item is None or not item["enabled"]:
            return None
        world = world_points(object_world_matrix(self.window.scene, obj.id), control_points(item["parameters"]))
        seen = [project_world_point(canvas.state, *_size(canvas), tuple(spot)) for spot in world.tolist()]
        return obj, item, world, [None if spot is None else spot[0] for spot in seen]

    def _arrows(self, canvas, found=None):
        """[(axis, from, to, world direction)] for the chosen points."""
        found = found or self._spots(canvas)
        if found is None or not self.chosen:
            return []
        middle = found[2][sorted(self.chosen)].mean(axis=0)
        place = self.window._gizmo_place(canvas, tuple(middle.tolist()))
        if place is None:
            return []
        start, meters = place
        matrix = np.array(object_world_matrix(self.window.scene, found[0].id))[:3, :3]
        ways = (matrix @ np.array(found[1]["parameters"]["turn"], dtype=float).T).T
        result = []
        for axis, way in enumerate(ways / np.linalg.norm(ways, axis=1)[:, None]):
            end = project_world_point(canvas.state, *_size(canvas), tuple((middle + _ARROW * meters * way).tolist()))
            if end is not None and math.dist(end[0], start) > 0.2 * _ARROW:  # not one that points at the viewer
                result.append((axis, start, end[0], way))
        return result

    def at(self, canvas, point: QPointF):
        """What is under the mouse: ("arrow", axis), ("point", number) or ``None``."""
        found = self._spots(canvas)
        if found is None:
            return None
        spot = (point.x(), point.y())
        near = [(math.dist(seen, spot), number) for number, seen in enumerate(found[3]) if seen is not None]
        near = [(gap, number not in self.chosen, number) for gap, number in near if gap <= _GRAB]
        if near:
            return "point", min(near)[2]
        for axis, start, end, _way in self._arrows(canvas, found):
            run = (end[0] - start[0], end[1] - start[1])
            along = ((spot[0] - start[0]) * run[0] + (spot[1] - start[1]) * run[1]) / (run[0] ** 2 + run[1] ** 2)
            if 0.0 <= along <= 1.25 and math.dist(
                    spot, (start[0] + along * run[0], start[1] + along * run[1])) <= 7.0:
                return "arrow", axis
        return None

    # -- mouse ------------------------------------------------------------------

    def hover(self, canvas, point: QPointF):
        over = self.at(canvas, point)
        if over != self.over:
            self.over = over
            canvas.update()

    def press(self, canvas, point: QPointF, adding: bool = False) -> bool:
        found, what = self._spots(canvas), self.at(canvas, point)
        if found is None:
            return False
        way, before = None, set(self.chosen)
        if what is not None and what[0] == "arrow":
            way = next(arrow[3] for arrow in self._arrows(canvas, found) if arrow[0] == what[1])
        elif what is not None:
            number = what[1]
            # In a flat view a control point covers the ones behind it, and they are meant as well.
            row = {number} if canvas.state.projection == "perspective" else {
                other for other, seen in enumerate(found[3]) if seen is not None and math.dist(seen, found[3][number]) < 1.0}
            if adding:
                self.chosen = self.chosen - row if number in self.chosen else self.chosen | row
            elif number not in self.chosen:
                self.chosen = row
        moving = what is not None and bool(self.chosen) and not (adding and what[0] == "point" and what[1] not in self.chosen)
        self.drag = {"canvas": canvas, "start": point, "point": point, "moving": False, "adding": adding, "before": before,
                     "kind": "move" if moving else "box" if what is None else "none", "way": way, "object": found[0],
                     "item": found[1], "modifiers": found[0].modifiers, "offsets": None, "world": found[2]}
        canvas.update()
        return True

    def move(self, point: QPointF):
        drag = self.drag
        if drag is None:
            return
        away = point - drag["start"]
        if not drag["moving"] and math.hypot(away.x(), away.y()) < _START:
            return
        drag["moving"], drag["point"] = True, point
        if drag["kind"] == "move":
            travel = self._travel(drag, away)
            if travel is not None:
                self._preview(drag, travel)
                self.window._refresh_transform_preview()
        drag["canvas"].update()

    def _travel(self, drag, away):
        """How far the chosen points go, in the directions of the cage."""
        canvas, window = drag["canvas"], self.window
        middle = drag["world"][sorted(self.chosen)].mean(axis=0)
        step = (window.snapping.step if window.snap_toggle.isChecked() and "grid" in window.snapping.kinds()
                else lambda value: value)
        if drag["way"] is not None:
            place = window._gizmo_place(canvas, tuple(middle.tolist()))
            if place is None:
                return None
            end = project_world_point(canvas.state, *_size(canvas), tuple((middle + place[1] * drag["way"]).tolist()))
            if end is None:
                return None
            run = (end[0][0] - place[0][0], end[0][1] - place[0][1])  # what one pixel's worth of travel looks like
            length = run[0] ** 2 + run[1] ** 2
            world = step((away.x() * run[0] + away.y() * run[1]) / max(length, 1e-9) * place[1]) * drag["way"]
        else:
            world = np.array(viewport_drag_delta(canvas.state, *_size(canvas), tuple(middle.tolist()), away.x(), away.y()))
            world = np.array([step(value) for value in world.tolist()])
        matrix = np.array(object_world_matrix(window.scene, drag["object"].id))[:3, :3]
        return np.linalg.solve(matrix, world) @ np.array(drag["item"]["parameters"]["turn"], dtype=float).T

    def _preview(self, drag, travel):
        item = drag["item"]
        drag["offsets"] = {number: (np.array(item["parameters"]["offsets"][number]) + travel).tolist()
                           for number in sorted(self.chosen)}
        offsets = [drag["offsets"].get(number, spot) for number, spot in enumerate(item["parameters"]["offsets"])]
        changed = {**item, "parameters": {**item["parameters"], "offsets": offsets}}
        drag["object"].modifiers = [changed if other["id"] == item["id"] else other for other in drag["modifiers"]]

    def finish(self):
        drag, self.drag = self.drag, None
        if drag is None:
            return
        drag["object"].modifiers = drag["modifiers"]
        if drag["kind"] == "move" and drag["offsets"]:
            self.change(offsets=drag["offsets"])
        elif drag["kind"] == "box":
            self._choose_in(drag) if drag["moving"] else self._click(drag)
        self.window._refresh_transform_preview()
        self.window._refresh_tool_row()

    def _choose_in(self, drag):
        area = QRectF(drag["start"], drag["point"]).normalized()
        inside = {number for number, seen in enumerate(self._spots(drag["canvas"])[3])
                  if seen is not None and area.contains(QPointF(*seen))}
        self.chosen = self.chosen | inside if drag["adding"] else inside

    def _click(self, drag):
        """Beside the points: choose another object, or none of the points."""
        canvas, scene = drag["canvas"], self.window.scene
        try:
            hit = pick_scene(scene, canvas.state, *_size(canvas), drag["start"].x(), drag["start"].y(), "object",
                             validate_scene=False)
        except (ValueError, KeyError):
            hit = None
        if hit is not None and selection_target(scene, hit) != selection_target(scene, scene.active_object_id):
            canvas._select_at(drag["start"])
        elif not drag["adding"]:
            self.chosen = set()

    def cancel(self):
        if self.drag is not None:
            self.drag["object"].modifiers = self.drag["modifiers"]
            self.chosen, self.drag = self.drag["before"], None

    # -- drawing -----------------------------------------------------------------

    def draw(self, painter, canvas, _pill):
        found = self._spots(canvas)
        if found is None:
            return
        seen, faint = found[3], QColor(_COLOR)
        faint.setAlpha(150)
        painter.setPen(QPen(faint, 1.2))
        for one, two in cage(found[1]["parameters"]["size"]):
            if seen[one] is not None and seen[two] is not None:
                painter.drawLine(QPointF(*seen[one]), QPointF(*seen[two]))
        for number in sorted(range(len(seen)), key=lambda number: number in self.chosen):
            if seen[number] is None:
                continue
            chosen, half = number in self.chosen, 5.0 if number in self.chosen or self.over == ("point", number) else 4.0
            painter.setPen(QPen(_DARK, 1.3))
            painter.setBrush(_LIT if chosen or self.over == ("point", number) else _COLOR)
            painter.drawRect(QRectF(seen[number][0] - half, seen[number][1] - half, 2 * half, 2 * half))
        for axis, start, end, _way in self._arrows(canvas, found):
            color = _LIT if self.over == ("arrow", axis) else _AXES[axis]
            length = math.dist(start, end)
            dx, dy = (end[0] - start[0]) / length, (end[1] - start[1]) / length
            painter.setPen(QPen(color, 3))
            painter.drawLine(QPointF(start[0] + 10 * dx, start[1] + 10 * dy), QPointF(*end))
            painter.setBrush(color)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawPolygon(QPolygonF([QPointF(end[0] + 12 * dx, end[1] + 12 * dy),
                                           QPointF(end[0] - 5 * dy, end[1] + 5 * dx), QPointF(end[0] + 5 * dy, end[1] - 5 * dx)]))
        drag = self.drag
        if drag is not None and drag["canvas"] is canvas and drag["kind"] == "box" and drag["moving"]:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(_LIT, 1.2, Qt.PenStyle.DashLine))
            painter.drawRect(QRectF(drag["start"], drag["point"]).normalized())


class FfdPanel(QWidget):
    """Shown in the Modifier Stack while FFD is chosen. Changes work at once."""

    def __init__(self, window):
        super().__init__()
        self.window, self.loading = window, False
        form = self.form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.handles = QPushButton("Show Control Points")
        self.handles.setCheckable(True)
        self.handles.setToolTip("Show the cage in the views, to drag its points")
        self.handles.clicked.connect(lambda _checked=False: self._toggle())
        form.addRow(self.handles)
        self.size = QComboBox()
        for size in SIZES:
            self.size.addItem(NAMES[size][4:], size)
        self.size.setToolTip("How many control points each side has. Another number starts again")
        self.size.activated.connect(lambda _index: self._change(size=self.size.currentData()))
        form.addRow("Control points", self.size)
        self.outside = QCheckBox("Also Outside the Box")
        self.outside.setToolTip("Also move parts of the model that lie outside the cage. They follow its nearest side")
        self.outside.toggled.connect(lambda on: self._change(outside=on))
        form.addRow(self.outside)
        self.reset = QPushButton("Reset")
        self.reset.setToolTip("Put all control points back, in a cage that fits the model")
        self.reset.clicked.connect(lambda _checked=False: self._change(reset=True))
        form.addRow(self.reset)

    def _toggle(self):
        self.window.drag_tools.toggle("ffd")
        self.refresh()

    def _change(self, **values):
        obj, item = self.window._selected_modifier()
        if self.loading or item is None or item["type"] != "ffd":
            return
        self.window._run("ffd_object", {"object_id": obj.id, "modifier_id": item["id"], "enabled": item["enabled"], **values})
        self.refresh()

    def refresh(self):
        _obj, item = self.window._selected_modifier()
        if item is None or item["type"] != "ffd":
            return
        self.loading = True
        try:
            self.handles.setChecked(self.window.drag_tools.tool == "ffd")
            self.size.setCurrentIndex(self.size.findData(item["parameters"]["size"]))
            self.outside.setChecked(item["parameters"]["outside"])
        finally:
            self.loading = False
