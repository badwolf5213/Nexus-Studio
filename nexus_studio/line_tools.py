# SPDX-License-Identifier: GPL-2.0-or-later
"""Show lines in the views, and change them by dragging their points and curve handles.

The buttons are in the row above the views (tool_row.py) and in the Modify tab.
"""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPen, QPolygonF
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QMenu, QPushButton, QSpinBox, QVBoxLayout, QWidget

from .layers import frozen_object_ids
from .line_cuts import can_break, crossings, piece_line, trimmed_range
from .line_models import crosses_axis, ends_stay_open, is_flat
from .shape_drawing import _START, _size
from .soft_selection import local_points, selection_weights, transformed_points, world_points
from .splines import MAX_STEPS, controls, curves, in_line, part_with, parts_of, place_on
from .line_welds import TOUCHING, places
from .lofts import too_wide as loft_too_wide
from .sweeps import too_wide
from .viewport_render import (
    _camera, _project_vertices, _world_matrices, drawing_point, hidden_object_ids, near_line, object_world_matrix,
    project_world_point,
    view_axes, viewport_drag_delta,
)

POINT_TYPES = (("corner", "Corner", "Sharp: the line goes straight to and from this point"),
               ("smooth", "Smooth", "Round: the bend is found for you"),
               ("bezier", "Bezier", "Round, with two handles that stay in line. Drag them to shape the bend"),
               ("bezier_corner", "Bezier Corner", "Two handles that bend on their own"))
_GRAB = 9.0
_ADD_REACH = 10.0
_COLOR, _CHOSEN, _FROZEN = (238, 214, 120), (36, 209, 194), (112, 120, 130)
_LIT, _GRIP, _DARK = QColor("#ffe14d"), QColor("#62d178"), QColor("#101820")
_GONE = QColor("#ff5a4f")  # what a click on it removes
TRIM_TIP = "Click a piece that sticks out past another line. It is cut off where the lines cross"
WELD_TIP = "Join the ends of two lines: drag one end onto the other. The two ends of one line close it"
TOUCHING_TIP = "Join every end of this line that already lies on the end of another line, as after Trim"
BREAK_TIP = "Cut the line at the selected points, so you can pull the ends apart"


