# SPDX-License-Identifier: GPL-2.0-or-later
"""Draw starter shapes by dragging in a view, and resize them by dragging their sides.

Both only show a preview while the mouse is busy. The scene changes once, as one
undo step, when the shape is finished.
"""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QPen, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFontComboBox, QFormLayout, QLabel, QLineEdit, QPushButton, QSpinBox,
    QVBoxLayout, QWidget,
)

from .doors_windows import slide_handle
from .light_tools import LightPen
from .lights import KINDS as LIGHTS
from .line_drawing import LinePen
from .pivots import pivot_matrix
from .scene import Scene
from .railings import railing_line
from .roof_tools import RoofPen, draw_faces, pitched, roof_handles, roof_settings
from .roofs import roof_line
from .stair_tools import railing_handles, railing_settings, step_note
from .stairs import count_for
from .wall_tools import OpeningPen, slide, wall_handles, wall_settings
from .walls import slide_opening, wall_line, wall_of
from .shapes import LINE_SHAPES, OPENINGS, SHAPES, STAIRS, default_settings, fitted_settings, shape_name, size_handles
from .line_shapes import text_width
from .splines import curves
from .viewport_render import (
    _transform_point, drawing_point, object_world_matrix, project_world_point, view_axes,
)

_START = 4.0  # pixels of travel before a drag counts
_SMALLEST = 0.001
# The second size of each shape: (setting, what to tell the user)
_SECOND = {"box": ("height", "height"), "cylinder": ("height", "height"), "cone": ("height", "height"),
           "capsule": ("height", "height"), "torus": ("minor_radius", "tube thickness"),
           "tube": ("height", "height"), "pyramid": ("height", "height"), "prism": ("height", "height"),
           "wedge": ("height", "height"), "rounded_box": ("height", "height"), "arc": ("radius", "bend"),
           "star": ("inner_radius", "inner corners"), "helix": ("height", "height"),
           **{kind: ("height", "height") for kind in STAIRS}}
_CORNERED = ("box", "plane", "rectangle", "pyramid", "prism", "wedge", "rounded_box",
             "ellipse", "straight_stairs", "l_stairs", "u_stairs")  # drawn from corner to corner
_LATER = ("corner_radius", "top_radius", "inner_radius", "rounding", "tip_rounding", "inner_rounding", "flight", "thickness",
          "stringer_depth", "stringer_width", "rail_height")  # not set by drawing
_FLAT = ("torus", "arc", "star")  # their second size is not a height
_FIRST = {"box": "base", "plane": "sheet", "torus": "ring", "pyramid": "base", "prism": "base",
          "wedge": "base", "rounded_box": "base", "rectangle": "corners", "circle": "radius",
          "arc": "line from end to end", "ellipse": "corners around it", "polygon": "radius", "star": "tips",
          "helix": "bottom circle", "text": "size from its middle", "spiral_stairs": "circle from its middle",
          **{kind: "floor it covers" for kind in ("straight_stairs", "l_stairs", "u_stairs")}}
# Turns that make a shape stand on the drawing plane of a flat view.
_TURNS = {"front": (90.0, 0.0, 0.0), "back": (90.0, 0.0, 180.0), "left": (90.0, 0.0, -90.0),
          "right": (90.0, 0.0, 90.0), "bottom": (0.0, 180.0, 0.0)}