def line_weights(points, selected, soft):
    """Like ``selection_weights`` for a line: both handles get the strength of their point."""
    numbers, strengths = selection_weights(points[::3], [], [index // 3 for index in selected if index % 3 == 0], soft)
    return (3 * numbers[:, None] + np.arange(3)).reshape(-1), np.repeat(strengths, 3)


class LineTools:
    """One per window."""

    def __init__(self, window):
        self.window = window
        self.clicking = None  # "add", "trim" or "weld" while clicks on a line do that
        self.welding = {"first": None, "over": None, "at": None}  # ends as (object, point), and the mouse
        self.drag = None
        self._crossings = (None, {})  # what they were found for, and the places by line

    @property
    def adding(self) -> bool:
        return self.clicking == "add"

    @property
    def trimming(self) -> bool:
        return self.clicking == "trim"

    # -- what is selected ----------------------------------------------------

    def chosen(self):
        """The selected line, or ``None``."""
        scene = self.window.scene
        obj = scene.objects.get(scene.active_object_id)
        return obj if obj is not None and obj.spline is not None and obj.id in scene.selected_object_ids else None

    def editing(self):
        """The line whose points are being edited, or ``None``."""
        scene = self.window.scene
        obj = scene.objects.get(scene.component_object_id) if scene.selection_mode == "vertex" else None
        return obj if obj is not None and obj.spline is not None else None

    def numbers(self) -> list[int]:
        return [index // 3 for index in self.window.scene.selected_vertex_indices] if self.editing() else []

    # -- buttons -------------------------------------------------------------

    def toggle_points(self):
        if self.editing():
            self.window.set_edit_level("object")
        elif self.chosen():
            self.window._leave_view_tools()
            self.window.set_edit_level("vertex")

    def set_adding(self, on: bool):
        self.set_clicking("add" if on else None)

    def set_clicking(self, what: str | None):
        if self.editing() is None:
            what = None
        if what == self.clicking:
            return
        self.clicking = what
        self._forget_weld()
        for canvas in self.window._canvases.values():
            canvas._edit_gizmos.hover = None
            canvas._edit_gizmos._plain_cursor()
            canvas.update()
        self.window._refresh_tool_row()
        self.window.statusBar().showMessage(
            {"add": "Click on the line where you want a new point",
             "trim": "Click the piece to cut off. It turns red first. Right-click to stop",
             "weld": "Drag an orange end onto another one, or click Weld Touching. Right-click to stop"}.get(what, ""), 8000)

    def toggle_adding(self):
        self._toggle_clicking("add")

    def toggle_trimming(self):
        self._toggle_clicking("trim")

    def toggle_welding(self):
        self._toggle_clicking("weld")

    def weld_touching(self):
        obj = self.editing()
        if obj is not None:
            self._tell_weld(self.window._run("weld_touching_ends", {"object_id": obj.id}))

    def _tell_weld(self, result):
        self._forget_weld()
        if result is not None:
            self.window.statusBar().showMessage(
                "Joined. The line is closed now, so Extrude can make it solid." if result.details["closed"] else
                "Joined into one line. It still has open ends.", 8000)

    def _forget_weld(self):
        self.welding = {"first": None, "over": None, "at": None}

    def _weld(self, moving, target):
        obj = self.editing()
        keep = obj.id if obj is not None and obj.id in (moving[0], target[0]) else target[0]
        self._tell_weld(self.window._run("weld_spline_ends", {
            "object_id": moving[0], "point": moving[1], "other_id": target[0], "other_point": target[1],
            "keep_id": keep}))

    def _toggle_clicking(self, what: str):
        wanted = self.clicking != what
        self.window._leave_view_tools()
        if wanted and self.editing() is None and self.chosen():
            self.window.set_edit_level("vertex")
        self.set_clicking(what if wanted else None)

    def break_points(self):
        generation = self.window.engine.generation
        self._points_operation("break_spline")
        if self.window.engine.generation != generation:
            self.window.statusBar().showMessage("The line is cut here. Drag the point to pull the ends apart.", 8000)

    def can_break(self) -> bool:
        obj = self.editing()
        return obj is not None and bool(can_break(obj.spline, self.numbers()))

    def _points_operation(self, operation: str, **values):
        obj, numbers = self.editing(), self.numbers()
        if obj is None or not numbers:
            self.window.report_error("Click Edit Points, then select one or more points of the line first.")
            return
        self.window._run(operation, {"object_id": obj.id, "points": numbers, **values})

    def set_type(self, kind: str):
        self._points_operation("set_spline_point_type", type=kind)

    def delete_points(self):
        self._points_operation("delete_spline_points")

    def toggle_fillet(self):
        self.window.drag_tools.toggle("fillet")

    def is_closed(self) -> bool:
        """Of several lines in one object, the one with the selected point counts."""
        obj, numbers = self.chosen(), self.numbers()
        if obj is None:
            return False
        return part_with(obj.spline, numbers[-1])[2] if numbers else obj.spline["closed"]

    def toggle_closed(self):
        obj = self.chosen()
        if obj is not None:
            numbers = self.numbers()
            self.window._run("set_spline_closed", {"object_id": obj.id, "closed": not self.is_closed(),
                                                   **({"points": numbers} if numbers else {})})

    def set_steps(self, steps: int):
        obj = self.chosen()
        if obj is not None and steps != obj.spline["steps"]:
            self.window._run("set_spline_steps", {"object_id": obj.id, "steps": steps})

    def to_poly(self):
        obj = self.chosen()
        if obj is not None and self.window._run("convert_to_editable_poly", {"object_id": obj.id}) is not None:
            self.window.statusBar().showMessage(
                "This is an ordinary model now. Choose Polygon, Edge or Vertex to edit it.", 6000)

    def fill_menu(self, menu: QMenu) -> QMenu:
        """The right-click menu while points are being edited."""
        types, numbers = self.editing().spline["types"], self.numbers()
        for kind, label, tip in POINT_TYPES:
            action = menu.addAction(label, lambda chosen=kind: self.set_type(chosen))
            action.setToolTip(tip)
            action.setCheckable(True)
            action.setChecked(bool(numbers) and all(types[item] == kind for item in numbers))
            action.setEnabled(bool(numbers))
        menu.addSeparator()
        menu.addAction("Add Point", self.toggle_adding)
        menu.addAction("Delete Point", self.delete_points).setEnabled(bool(numbers))
        menu.addAction("Fillet", self.toggle_fillet).setEnabled(bool(numbers))
        menu.addAction("Break", self.break_points).setEnabled(self.can_break())
        menu.addAction("Trim", self.toggle_trimming)
        menu.addAction("Weld", self.toggle_welding)
        menu.addAction("Open Line" if self.is_closed() else "Close Line", self.toggle_closed)
        menu.addSeparator()
        menu.addAction("Stop Editing Points", self.toggle_points)
        return menu

    def refresh(self):
        """The scene or the selection changed."""
        if self.clicking and self.editing() is None:
            self.set_clicking(None)
        if self.drag is None:  # the points may have other numbers now
            self._forget_weld()

    # -- places on screen ----------------------------------------------------

    def _screen(self, canvas, obj, points):
        width, height = _size(canvas)
        spots, _depths, usable = _project_vertices(
            points, object_world_matrix(self.window.scene, obj.id), _camera(canvas.state, width, height), width, height)
        return [tuple(spot) if ok else None for spot, ok in zip(spots.tolist(), usable.tolist())]

    def _handles(self, obj):
        """[(point number, 1 for incoming or 2 for outgoing)] of the selected Bezier points."""
        types, vertices = obj.spline["types"], obj.mesh.vertices
        found = []
        for number in self.numbers():
            if types[number] in ("bezier", "bezier_corner"):
                start, stop, closed = part_with(obj.spline, number)
                for side in (1, 2):
                    outside = not closed and number == (start if side == 1 else stop - 1)
                    if not outside and vertices[3 * number + side] != vertices[3 * number]:
                        found.append((number, side))
        return found

    def handle_at(self, canvas, point: QPointF):
        """Return ("add", segment, amount), ("trim", object, segment, amount),
        ("end", object, point), ("handle", point, side), ("point", point) or ``None``."""
        obj = self.editing()
        if obj is None or obj.id in hidden_object_ids(self.window.scene):
            return None
        x, y = point.x(), point.y()
        if self.trimming:
            scene = self.window.scene
            hidden, found = hidden_object_ids(scene) | frozen_object_ids(scene), []
            for line in scene.objects.values():  # any line in sight, not only the one being edited
                if line.spline is not None and line.id not in hidden and (line is obj or is_flat(line)):
                    spot = near_line(scene, line.id, canvas.state, *_size(canvas), x, y)
                    if spot is not None and spot.distance <= _ADD_REACH:
                        found.append((spot.distance, line.id, spot.segment, spot.amount))
            return ("trim", *min(found)[1:]) if found else None
        if self.clicking == "weld":
            found = self._end_at(canvas, point)
            return None if found is None else ("end", *found)
        if self.adding:
            spot = near_line(self.window.scene, obj.id, canvas.state, *_size(canvas), x, y)
            if spot is None or spot.distance > _ADD_REACH or not 0.0 < spot.amount < 1.0:
                return None
            return "add", spot.segment, spot.amount
        spots = self._screen(canvas, obj, obj.mesh.vertices)
        grips = [(math.hypot(spots[3 * number + side][0] - x, spots[3 * number + side][1] - y), number, side)
                 for number, side in self._handles(obj) if spots[3 * number + side]]
        if grips and min(grips)[0] <= _GRAB:
            return "handle", *min(grips)[1:]
        if self.window._gizmo_tool() not in ("move", None):
            return None
        number = self.point_at(canvas, obj, point)
        return None if number is None else ("point", number)

    def point_at(self, canvas, obj, point: QPointF) -> int | None:
        """The point of the line under the mouse; a selected one first."""
        selected = set(self.numbers())
        near = [(math.hypot(spot[0] - point.x(), spot[1] - point.y()), number not in selected, number)
                for number, spot in enumerate(self._screen(canvas, obj, obj.mesh.vertices[::3])) if spot]
        return min(near)[2] if near and min(near)[0] <= _GRAB else None

    def _ends(self, canvas):
        """[((object, point), spot on the screen, place in the world)] of all ends that Weld can use."""
        obj, size = self.editing(), _size(canvas)
        found = []
        for object_id, number, place in places(self.window.scene, object_id=obj.id if obj else None):
            seen = project_world_point(canvas.state, *size, tuple(place.tolist()))
            if seen is not None:
                found.append(((object_id, number), seen[0], place))
        return found

    def _end_at(self, canvas, point: QPointF, but=None):
        near = [(math.hypot(spot[0] - point.x(), spot[1] - point.y()), end) for end, spot, _place in self._ends(canvas)
                if end != but]
        return min(near)[1] if near and min(near)[0] <= _ADD_REACH else None

    def _press_end(self, canvas, end, point: QPointF):
        first = self.welding["first"]
        if first is not None and first != end:  # the second of two clicks
            self._weld(first, end)
            return
        self.welding = {"first": end, "over": None, "at": None}
        self.drag = {"what": ("end", *end), "canvas": canvas, "press": point, "moved": False}

    def _finish_end(self, drag):
        end, over = self.welding["first"], self.welding["over"]
        self.welding.update(over=None, at=None)
        if drag["moved"]:
            self._forget_weld()
            if over is not None:
                self._weld(end, over)
        else:
            ends = {item: place for item, _spot, place in self._ends(drag["canvas"])}
            here = [item for item in ends if item != end and np.linalg.norm(ends[item] - ends[end]) <= TOUCHING]
            if here:  # a click where two ends touch
                self._weld(end, here[0])
            else:
                self.window.statusBar().showMessage("Now drag it onto another end, or click the other end.", 8000)
        for canvas in self.window._canvases.values():
            canvas.update()

    def _trimmed(self, object_id: str, segment: int, amount: float):
        """(line, from, to) of the piece a click would remove. Raises ``ValueError`` when there is none."""
        window = self.window
        obj = window.scene.objects[object_id]
        part = part_with(obj.spline, segment)
        key = window.engine.generation, id(window.scene), tuple(sorted(hidden_object_ids(window.scene)))
        if self._crossings[0] != key:
            self._crossings = key, {}
        known, line = self._crossings[1], (object_id, part[0])
        if line not in known:
            known[line] = crossings(window.scene, object_id, part)
        return part, *trimmed_range(part, known[line], segment - part[0] + amount)

    # -- dragging ------------------------------------------------------------

    def press(self, canvas, what, point: QPointF, *, free: bool = False) -> bool:
        window, scene, obj = self.window, self.window.scene, self.editing()
        if what[0] in ("trim", "end"):
            obj = scene.objects[what[1]]
        if obj.id in scene.protected_components:
            window.statusBar().showMessage("This object is protected.", 3500)
            return False
        if what[0] == "add":
            window._run("insert_spline_point", {"object_id": obj.id, "segment": what[1], "amount": what[2]})
            return True
        if what[0] == "end":
            self._press_end(canvas, what[1:], point)
            return True
        if what[0] == "trim":
            try:
                self._trimmed(*what[1:])
            except ValueError as exc:
                window.statusBar().showMessage(str(exc), 6000)
                return True
            window._run("trim_spline", {"object_id": obj.id, "segment": what[2], "amount": what[3]})
            return True
        number = what[1]
        if what[0] == "point" and number not in self.numbers():
            scene.set_component_selection(obj.id, "vertex", [3 * number])
            window.mark_dirty()
            window.refresh_scene()
        matrix = object_world_matrix(scene, obj.id)
        held = 3 * number + (what[2] if what[0] == "handle" else 0)
        origin = tuple(world_points(matrix, [obj.mesh.vertices[held]])[0].tolist())
        normal = np.array([row[2] for row in matrix[:3]])
        normal = tuple((normal / np.linalg.norm(normal)).tolist())
        # Stay on the plane the line lies on, unless the view looks along it.
        flat = abs(sum(a * b for a, b in zip(normal, view_axes(canvas.state)[2]))) >= 0.1
        start = drawing_point(canvas.state, *_size(canvas), point.x(), point.y(), normal, origin) if flat else None
        self.drag = {"canvas": canvas, "what": what, "object": obj, "vertices": obj.mesh.vertices, "matrix": matrix,
                     "origin": origin, "normal": normal, "start": start, "press": point, "moved": False,
                     "free": free, "result": None, "parts": None, "targets": None}
        if what[0] == "point":
            _matrix, points, indices, weights = window._component_weights()
            self.drag["parts"] = points[indices], indices.tolist(), weights
            if window.snapping.is_on():
                self.drag["targets"] = window.snapping.others([], (obj.id, indices))
        return True

    def _travel(self, point: QPointF):
        drag = self.drag
        canvas, origin = drag["canvas"], drag["origin"]
        if drag["start"] is not None:
            here = drawing_point(canvas.state, *_size(canvas), point.x(), point.y(), drag["normal"], origin)
            return None if here is None else tuple(here[i] - drag["start"][i] for i in range(3))
        moved = point - drag["press"]
        return viewport_drag_delta(canvas.state, *_size(canvas), origin, moved.x(), moved.y())

    def _snapped(self, point: QPointF, delta):
        drag, snapping = self.drag, self.window.snapping
        if drag["targets"] is None:
            return delta
        target = snapping.target(drag["canvas"], point, drag["targets"])
        if target is not None:
            return tuple(target.point[i] - drag["origin"][i] for i in range(3))
        # On a tilted line the grid steps would pull the point off its plane.
        if drag["start"] is not None and max(map(abs, drag["normal"])) < 0.999999:
            return delta
        fixed = drag["normal"] if drag["start"] is not None else view_axes(drag["canvas"].state)[2]
        return tuple(delta[i] if abs(fixed[i]) > 0.999999 else
                     snapping.step(drag["origin"][i] + delta[i]) - drag["origin"][i] for i in range(3))

    def move(self, point: QPointF):
        drag = self.drag
        if drag is None:
            return
        travel = point - drag["press"]
        if not drag["moved"] and math.hypot(travel.x(), travel.y()) < _START:
            return
        drag["moved"] = True
        if drag["what"][0] == "end":
            self.welding.update(at=point, over=self._end_at(drag["canvas"], point, self.welding["first"]))
            for canvas in self.window._canvases.values():
                canvas.update()
            return
        try:
            delta = self._travel(point)
            if delta is None:
                return
            vertices = list(drag["vertices"])
            if drag["what"][0] == "point":
                points, indices, weights = drag["parts"]
                places = local_points(drag["matrix"], transformed_points(
                    points, weights, None, None, "move", self._snapped(point, delta)))
                drag["result"] = indices, places
                for index, place in zip(indices, places):
                    vertices[index] = place
            else:
                number, side = drag["what"][1:]
                place, = local_points(drag["matrix"], np.array([[drag["origin"][i] + delta[i] for i in range(3)]]))
                vertices[3 * number + side] = place
                if not drag["free"] and drag["object"].spline["types"][number] == "bezier":
                    pair = in_line(controls(vertices)[number], side)
                    vertices[3 * number + 1:3 * number + 3] = map(tuple, pair.tolist())
                drag["result"] = tuple(vertices[3 * number + 1:3 * number + 3])
        except (ValueError, ArithmeticError):
            return
        drag["object"].mesh.vertices = vertices
        self.window._refresh_transform_preview()

    def finish(self):
        drag, window = self.drag, self.window
        if drag is not None and drag["what"][0] == "end":
            self.drag = None
            self._finish_end(drag)
            return
        self.cancel()
        if drag is None:
            return
        if drag["result"] is None:
            if drag["what"][0] == "point" and not drag["moved"]:  # only a click
                window.scene.set_component_selection(drag["object"].id, "vertex", [3 * drag["what"][1]])
                window.mark_dirty()
                window.refresh_scene()
        elif drag["what"][0] == "point":
            window._run("set_component_positions", {
                "object_id": drag["object"].id, "vertex_indices": drag["result"][0], "positions": drag["result"][1]})
        else:
            window._run("set_spline_handles", {
                "object_id": drag["object"].id, "point": drag["what"][1], "incoming": drag["result"][0],
                "outgoing": drag["result"][1], "free": drag["free"]})

    def cancel(self):
        if self.drag is not None and self.drag["what"][0] == "end":
            self.drag = None
            self._forget_weld()
        if self.drag is not None:
            self.drag["object"].mesh.vertices = self.drag["vertices"]
            self.drag = None
            self.window.snapping.clear()
            self.window._refresh_transform_preview()

    # -- drawing -------------------------------------------------------------

    def draw(self, painter, canvas, lit=None):
        scene = self.window.scene
        editing = self.editing()  # a model made from a line shows that line only while it is edited
        lines = [obj for obj in scene.objects.values()
                 if obj.spline is not None and (is_flat(obj) or obj is editing)]
        if not lines:
            return
        hidden, matrices = hidden_object_ids(scene), _world_matrices(scene)
        frozen = frozen_object_ids(scene) if self.window.gray_frozen else set()
        width, height = _size(canvas)
        camera = _camera(canvas.state, width, height)
        for obj in lines:
            if obj.id in hidden:
                continue
            chosen = obj.id in scene.selected_object_ids and canvas.state.overlays_visible
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(canvas._view_color(*(_CHOSEN if chosen else _FROZEN if obj.id in frozen else _COLOR)), 2.2 if chosen else 1.6))
            for line in curves(obj.mesh.vertices, obj.spline):
                spots, _depths, usable = _project_vertices(line.points, matrices[obj.id], camera, width, height)
                if usable.all():
                    painter.drawPolyline(QPolygonF([QPointF(*spot) for spot in spots.tolist()]))
                else:
                    for index in np.flatnonzero(usable[:-1] & usable[1:]):
                        painter.drawLine(QPointF(*spots[index]), QPointF(*spots[index + 1]))
        if editing is not None and editing.id not in hidden:
            self._draw_points(painter, canvas, editing, lit)

    def _draw_points(self, painter, canvas, obj, lit):
        spots, selected = self._screen(canvas, obj, obj.mesh.vertices), set(self.numbers())
        for number, side in self._handles(obj):
            knot, grip = spots[3 * number], spots[3 * number + side]
            if knot and grip:
                painter.setPen(QPen(_GRIP, 1.4))
                painter.drawLine(QPointF(*knot), QPointF(*grip))
                painter.setPen(QPen(_DARK, 1.4))
                painter.setBrush(_LIT if lit == ("handle", number, side) else _GRIP)
                painter.drawEllipse(QPointF(*grip), 5, 5)
        firsts = {part[0] for part in parts_of(obj.spline)}
        for number, spot in enumerate(spots[::3]):
            if spot is None:
                continue
            size = 5.0 if number in selected or lit == ("point", number) else 3.5
            painter.setPen(QPen(_DARK, 1.4))
            painter.setBrush(_LIT if lit == ("point", number) else QColor(*_CHOSEN) if number in selected
                             else QColor("#e6f7f7"))
            painter.drawRect(QRectF(spot[0] - size, spot[1] - size, 2 * size, 2 * size))
            if number in firsts:  # where the line starts, as 3ds Max marks it
                painter.setPen(QPen(QColor("#ffb347"), 1.6))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(QRectF(spot[0] - size - 3, spot[1] - size - 3, 2 * size + 6, 2 * size + 6))
        if self.clicking == "weld":
            self._draw_weld(painter, canvas, lit)
        if lit and lit[0] == "trim" and lit[1] in self.window.scene.objects:
            self._draw_trim(painter, canvas, lit)
        if lit and lit[0] == "add":
            place = place_on(obj.mesh.vertices, obj.spline, lit[1], lit[2])
            spot = self._screen(canvas, obj, [place])[0] if place is not None else None
            if spot:
                painter.setPen(QPen(_DARK, 1.4))
                painter.setBrush(_LIT)
                painter.drawEllipse(QPointF(*spot), 6, 6)

    def _draw_weld(self, painter, canvas, lit):
        """A ring around every end that can be joined, and the way to the other end while dragging."""
        first, over, at = (self.welding[key] for key in ("first", "over", "at"))
        ends = {end: QPointF(*spot) for end, spot, _place in self._ends(canvas)}
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if first in ends and (over in ends or at is not None and self.drag and self.drag["canvas"] is canvas):
            painter.setPen(QPen(_LIT, 2.0, Qt.PenStyle.DashLine))
            painter.drawLine(ends[first], ends[over] if over in ends else at)
        for end, spot in ends.items():
            bright = end in (first, over) or lit is not None and lit[0] == "end" and end == lit[1:]
            painter.setPen(QPen(_LIT if bright else QColor("#ffb347"), 3.0 if bright else 2.0))
            painter.drawEllipse(spot, 9, 9) if bright else painter.drawEllipse(spot, 7, 7)

    def _draw_trim(self, painter, canvas, lit):
        """The piece that a click removes, in red."""
        obj = self.window.scene.objects[lit[1]]
        try:
            spots = self._screen(canvas, obj, piece_line(obj.mesh.vertices, obj.spline, *self._trimmed(*lit[1:])))
        except (ValueError, IndexError):  # it crosses nothing
            return
        painter.setPen(QPen(_GONE, 4.0))
        for first, second in zip(spots, spots[1:]):
            if first and second:
                painter.drawLine(QPointF(*first), QPointF(*second))

    def tip(self, what) -> str:
        return {"trim": TRIM_TIP, "end": "Drag this end onto another one to join them",
                "add": "Click to add a point here",
                "point": "Drag to move this point. The arrows move it in one direction",
                "handle": "Drag to bend the line. Hold Shift to bend one side only"}[what[0]]


class LinePanel(QWidget):
    """The Line box in the Modify tab."""

    def __init__(self, window):
        super().__init__()
        self.window, tools = window, window.line_tools
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)

        def button(text, tip, action):
            made = QPushButton(text)
            made.setToolTip(tip)
            made.clicked.connect(lambda _checked=False: (action(), self.refresh()))
            return made

        self.points = button("Edit Points", "Show the points of the line, to select and drag them", tools.toggle_points)
        self.points.setCheckable(True)
        layout.addWidget(self.points)
        grid = QGridLayout()
        self.types = {}
        for index, (kind, label, tip) in enumerate(POINT_TYPES):
            self.types[kind] = button(label, tip, lambda chosen=kind: tools.set_type(chosen))
            self.types[kind].setCheckable(True)
            grid.addWidget(self.types[kind], index // 2, index % 2)
        self.add = button("Add Point", "Click on the line to add points. It keeps its form", tools.toggle_adding)
        self.add.setCheckable(True)
        self.delete = button("Delete Point", "Remove the selected points", tools.delete_points)
        grid.addWidget(self.add, 2, 0)
        grid.addWidget(self.delete, 2, 1)
        self.fillet = button("Fillet", "Round off the selected corners by dragging an orange square in the view",
                             tools.toggle_fillet)
        self.fillet.setCheckable(True)
        self.close_line = button("Close Line", "Join the last point to the first, or open the line there",
                                 tools.toggle_closed)
        self.break_line = button("Break", BREAK_TIP, tools.break_points)
        self.trim = button("Trim", TRIM_TIP, tools.toggle_trimming)
        self.trim.setCheckable(True)
        self.weld = button("Weld", WELD_TIP, tools.toggle_welding)
        self.weld.setCheckable(True)
        self.weld_touching = button("Weld Touching", TOUCHING_TIP, tools.weld_touching)
        for index, made in enumerate((self.fillet, self.close_line, self.break_line, self.trim, self.weld,
                                      self.weld_touching)):
            grid.addWidget(made, 3 + index // 2, index % 2)
        layout.addLayout(grid)
        row = QHBoxLayout()
        row.addWidget(QLabel("Steps"))
        self.steps = QSpinBox()
        self.steps.setRange(0, MAX_STEPS)
        self.steps.setKeyboardTracking(False)
        self.steps.setToolTip("How many pieces a curve gets between two points. More looks rounder")
        self.steps.valueChanged.connect(tools.set_steps)
        row.addWidget(self.steps, 1)
        layout.addLayout(row)
        self.extrude = button("Extrude", "Give the line a height by dragging an arrow in the view",
                              lambda: window.drag_tools.toggle("raise"))
        self.extrude.setCheckable(True)
        self.to_poly = button("Convert to Editable Poly", "Drop the line and keep its model, or the filled shape of a flat closed line, "
                              "so you can edit its polygons, edges and vertices", tools.to_poly)
        self.lathe = button("Lathe", "Spin the line around an axis, for vases, glasses and table legs",
                            lambda: window.drag_tools.toggle("lathe"))
        self.lathe.setCheckable(True)
        self.sweep = button("Sweep", "Run a shape along the line, for pipes, railings, frames and trim",
                            lambda: window.drag_tools.toggle("sweep"))
        self.sweep.setCheckable(True)
        self.loft = button("Loft", "Stretch a surface over several shapes along the line, for vases, sleeves and car parts",
                           lambda: window.drag_tools.toggle("loft"))
        self.loft.setCheckable(True)
        makers = QGridLayout()
        for index, made in enumerate((self.extrude, self.lathe, self.sweep, self.loft)):
            makers.addWidget(made, index // 2, index % 2)
        layout.addLayout(makers)
        layout.addWidget(self.to_poly)
        self.refresh()

    def refresh(self):
        tools = self.window.line_tools
        obj, editing, numbers = tools.chosen(), tools.editing(), tools.numbers()
        self.note.setText(
            "Select a line or a line shape, such as a circle, to change it." if obj is None else
            "Click Edit Points, then drag the points." if editing is None else
            "Click a point to choose how the line bends there." if not numbers else
            f"{len(numbers)} of {len(obj.spline['types'])} points selected.")
        if obj is not None and ends_stay_open(obj):
            self.note.setText(self.note.text() + " A line crosses itself or another one, so the ends of the model stay open.")
        if obj is not None and crosses_axis(obj):
            self.note.setText(self.note.text() + " The line runs across the Lathe axis, so the model goes through "
                              "itself. Drag the Axis square, or use Align.")
        if obj is not None and too_wide(obj):
            self.note.setText(self.note.text() + " The Sweep section is too wide for a bend, so the model folds over "
                              "itself there. Drag the Size square to make it thinner, or make the bend wider.")
        if obj is not None and loft_too_wide(obj):
            self.note.setText(self.note.text() + " A Loft shape is too wide for a bend, so the model folds over "
                              "itself there. Drag its Size square to make it smaller, or make the bend wider.")
        self.extrude.setEnabled(obj is not None)
        self.extrude.setChecked(self.window.drag_tools.tool == "raise")
        self.lathe.setEnabled(obj is not None)
        self.lathe.setChecked(self.window.drag_tools.tool == "lathe")
        self.sweep.setEnabled(obj is not None)
        self.sweep.setChecked(self.window.drag_tools.tool == "sweep")
        self.loft.setEnabled(obj is not None)
        self.loft.setChecked(self.window.drag_tools.tool == "loft")
        self.to_poly.setEnabled(obj is not None and (obj.spline["closed"] or not is_flat(obj)))
        self.points.setEnabled(obj is not None)
        self.points.setChecked(editing is not None)
        for kind, made in self.types.items():
            made.setEnabled(bool(numbers))
            made.setChecked(bool(numbers) and all(obj.spline["types"][item] == kind for item in numbers))
        self.add.setEnabled(obj is not None)
        self.add.setChecked(tools.adding)
        self.delete.setEnabled(bool(numbers))
        self.break_line.setEnabled(tools.can_break())
        self.trim.setEnabled(obj is not None)
        self.trim.setChecked(tools.trimming)
        self.weld.setEnabled(obj is not None)
        self.weld.setChecked(tools.clicking == "weld")
        self.weld_touching.setEnabled(editing is not None)
        self.fillet.setEnabled(obj is not None)
        self.fillet.setChecked(self.window.drag_tools.tool == "fillet")
        self.close_line.setEnabled(obj is not None)
        self.close_line.setText("Open Line" if tools.is_closed() else "Close Line")
        self.steps.setEnabled(obj is not None)
        if obj is not None:
            blocked = self.steps.blockSignals(True)
            self.steps.setValue(obj.spline["steps"])
            self.steps.blockSignals(blocked)