def drawing_frame(state):
    """Return (right, up, toward the viewer, rotation) of the plane shapes are drawn on."""
    if state.view_type in ("perspective", "top"):
        return (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (0.0, 0.0, 0.0)
    right, up, forward = view_axes(state)
    return right, up, tuple(-value for value in forward), _TURNS[state.view_type]


def _size(canvas):
    return max(1, canvas.width()), max(1, canvas.height())


def _travel_along(canvas, origin, direction, start: QPointF, now: QPointF) -> float | None:
    """Turn a mouse move into meters along a world direction, or ``None`` if it points at the viewer."""
    size = _size(canvas)
    step = canvas.state.distance / 100.0
    first = project_world_point(canvas.state, *size, origin)
    second = project_world_point(canvas.state, *size, tuple(origin[i] + step * direction[i] for i in range(3)))
    right = view_axes(canvas.state)[0]
    flat = project_world_point(canvas.state, *size, tuple(origin[i] + step * right[i] for i in range(3)))
    if first is None or second is None or flat is None:
        return None
    x, y = second[0][0] - first[0][0], second[0][1] - first[0][1]
    full = math.hypot(flat[0][0] - first[0][0], flat[0][1] - first[0][1])
    if math.hypot(x, y) < 0.16 * full:
        return None
    return step * ((now.x() - start.x()) * x + (now.y() - start.y()) * y) / (x * x + y * y)


class ShapeDrawing:
    """One per window. Press and drag the first size, then move and click for the second."""

    def __init__(self, window):
        self.window = window
        self.kind = None
        self.pen = LinePen(self)
        self.placing = OpeningPen(self)
        self.lighting = LightPen(self)
        self.roofing = RoofPen(self)
        self._reset()

    def _reset(self):
        self.canvas = None
        self.settings = None
        self.position = (0.0, 0.0, 0.0)
        self.second = False  # waiting for the click that sets the second size
        self._press = self._pivot = QPointF()
        self._anchor = (0.0, 0.0)
        self._base = (0.0, 0.0)
        self._chord = None  # both ends of an arc

    @property
    def active(self) -> bool:
        return self.kind is not None

    @property
    def shape(self):
        """The starter shape that is drawn. A roof starts as a rectangle."""
        return "rectangle" if self.kind == "roof" else self.kind

    @property
    def clicked(self):
        """What places doors, windows or lights with a click, or ``None`` for shapes that are drawn."""
        return self.placing if self.kind in OPENINGS else self.lighting if self.kind in LIGHTS else None

    @property
    def penned(self) -> bool:
        """Whether points are clicked one by one."""
        return self.kind in ("line", "wall", "railing")

    def start(self, kind: str):
        window = self.window
        window._leave_view_tools()
        if kind in LIGHTS and window.light_tools.shown is False:
            window.scene_lights_action.setChecked(True)  # or the new light would seem to do nothing
        if kind == "text":
            settings = self._first_settings(kind)
            if not settings["text"].strip():
                window.report_error("Type the words in the Text box below the buttons first.")
                return
            try:
                text_width(settings)
            except ValueError as exc:
                window.report_error(str(exc))
                return
        self.kind = kind
        self.pen.reset()
        self.placing.reset()
        self.lighting.reset()
        self.roofing.reset()
        self._reset()
        for canvas in window._canvases.values():
            canvas.setCursor(Qt.CursorShape.CrossCursor)
            canvas.update()
        window._refresh_tool_row()
        window.statusBar().showMessage(self.hint())

    def _first_settings(self, kind: str) -> dict:
        found = default_settings("rectangle" if kind == "roof" else kind)
        if kind == "text":
            found.update(text=self.window.line_text.text(), font=self.window.line_font.currentFont().family())
        elif kind in STAIRS:
            found.update(self.window.stair_box.stair_settings(kind))
        return found

    def stop(self):
        """End drawing. A line that already has two points is kept."""
        if self.kind is None:
            return
        self.kind = None
        if self.pen.points:
            self.pen.end()
        self.pen.reset()
        self.placing.reset()
        self.lighting.reset()
        self.roofing.reset()
        self._reset()
        self.window.snapping.clear()
        for canvas in self.window._canvases.values():
            canvas.unsetCursor()
            canvas.update()
        self.window._refresh_tool_row()
        self.window.statusBar().clearMessage()

    def step_back(self, *, drop: bool = True):
        """Escape or a right click drops the unfinished shape first, then ends drawing.

        With ``drop`` off, as for a right click, a line keeps the points it has.
        """
        if self.penned and self.pen.points:
            if drop:
                self.pen.reset()
                self.pen._tell()
            else:
                self.pen.end()
        elif self.canvas is not None:
            self._reset()
            self._show()
        else:
            self.stop()

    def hint(self) -> str:
        if self.penned:
            return self.pen.hint()
        if self.clicked:
            return self.clicked.hint()
        if self.kind == "roof":
            return "Roof: click a room to put a roof on it, or drag from corner to corner beside it"
        name = shape_name(self.kind)
        if self.second:
            return f"{name}: move the mouse to set the {_SECOND[self.kind][1]}, then click"
        where = "the Perspective or Top view" if self.kind in STAIRS else "any view"
        return f"{name}: press and drag the {_FIRST.get(self.kind, 'width')} in {where}"

    # -- mouse; positions are view pixels ----------------------------------

    def press(self, canvas, point: QPointF, *, square: bool = False, straight: bool = False):
        if self.penned:
            self.pen.press(canvas, point, square=square, straight=straight)
            return
        if self.clicked:
            self.clicked.press(canvas, point)
            return
        if self.second and canvas is self.canvas:
            self.move(canvas, point, square=square)
            self._finish()
            return
        if self.kind == "roof" and self.roofing.press(canvas, point):
            return
        if (self.kind in STAIRS or self.kind == "roof") and canvas.state.view_type not in ("perspective", "top"):
            self.window.statusBar().showMessage(f"Draw {'roofs' if self.kind == 'roof' else 'stairs'} in the Perspective or Top view.", 6000)
            return
        spot = self._spot(canvas, point)
        self._reset()
        if spot is None:
            self.window.statusBar().showMessage("Start on the floor grid, below the horizon.", 5000)
            return
        self.canvas, self._press, self._anchor = canvas, point, spot

    def move(self, canvas, point: QPointF, *, square: bool = False, straight: bool = False):
        if self.penned:
            self.pen.move(canvas, point, square=square, straight=straight)
            return
        if self.clicked:
            self.clicked.move(canvas, point)
            return
        if self.kind == "roof" and self.canvas is None:
            self.roofing.move(canvas, point)
        if self.canvas is None and self.window.snap_toggle.isChecked():  # show where the shape would start
            before = self.window.snapping.shown
            if self.window.snapping.target(canvas, point) != before:
                self._show()
        if canvas is not self.canvas:
            return
        try:
            changed = self._measure_second(point) if self.second else self._measure_first(point, square)
        except ValueError:
            return
        if changed:
            self._show()

    def release(self, canvas, point: QPointF, *, square: bool = False, straight: bool = False):
        if self.penned:
            self.pen.release(canvas, point, square=square, straight=straight)
            return
        if self.clicked or self.kind is None:
            return
        if canvas is not self.canvas or self.second:
            return
        self.move(canvas, point, square=square)
        if self.settings is None:  # only a click
            self._reset()
            self.window.statusBar().showMessage(self.hint(), 5000)
        elif self.kind in _SECOND:
            self.second, self._pivot = True, point
            self.window.statusBar().showMessage(self.hint())
        else:
            self._finish()
        self._show()

    def _spot(self, canvas, point):
        """Return where the pointer meets the drawing plane, along its right and up directions."""
        right, up, normal, _turn = drawing_frame(canvas.state)
        target = self.window.snapping.target(canvas, point)  # its shadow on the plane, as the base lies there
        world = target.point if target else drawing_point(
            canvas.state, *_size(canvas), point.x(), point.y(), normal)
        if world is None:
            return None
        spot = [sum(world[i] * axis[i] for i in range(3)) for axis in (right, up)]
        if self.window.snap_toggle.isChecked() and target is None:
            spot = [self.window.snapping.step(value) for value in spot]
        return tuple(spot)

    def _measure_first(self, point, square) -> bool:
        travel = point - self._press
        if self.settings is None and math.hypot(travel.x(), travel.y()) < _START:
            return False
        spot = self._spot(self.canvas, point)
        if spot is None:
            return False
        dx, dy = spot[0] - self._anchor[0], spot[1] - self._anchor[1]
        settings = self._first_settings(self.kind)
        if self.kind == "arc":
            if math.hypot(dx, dy) <= _SMALLEST:
                return False
            self._chord = (self._anchor, spot)
            self._bend_arc(0.0)
            return True
        if self.shape in _CORNERED:
            if square:
                side = max(abs(dx), abs(dy))
                dx, dy = math.copysign(side, dx), math.copysign(side, dy)
            settings["width"], settings["depth"] = max(_SMALLEST, abs(dx)), max(_SMALLEST, abs(dy))
            self._base = (self._anchor[0] + dx / 2, self._anchor[1] + dy / 2)
        elif self.kind == "text":  # the words reach as far as the mouse
            self._base = self._anchor
            settings["size"] = max(_SMALLEST, 2.0 * abs(dy), 2.0 * abs(dx) / text_width(settings))
        else:
            radius = max(_SMALLEST, math.hypot(dx, dy))
            settings["major_radius" if self.kind == "torus" else "radius"] = radius
            self._base = self._anchor
            if self.kind == "torus":
                settings["minor_radius"] = radius * 0.1
            elif self.kind == "tube":
                settings["inner_radius"] = radius * 0.8
            elif self.kind == "star":
                settings["inner_radius"] = radius * 0.5
            elif self.kind == "spiral_stairs":
                settings["flight"] = max(0.5 * radius, radius - 0.1)
            elif self.kind == "helix":
                settings["top_radius"] = radius
        if self.kind in _SECOND and self.kind not in _FLAT:
            settings["height"] = _SMALLEST
        self._apply(settings, 0.0 if self.kind != "capsule" else 2 * settings["radius"])
        return True

    def _bend_arc(self, bend: float):
        """An arc between both ends whose middle lies ``bend`` to the left of the straight line."""
        (ax, ay), (bx, by) = self._chord
        length = math.hypot(bx - ax, by - ay)
        bend = math.copysign(min(max(abs(bend), length / 400.0), 100.0 * length), bend)
        radius = (length * length / 4.0 + bend * bend) / (2.0 * abs(bend))
        left = (-(by - ay) / length, (bx - ax) / length)
        away = bend - math.copysign(radius, bend)  # from the middle of the straight line to the center
        self._base = ((ax + bx) / 2 + left[0] * away, (ay + by) / 2 + left[1] * away)
        ends = [math.degrees(math.atan2(y - self._base[1], x - self._base[0])) % 360.0
                for x, y in (self._chord if bend < 0.0 else self._chord[::-1])]
        self._apply({"radius": radius, "start": ends[0], "end": ends[1]}, 0.0)

    def _measure_second(self, point) -> bool:
        if self.kind == "arc":
            spot = self._spot(self.canvas, point)
            if spot is None:
                return False
            (ax, ay), (bx, by) = self._chord
            self._bend_arc(((bx - ax) * (spot[1] - ay) - (by - ay) * (spot[0] - ax)) / math.hypot(bx - ax, by - ay))
            return True
        if self.kind == "star":
            spot = self._spot(self.canvas, point)
            if spot is None:
                return False
            away = math.hypot(spot[0] - self._base[0], spot[1] - self._base[1])
            self._apply({**self.settings, "inner_radius": max(_SMALLEST, away)}, 0.0)
            return True
        right, up, normal, _turn = drawing_frame(self.canvas.state)
        base = tuple(right[i] * self._base[0] + up[i] * self._base[1] for i in range(3))
        upward = QPointF(0.0, self._pivot.y() - point.y())
        amount = _travel_along(self.canvas, base, normal, self._pivot, point) if self.kind != "torus" else None
        target = self.window.snapping.target(self.canvas, point) if amount is not None else None
        if amount is None:  # the plane faces the viewer, or this size has no direction: use up and down
            toward = _travel_along(self.canvas, base, view_axes(self.canvas.state)[1], QPointF(),
                                   QPointF(0.0, -upward.y()))
            amount = toward or 0.0
        if target is not None:  # as high as that spot
            amount = sum(target.point[i] * normal[i] for i in range(3))
        elif self.window.snap_toggle.isChecked():
            amount = self.window.snapping.step(amount)
        settings = dict(self.settings)
        if self.kind == "torus":
            settings["minor_radius"] = max(_SMALLEST, 0.1 * settings["major_radius"] + amount)
            self._apply(settings, 0.0)
            return True
        lowest = 2 * settings["radius"] if self.kind == "capsule" else _SMALLEST
        settings["height"] = max(lowest, abs(amount))
        if self.kind in STAIRS:
            settings["steps"] = count_for(settings["height"])
        if self.kind == "rounded_box":
            settings["rounding"] = 0.1 * min(settings[key] for key in ("width", "depth", "height"))
        self._apply(settings, math.copysign(settings["height"], amount))
        return True

    def _apply(self, settings, rise: float):
        """Keep the settings; ``rise`` lifts the middle so the base stays on the plane."""
        self.settings = fitted_settings(self.shape, settings)
        right, up, normal, _turn = drawing_frame(self.canvas.state)
        self.position = tuple(right[i] * self._base[0] + up[i] * self._base[1] + normal[i] * rise / 2
                              for i in range(3))

    def _finish(self):
        kind, settings, position = self.kind, self.settings, self.position
        too_flat = kind in _SECOND and kind not in _FLAT and settings["height"] <= _SMALLEST
        if too_flat:
            self.window.statusBar().showMessage(self.hint(), 5000)
            return
        turn = drawing_frame(self.canvas.state)[3]
        self._reset()
        name, generated = self.window._new_shape_name(kind)
        result = self.window._run("create_shape", {
            "kind": "rectangle" if kind == "roof" else kind, "name": name, "settings": settings, "position": position,
            "rotation_degrees": turn, **({"roof": self.window.roof_box.settings()} if kind == "roof" else {})})
        if result and generated:
            self.window._advance_shape_name(kind)
        self._show()
        if result:
            self.placed()

    def placed(self):
        """One is finished. Unless several are wanted, the mouse selects again, so a drag draws a selection box."""
        if not self.window.draw_several.isChecked():
            self.stop()

    def _show(self):
        for canvas in self.window._canvases.values():
            canvas.update()

    # -- preview -----------------------------------------------------------

    def readout(self) -> str:
        if self.penned:
            return self.pen.readout()
        if self.settings is None:
            return ""
        factor = self.window._unit_to_meters(self.window.display_unit)
        second = _SECOND.get(self.kind, ("",))[0]
        keys = [setting for setting in SHAPES[self.shape] if setting.is_length
                and (self.second if setting.key == second else setting.key not in _LATER)]
        return "   ".join(f"{item.label} {self.settings[item.key] / factor:.2f}" for item in keys) + (
            f" {self.window.display_unit}")

    def draw(self, painter, canvas):
        if self.penned:
            self.pen.draw(painter, canvas)
            return
        if self.clicked:
            self.clicked.draw(painter, canvas)
            return
        if self.settings is None:
            if self.kind == "roof":
                self.roofing.draw(painter, canvas)
            return
        if self.kind == "roof":
            scene = _preview_scene("rectangle", self.settings)
            item, shown = next(iter(scene.objects.items()))
            try:
                roof_line(scene, item, **self.window.roof_box.settings())
            except ValueError:  # still too small
                return
            mesh = shown.shown_mesh()
            draw_faces(painter, canvas, (np.array(mesh.vertices) + self.position).tolist(), mesh.faces)
            return
        light = dict(self.settings)  # fewer sides keep the preview quick
        for key, most in (("segments", 24), ("rings", 10), ("major_segments", 32), ("minor_segments", 8),
                          ("hemisphere_rings", 4)):
            if key in light:
                light[key] = min(light[key], most)
        try:
            shown = next(iter(_preview_scene(self.kind, light).objects.values()))
        except ValueError:  # a font without these letters; finishing says so
            return
        right, up, normal, _turn = drawing_frame(self.canvas.state)

        def seen(vertices):
            for vertex in vertices:
                spot = project_world_point(canvas.state, *_size(canvas), tuple(
                    self.position[i] + vertex[0] * right[i] + vertex[1] * up[i] + vertex[2] * normal[i]
                    for i in range(3)))
                yield QPointF(*spot[0]) if spot else None

        if self.kind in LINE_SHAPES:
            painter.setPen(QPen(QColor("#ffe14d"), 2.0))
            for line in curves(shown.mesh.vertices, shown.spline):
                points = list(seen(line.points.tolist()))
                for first, second in zip(points, points[1:]):
                    if first is not None and second is not None:
                        painter.drawLine(first, second)
            return
        points = list(seen(shown.mesh.vertices))
        painter.setPen(QPen(QColor("#ffe14d"), 1.2))
        painter.setBrush(QColor(57, 201, 183, 38))
        for face in shown.mesh.faces:
            corners = [points[index] for index in face]
            if None not in corners:
                painter.drawPolygon(QPolygonF(corners))


def _preview_scene(kind, settings) -> Scene:
    scene = Scene()
    scene.add_shape(kind, "Preview", settings)
    return scene


# What a drag can change, to put it back.
_KEPT = ("mesh", "shape", "position", "rotation_degrees", "scale", "parent_id", "pivot", "spline", "modifiers", "opening")


def upright_settings(obj) -> dict | None:
    """The settings of a wall, railing or roof."""
    return wall_settings(obj) or railing_settings(obj) or roof_settings(obj)


def _maker(obj):
    """(what the settings of a wall, railing or roof change through, the operation, its squares)."""
    if wall_settings(obj):
        return wall_line, "wall_spline", wall_handles
    if railing_settings(obj):
        return railing_line, "railing_spline", railing_handles
    return roof_line, "roof_spline", roof_handles


class ShapeSizer:
    """Drag the sides of a finished starter shape to resize it."""

    def __init__(self, window):
        self.window = window
        self.on = False
        self._known = (None, None, None, None)
        self.drag = None

    def settings(self):
        """Return (kind, settings) of the selected shape, or ``None`` when it cannot be resized."""
        scene = self.window.scene
        obj = scene.objects.get(scene.active_object_id)
        if obj is None or obj.shape is None or scene.selection_mode != "object" or obj.id not in scene.selected_object_ids:
            return None
        if self._known[0] is not obj.shape or self._known[1] is not obj.mesh or self._known[2] is not obj.mesh.vertices:
            self._known = (obj.shape, obj.mesh, obj.mesh.vertices, scene.shape_settings(obj.id))
        return self._known[3]

    def _wall(self):
        """The selected object when it is a wall, railing or roof."""
        scene = self.window.scene
        obj = scene.objects.get(scene.active_object_id)
        if obj is None or scene.selection_mode != "object" or obj.id not in scene.selected_object_ids:
            return None
        return obj if upright_settings(obj) is not None else None

    def shown(self):
        """Like ``settings``, with those of a wall, railing or roof."""
        found, wall = self.settings(), self._wall()
        if wall is None:
            return found
        return (found[0] if found else "wall", {**upright_settings(wall), **(found[1] if found else {})})

    def caption(self, handle) -> str:
        """The label beside a square."""
        kind, values = self.shown()
        window = self.window
        if handle.key == "slide":
            return handle.label
        value = values[handle.key]
        if handle.key == "ridge" or handle.key == "open" and kind.startswith("sliding"):
            return f"{handle.label} {value:.0f} %"
        if handle.key in ("open", "pitch"):
            return f"{handle.label} {value:.0f}\u00b0"
        return f"{handle.label} {value / window._unit_to_meters(window.display_unit):.2f} {window.display_unit}"

    def toggle(self):
        turn_on = not self.on
        self.window._leave_view_tools()
        self.on = turn_on

    def handles(self, canvas):
        """Return [(handle, screen spot, world direction)] for every size in sight."""
        if not self.on or self.shown() is None:
            return []
        scene, shown, wall = self.window.scene, self.settings(), self._wall()
        obj = scene.objects[scene.active_object_id]
        world = np.array(object_world_matrix(scene, obj.id))
        squares = list(size_handles(*shown)) if shown else []
        if shown and shown[0] in OPENINGS and wall_of(scene, obj):
            squares.append(slide_handle(shown[1]))
        items = [((world @ pivot_matrix(obj)).tolist(), handle) for handle in squares]
        if wall:
            known = {handle.key for handle in squares}  # a helix has a height of its own
            items += [(world.tolist(), handle) for handle in
                      _maker(wall)[2](wall) if handle.key not in known]
        found = []
        for matrix, handle in items:
            world = _transform_point(matrix, handle.place)
            spot = project_world_point(canvas.state, *_size(canvas), world)
            direction = tuple(sum(matrix[row][column] * handle.direction[column] for column in range(3))
                              for row in range(3))
            if spot is not None and _travel_along(canvas, world, direction, QPointF(), QPointF(1, 1)) is not None:
                found.append((handle, spot[0], world, direction))
        return found

    def begin(self, canvas, key: str, point: QPointF) -> bool:
        window = self.window
        obj = window.scene.objects[window.scene.active_object_id]
        if obj.id in window.scene.protected_components:
            window.statusBar().showMessage("This object is protected.", 3500)
            return False
        handle, _spot, world, direction = next(item for item in self.handles(canvas) if item[0].key == key)
        self.drag = {"canvas": canvas, "handle": handle, "world": world, "direction": direction, "start": point,
                     "object": obj, "before": {name: getattr(obj, name) for name in _KEPT}, "settings": self.shown()[1],
                     "dirty": window.dirty, "new": None,
                     "targets": window.snapping.others([obj.id]) if window.snap_toggle.isChecked() else None}
        return True

    def move(self, point: QPointF):
        drag, window = self.drag, self.window
        if drag["handle"].key == "slide":
            self._restore()
            try:
                drag["new"] = slide(window, drag["canvas"], point, drag["object"]) or drag["new"]
                if drag["new"]:
                    slide_opening(window.scene, **drag["new"])
            except ValueError:
                self._restore()
            window._refresh_transform_preview()
            return
        travel = _travel_along(drag["canvas"], drag["world"], drag["direction"], drag["start"], point)
        if travel is None:
            return
        handle = drag["handle"]
        target = window.snapping.target(drag["canvas"], point, drag["targets"]) if drag["targets"] else None
        if target is not None:  # grow until level with that spot
            direction = drag["direction"]
            travel = (sum((target.point[i] - drag["world"][i]) * direction[i] for i in range(3))
                      / sum(part * part for part in direction))
        value = (pitched(drag["settings"]["pitch"], travel * handle.ratio) if handle.key == "pitch" else
                 drag["settings"][handle.key] + travel * handle.ratio)
        if handle.key == "open":
            kind = drag["object"].shape["kind"]
            value = min(max(0.0, value), next(item.high for item in OPENINGS[kind] if item.key == "open"))
            if window.angle_snap.isChecked():
                value = round(value / window.angle_step.value()) * window.angle_step.value()
        elif handle.key == "pitch":
            if window.angle_snap.isChecked():
                value = min(max(1.0, round(value / window.angle_step.value()) * window.angle_step.value()), 80.0)
        elif handle.key == "overhang":
            value = max(0.0, window.snapping.step(value) if target is None and window.snap_toggle.isChecked()
                        and "grid" in window.snapping.kinds() else value)
        else:
            if target is None and window.snap_toggle.isChecked() and "grid" in window.snapping.kinds():
                value = max(window.snap_spacing.value(), window.snapping.step(value))
            value = max(_SMALLEST, value)
        self._restore()
        try:
            if self._for_wall(handle.key):
                _maker(drag["object"])[0](window.scene, drag["object"].id, **{handle.key: value})
            else:
                window.scene.set_shape(drag["object"].id, {handle.key: value})
        except ValueError:
            return
        drag["new"] = value
        window._refresh_transform_preview()

    def _for_wall(self, key: str) -> bool:
        obj = self.drag["object"]
        return (key in ("height", "thickness", "pitch", "overhang") and upright_settings(obj) is not None
                and not (obj.shape is not None and key in obj.shape["settings"]))

    def _restore(self):
        for name, value in self.drag["before"].items():
            setattr(self.drag["object"], name, value)

    def finish(self):
        drag = self.drag
        self._restore()
        for_wall = self._for_wall(drag["handle"].key)
        self.drag = None
        self.window.snapping.clear()
        if drag["handle"].key == "slide":
            if drag["new"] is not None:
                self.window._run("slide_opening", drag["new"])
        elif for_wall:
            if drag["new"] is not None:
                self.window._run(_maker(drag["object"])[1], {"object_id": drag["object"].id, drag["handle"].key: drag["new"]})
        elif drag["new"] is not None and drag["new"] != drag["settings"][drag["handle"].key]:
            self.window.apply_shape_setting(drag["handle"].key, drag["new"])
        self.window._refresh_transform_preview()

    def cancel(self):
        if self.drag is not None:
            self._restore()
            self.drag = None
            self.window.snapping.clear()
            self.window._refresh_transform_preview()


class ShapeSettingsPanel(QWidget):
    """Size and segment fields for the selected starter shape."""

    def __init__(self, window):
        super().__init__()
        self.window = window
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.form = QFormLayout()
        layout.addLayout(self.form)
        self.separate = QPushButton("Make Leaves Separate")
        self.separate.setToolTip("Turn each door leaf or window sash into an object of its own, linked to the frame, so a "
                                 "script can open it in-world.\nSet the size first: it cannot be changed here afterwards")
        self.separate.clicked.connect(lambda _checked=False: window._run(
            "separate_leaves", {"object_id": window.scene.active_object_id}))
        layout.addWidget(self.separate)
        self.steps = QLabel()
        layout.addWidget(self.steps)
        self.kind = None
        self.fields = {}

    def refresh(self):
        window = self.window
        shown = window.shape_sizer.settings() if window.shape_sizer.drag is None else None
        obj = window.scene.objects.get(window.scene.active_object_id)
        self.separate.setVisible(shown is not None and "leaf" in shown[1])
        self.steps.setVisible(shown is not None and shown[0] in STAIRS)
        if shown is None:
            self._build(None)
            self.note.setText(
                "Select a box, sphere or other starter shape to change its size and segments."
                if obj is None or obj.shape is None else
                "Go back to the Object level to change the size and segments." if window.scene.selection_mode != "object"
                else "This shape was edited by hand, so its starting size and segments are locked. "
                     "Use Scale to resize it.")
            self.note.show()
            return
        self.note.hide()
        kind, settings = shown
        self._build(kind)
        if kind in STAIRS:
            self.steps.setText(step_note(window, settings))
        factor = window._unit_to_meters(window.display_unit)
        for setting in SHAPES[kind]:
            label, field = self.fields[setting.key]
            blocked = field.blockSignals(True)
            if setting.is_flag:
                field.setChecked(settings[setting.key])
            elif setting.choices:
                field.setCurrentIndex(field.findData(settings[setting.key]))
            elif setting.key == "font":
                field.setCurrentFont(QFont(settings["font"]))
            elif setting.is_text:
                field.setText(settings[setting.key])
            elif not setting.is_length:
                field.setValue(settings[setting.key])
            else:
                label.setText(f"{setting.label} ({window.display_unit})")
                field.setRange(max(setting.low, 0.0) / factor, setting.high / factor)
                field.setValue(settings[setting.key] / factor)
            field.blockSignals(blocked)

    def _build(self, kind):
        if kind == self.kind:
            return
        while self.form.rowCount():
            self.form.removeRow(0)
        self.kind, self.fields = kind, {}
        for setting in SHAPES.get(kind, ()):
            if setting.is_flag or setting.is_text:
                field = self._other_field(setting)
                label = QLabel("" if setting.is_flag else setting.label)
                self.form.addRow(label, field)
                self.fields[setting.key] = (label, field)
                continue
            if setting.is_count:
                field = QSpinBox()
                field.setRange(setting.low, setting.high)
            elif setting.is_angle:
                field = QDoubleSpinBox()
                field.setDecimals(1)
                field.setSingleStep(0.5 if setting.key == "turns" else 5.0)
                field.setRange(setting.low, setting.high)
            else:
                field = QDoubleSpinBox()
                field.setDecimals(4)
                field.setSingleStep(0.1)
                field.setRange(0.0, 1e9)
            field.setKeyboardTracking(False)
            field.valueChanged.connect(lambda value, key=setting.key, count=not setting.is_length:
                                       self._changed(key, value, count))
            label = QLabel(setting.label)
            self.form.addRow(label, field)
            self.fields[setting.key] = (label, field)

    def _other_field(self, setting):
        """A box for words, a font or on and off."""
        key = setting.key
        if setting.is_flag:
            field = QCheckBox(setting.label)
            field.toggled.connect(lambda on: self._changed(key, on, True))
        elif setting.choices:
            field = QComboBox()
            for label, value in setting.choices:
                field.addItem(label, value)
            field.activated.connect(lambda _index: self._changed(key, field.currentData(), True))
        elif key == "font":
            field = font_box()
            field.activated.connect(lambda _index: self._changed(key, field.currentFont().family(), True))
        else:
            field = QLineEdit()
            field.setMaxLength(int(setting.high))
            field.editingFinished.connect(lambda: self._typed(key, field.text()))
        return field

    def _typed(self, key, text):
        shown = self.window.shape_sizer.settings()
        if shown is not None and shown[1].get(key) != text:  # also called when the box is only left
            self._changed(key, text, True)

    def _changed(self, key, value, count):
        self.window.apply_shape_setting(
            key, value if count else value * self.window._unit_to_meters(self.window.display_unit))


def font_box() -> QFontComboBox:
    """The fonts of this computer, narrow enough for the side panels."""
    box = QFontComboBox()
    box.setEditable(False)
    box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(8)
    return box


def draw_in_view_box() -> QCheckBox:
    box = QCheckBox("Draw in the view")
    box.setChecked(True)
    box.setToolTip("On: click a shape, then drag in a view to draw it.\n"
                   "Off: the shape appears at once with the dimensions above.")
    return box
