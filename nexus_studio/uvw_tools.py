# SPDX-License-Identifier: GPL-2.0-or-later
"""UVW Map in the window: the orange frame in the 3D views, and its box in the UV / Materials tab.

The math is in uvw_map.py. While the frame shows, it takes the place of the Move, Rotate and Scale
handles; clicks beside it still select.
"""

from __future__ import annotations

import copy
from dataclasses import replace
import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox, QGridLayout, QLabel, QPushButton, QWidget

from .shape_drawing import _START, _size, _travel_along
from .uv_layouts import refusal
from .uv_tools import _button, _column
from .uvw_map import KINDS, MOST_TILES, directions, fits, fitted_to, mapped, new_frame
from .viewport_render import drawing_point, object_world_matrix, project_world_point, view_axes

_COLOR, _LIT, _DARK = QColor("#ff9f43"), QColor("#ffe14d"), QColor("#101820")
_GRAB, _KNOB_AWAY, _LEVEL = 10.0, 26.0, 2.0
_TIPS = {"move": "Drag to move the picture", "turn": "Drag to turn the picture",
         "size": "Drag to make the picture longer or shorter this way", "corner": "Drag to make the picture larger or smaller"}
_HINT = "Drag the orange squares to size the picture, the middle to move it, the round knob to turn it"


def _circle(across: int, high: int, level: float = 0.0, fixed: int = 2):
    spots = []
    for step in range(33):
        spot = [0.0, 0.0, 0.0]
        angle = 2.0 * math.pi * step / 32
        spot[across], spot[high], spot[fixed] = 0.5 * math.cos(angle), 0.5 * math.sin(angle), level
        spots.append(spot)
    return spots


def _box_lines():
    lines = [[(x, y, z) for x, y in ((-.5, -.5), (.5, -.5), (.5, .5), (-.5, .5), (-.5, -.5))] for z in (-.5, .5)]
    return lines + [[(x, y, -.5), (x, y, .5)] for x in (-.5, .5) for y in (-.5, .5)]


_LINES = {"planar": [[(-.5, -.5, 0), (.5, -.5, 0), (.5, .5, 0), (-.5, .5, 0), (-.5, -.5, 0)]],
          "box": _box_lines(),
          "cylindrical": [_circle(0, 1, -.5), _circle(0, 1, .5),
                          *([(x, y, -.5), (x, y, .5)] for x, y in ((.5, 0), (-.5, 0), (0, .5), (0, -.5)))],
          "spherical": [_circle(0, 1), _circle(0, 2, fixed=1), _circle(1, 2, fixed=0)]}


class UvwTools:
    """One per window."""

    def __init__(self, window):
        self.window = window
        self.on = False
        self.drag = None
        self.panel = None

    # -- what it works on ------------------------------------------------------

    def target(self):
        """(object, its selected polygons or ``None`` for all), or ``None``."""
        scene, obj = self.window.scene, self.window.active_object()
        if obj is None or refusal(obj):
            return None
        chosen = (scene.selected_face_indices if scene.selection_mode == "face" and scene.component_object_id == obj.id else ())
        return obj, sorted(set(chosen)) or None

    def frame(self) -> dict | None:
        """The frame of the selection as it looks right now, or ``None`` if it has none yet."""
        if self.drag is not None:
            return self.drag["frame"]
        found = self.target()
        if found is None:
            return None
        obj, chosen = found
        frame = obj.uvw_map
        if frame is None or not fits(frame, obj.mesh) or chosen is not None and frame["faces"] != chosen:
            return None
        return frame

    def shown(self) -> dict | None:
        """The frame to draw and drag."""
        window = self.window
        if (not self.on or window._viewer_morph_reference_preview is not None or window._weight_paint_enabled
                or window.scene.active_object_id not in window.scene.selected_object_ids):
            return None
        frame = self.frame()
        return None if frame is None or frame["kind"] == "face" else frame

    # -- on and off ------------------------------------------------------------

    def set_on(self, wanted: bool):
        wanted = bool(wanted)
        if wanted and not self.on:
            self.window._leave_view_tools()
        changed, self.on = self.on != wanted, wanted
        if changed:
            if not wanted:
                self.cancel()
            for canvas in self.window._canvases.values():
                canvas._edit_gizmos.hover = None
                canvas._edit_gizmos._plain_cursor()
            self.window._refresh_tool_row()  # this also repaints the views
        self.refresh()

    def refresh(self):
        if self.drag is not None and self.window.scene.objects.get(self.drag["object"].id) is not self.drag["object"]:
            self.drag = None
        if self.panel is not None:
            self.panel.refresh()

    # -- buttons ---------------------------------------------------------------

    def _apply(self, frame) -> bool:
        obj = self.window.active_object()
        return self.window._run("apply_uvw_map", {"object_id": obj.id, "frame": frame}) is not None

    def choose(self, kind: str):
        """Lay the picture on in this way, and show the frame."""
        found, frame = self.target(), self.frame()
        if found is None:
            obj = self.window.active_object()
            self.window.report_error("Select a model first." if obj is None else f"{refusal(obj)}.")
            self.refresh()
            return
        if frame is None or frame["kind"] != kind:
            obj, chosen = found
            made = new_frame(obj.mesh, kind, chosen)
            if frame is not None:
                made.update(tile=list(frame["tile"]), flip=list(frame["flip"]), faces=frame["faces"])
                if frame["faces"] is not None and chosen is None:  # the selection is gone, the frame stays on its polygons
                    made.update({key: value for key, value in new_frame(obj.mesh, kind, frame["faces"]).items()
                                 if key in ("center", "axes", "size")})
            if not self._apply(made):
                self.refresh()
                return
        self.set_on(kind != "face")
        obj = self.window.active_object()
        worn = {item or obj.material_id for item in obj.mesh.face_material_ids or [None]}
        pictured = any(self.window.scene.materials[item].texture_maps.get("diffuse") for item in worn
                       if item in self.window.scene.materials)
        self.window.statusBar().showMessage(
            "Now put a picture on it: click Put Picture, in the Material box" if not pictured else
            "Every polygon shows the whole picture" if kind == "face" else _HINT, 12000)

    def change(self, **settings) -> bool:
        frame = self.frame()
        if frame is None or all(frame[name] == value for name, value in settings.items()):
            return False
        return self._apply({**copy.deepcopy(frame), **settings})

    def fit(self):
        """Make the frame just as large as what it lies on."""
        frame = self.frame()
        if frame is not None:
            center, size = fitted_to(self.window.active_object().mesh, frame["axes"], frame["faces"])
            self.change(center=center, size=size)

    def center(self):
        frame = self.frame()
        if frame is not None:
            self.change(center=fitted_to(self.window.active_object().mesh, frame["axes"], frame["faces"])[0])

    def align(self, axis: str):
        """Point the frame along an axis of the object, and fit it."""
        frame = self.frame()
        if frame is not None:
            mesh = self.window.active_object().mesh
            axes = directions(mesh, frame["kind"], frame["faces"], axis)
            center, size = fitted_to(mesh, axes, frame["faces"])
            self.change(axes=axes, center=center, size=size)

    # -- where the frame is on screen --------------------------------------------

    def _place(self, frame):
        """(3x3 matrix, offset): from the frame, where it reaches from -0.5 to 0.5, to the world."""
        world = np.array(object_world_matrix(self.window.scene, self.window.active_object().id), dtype=float)
        inside = np.array(frame["axes"], dtype=float).T * np.array(frame["size"])
        return world[:3, :3] @ inside, world[:3, :3] @ np.array(frame["center"]) + world[:3, 3]

    @staticmethod
    def _screen(canvas, spot):
        seen = project_world_point(canvas.state, *_size(canvas), tuple(map(float, spot)))
        return None if seen is None else QPointF(*seen[0])

    def _handles(self, canvas, frame) -> list:
        """[what, its spot on screen], the first ones on top."""
        matrix, offset = self._place(frame)
        middle = self._screen(canvas, offset)
        if middle is None:
            return []
        flat = frame["kind"] == "planar"
        found = []
        top = self._screen(canvas, matrix @ ((0.0, 0.5, 0.0) if flat else (0.0, -0.5, -0.5)) + offset)
        if top is not None:
            way = top - middle
            length = math.hypot(way.x(), way.y())
            way = way / length if length > 1e-6 else QPointF(0.0, -1.0 if flat else 1.0)
            found.append((("turn",), top + way * _KNOB_AWAY, top))
        if flat:
            for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                spot = self._screen(canvas, matrix @ (0.5 * x, 0.5 * y, 0.0) + offset)
                if spot is not None:
                    found.append((("corner", x, y), spot, None))
        for axis in range(2 if flat else 3):
            for side in (-1, 1):
                local = np.zeros(3)
                local[axis] = 0.5 * side
                spot = self._screen(canvas, matrix @ local + offset)
                if spot is not None and math.hypot(spot.x() - middle.x(), spot.y() - middle.y()) > 14.0:
                    found.append((("size", axis, side), spot, None))
        found.append((("move",), middle, None))
        return found

    def handle_at(self, canvas, point: QPointF):
        frame = self.shown()
        if frame is None:
            return None
        try:
            near = [(math.hypot(spot.x() - point.x(), spot.y() - point.y()), index, what)
                    for index, (what, spot, _root) in enumerate(self._handles(canvas, frame))]
        except (ValueError, KeyError, ArithmeticError):
            return None
        near = [item for item in near if item[0] <= _GRAB]
        return min(near)[2] if near else None

    @staticmethod
    def tip(what) -> str:
        return _TIPS[what[0]]

    # -- mouse -------------------------------------------------------------------

    def press(self, canvas, what, point: QPointF) -> bool:
        window = self.window
        if not window._ensure_editable():
            return False
        obj, frame = window.active_object(), self.frame()
        if obj.id in window.scene.protected_components:
            window.statusBar().showMessage("This object is protected.", 3500)
            return False
        matrix, offset = self._place(frame)
        self.drag = {"canvas": canvas, "what": what, "press": point, "object": obj, "mesh": obj.mesh, "before": frame,
                     "frame": frame, "matrix": matrix, "offset": offset, "moved": False,
                     "spot": self._on_plane(canvas, what, matrix, offset, point)}
        return True

    @staticmethod
    def _on_plane(canvas, what, matrix, offset, point):
        """Where the mouse is on the plane this handle works in: the frame's own one unless it is seen from the side."""
        look = np.array(view_axes(canvas.state)[2])
        normal = np.cross(matrix[:, 0], matrix[:, 1])
        length = float(np.linalg.norm(normal))
        if length < 1e-15 or abs(float(normal @ look)) < 0.15 * length:
            if what[0] == "turn":
                return None
            normal = look
        spot = drawing_point(canvas.state, *_size(canvas), point.x(), point.y(), tuple(map(float, normal)), tuple(map(float, offset)))
        return None if spot is None else np.array(spot)

    def move(self, point: QPointF):
        drag = self.drag
        if drag is None:
            return
        away = point - drag["press"]
        if not drag["moved"] and math.hypot(away.x(), away.y()) < _START:
            return
        try:
            changed = self._dragged(drag, point)
        except (ValueError, ArithmeticError, np.linalg.LinAlgError):
            return
        if changed is None:
            return
        drag["moved"] = True
        drag["frame"] = {**drag["before"], **changed}
        mesh = drag["mesh"]
        name = mesh.active_uv_map
        drag["object"].mesh = replace(mesh, uv_maps={**mesh.uv_maps, name: mapped(mesh, drag["frame"])})
        self.window._refresh_transform_preview()
        if self.panel is not None:
            self.panel.refresh()

    def _dragged(self, drag, point) -> dict | None:
        before, matrix, offset, what = drag["before"], drag["matrix"], drag["offset"], drag["what"]
        axes, size = np.array(before["axes"]), np.array(before["size"])
        center = np.array(before["center"])
        if what[0] in ("size", "corner"):  # the other side stays where it is
            way = np.zeros(3)
            if what[0] == "size":
                way[what[1]] = what[2]
            else:
                way[:2] = what[1:]
            travel = _travel_along(drag["canvas"], tuple(matrix @ (way / 2.0) + offset), tuple(matrix @ way),
                                   drag["press"], point)
            if travel is None:
                return None
            factor = min(max(1.0 + travel, 0.01), 1000.0)
            grown = np.where(way != 0.0, factor, 1.0)
            return {"size": (size * grown).tolist(),
                    "center": (center + (way * size * (grown - 1.0) / 2.0) @ axes).tolist()}
        if what[0] == "move":
            spot = self._on_plane(drag["canvas"], what, matrix, offset, point)
            if spot is None or drag["spot"] is None:
                return None
            return {"center": (center + (np.linalg.solve(matrix, spot - drag["spot"]) * size) @ axes).tolist()}
        spot = self._on_plane(drag["canvas"], what, matrix, offset, point)
        if drag["spot"] is None:  # seen from the side: dragging to the right turns the front to the right
            angle = 0.5 * (point.x() - drag["press"].x())
        elif spot is None:
            return None
        else:
            first, now = (np.linalg.solve(matrix, place - offset) * size for place in (drag["spot"], spot))
            angle = math.degrees(math.atan2(now[1], now[0]) - math.atan2(first[1], first[0]))
        angle = (angle + 180.0) % 360.0 - 180.0
        window = self.window
        if window.angle_snap.isChecked():
            angle = round(angle / window.angle_step.value()) * window.angle_step.value()
        elif abs(angle - 90.0 * round(angle / 90.0)) <= _LEVEL:
            angle = 90.0 * round(angle / 90.0)
        drag["angle"] = angle
        cosine, sine = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        return {"axes": [(cosine * axes[0] + sine * axes[1]).tolist(), (cosine * axes[1] - sine * axes[0]).tolist(),
                         axes[2].tolist()]}

    def _put_back(self):
        drag, self.drag = self.drag, None
        if drag is not None and self.window.scene.objects.get(drag["object"].id) is drag["object"]:
            drag["object"].mesh = drag["mesh"]
        return drag

    def release(self):
        drag = self._put_back()
        if drag is not None and drag["moved"] and drag["frame"] != drag["before"]:
            self._apply(copy.deepcopy(drag["frame"]))
        self.window._refresh_transform_preview()
        self.refresh()

    def cancel(self):
        if self.drag is not None:
            self._put_back()
            self.window._refresh_transform_preview()
            self.refresh()

    # -- drawing -----------------------------------------------------------------

    def draw(self, painter, canvas, lit, pill):
        frame = self.shown()
        if frame is None:
            return
        matrix, offset = self._place(frame)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(_COLOR, 2.0))
        for line in _LINES[frame["kind"]]:
            spots = [self._screen(canvas, matrix @ np.array(spot, dtype=float) + offset) for spot in line]
            for one, two in zip(spots, spots[1:]):
                if one is not None and two is not None:
                    painter.drawLine(one, two)
        drag = self.drag if self.drag is not None and self.drag["canvas"] is canvas else None
        lit = drag["what"] if drag else lit
        for what, spot, root in reversed(self._handles(canvas, frame)):
            if root is not None:
                painter.setPen(QPen(_COLOR, 1.6))
                painter.drawLine(root, spot)
            painter.setPen(QPen(_DARK, 1.6))
            painter.setBrush(_LIT if what == lit else _COLOR)
            if what[0] in ("turn", "move"):
                painter.drawEllipse(spot, 7, 7)
            else:
                painter.drawRect(QRectF(spot.x() - 5, spot.y() - 5, 10, 10))
            if drag and what == lit and drag["moved"] and what[0] != "move":
                pill(painter, spot + QPointF(12, -10), self._readout(drag))

    def _readout(self, drag) -> str:
        if drag["what"][0] == "turn":
            return f"{drag['angle']:.0f}°"
        unit, size = self.window.display_unit, drag["frame"]["size"]
        numbers = [size[drag["what"][1]]] if drag["what"][0] == "size" else size[:2]
        return " x ".join(f"{value / self.window._unit_to_meters(unit):.2f}" for value in numbers) + f" {unit}"


class UvwMapPanel(QWidget):
    """The UVW Map box."""

    def __init__(self, tools: UvwTools):
        super().__init__()
        self.tools = tools
        tools.panel = self
        layout = _column(self)
        grid = QGridLayout()
        self.kinds = {}
        for index, (kind, label, tip) in enumerate(KINDS):
            made = _button(label, tip, lambda chosen=kind: tools.choose(chosen))
            made.setCheckable(True)
            self.kinds[kind] = made
            grid.addWidget(made, index // 2, index % 2)
        self.gizmo = QPushButton("Gizmo")
        self.gizmo.setCheckable(True)
        self.gizmo.setToolTip("Show the orange frame on the model. Drag it to move, turn or resize the picture")
        self.gizmo.clicked.connect(tools.set_on)
        grid.addWidget(self.gizmo, 2, 1)
        layout.addLayout(grid)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        grid = QGridLayout()
        self.fit = _button("Fit", "Make the picture just as large as the model, or as the polygons it lies on", tools.fit)
        self.middle = _button("Center", "Put the middle of the picture on the middle of the model. Its size stays", tools.center)
        grid.addWidget(self.fit, 0, 0, 1, 3)
        grid.addWidget(self.middle, 0, 3, 1, 3)
        self.axes = [_button(axis, f"Point the frame along {axis}, and fit it.\n{tip}", lambda chosen=axis: tools.align(chosen))
                     for axis, tip in (("X", "Flat pictures are seen from the side"), ("Y", "Flat pictures are seen from the front"),
                                       ("Z", "Flat pictures are seen from above"))]
        layout.addLayout(grid)
        grid = QGridLayout()
        for column, made in enumerate((QLabel("Align"), *self.axes)):
            grid.addWidget(made, 0, column)
            grid.setColumnStretch(column, 1)
        layout.addLayout(grid)
        grid = QGridLayout()
        self.sizes = []
        for row, (label, tip) in enumerate((("Width", "How wide one picture is"), ("Length", "How long one picture is"),
                                            ("Height", "How tall one picture is"))):
            self.sizes.append(self._field(0.0001, 1_000_000.0, 3, tip, lambda _value: self._sized()))
            grid.addWidget(QLabel(label), row, 0)
            grid.addWidget(self.sizes[row], row, 1, 1, 2)
        self.tiles, self.flips = [], []
        for row, (label, way) in enumerate((("U Tile", "across"), ("V Tile", "upward")), 3):
            tile = self._field(0.001, MOST_TILES, 2, f"How many times the picture repeats {way}", lambda _value: self._tiled())
            flip = QCheckBox("Flip")
            flip.setToolTip("Mirror the picture left to right" if row == 3 else "Turn the picture upside down, mirrored")
            flip.clicked.connect(lambda _checked: tools.change(flip=[made.isChecked() for made in self.flips]))
            self.tiles.append(tile)
            self.flips.append(flip)
            for column, made in enumerate((QLabel(label), tile, flip)):
                grid.addWidget(made, row, column)
        layout.addLayout(grid)
        self.cap = QCheckBox("Cap")
        self.cap.setToolTip("Lay the picture flat on the two ends of the cylinder, too")
        self.cap.clicked.connect(lambda checked: tools.change(cap=bool(checked)))
        layout.addWidget(self.cap)
        self.refresh()

    @staticmethod
    def _field(low, high, decimals, tip, action):
        made = QDoubleSpinBox()
        made.setRange(low, high)
        made.setDecimals(decimals)
        made.setSingleStep(0.1)
        made.setKeyboardTracking(False)  # one undo step for a typed number
        made.setToolTip(tip)
        made.setMinimumWidth(0)
        made.valueChanged.connect(action)
        return made

    def _sized(self):
        frame = self.tools.frame()
        if frame is not None:
            factor = self.tools.window._unit_to_meters(self.tools.window.display_unit)
            # Only the number that was typed; the others keep the digits that do not show.
            self.tools.change(size=[old if abs(old / factor - made.value()) < 0.00051 else made.value() * factor
                                    for old, made in zip(frame["size"], self.sizes)])

    def _tiled(self):
        self.tools.change(tile=[made.value() for made in self.tiles])

    def refresh(self):
        tools, window = self.tools, self.tools.window
        found, frame = tools.target(), tools.frame()
        kind = frame["kind"] if frame else None
        chosen = found[1] if found else None
        for name, made in self.kinds.items():
            made.setEnabled(found is not None)
            made.setChecked(name == kind)
        polygons = chosen or (frame["faces"] if frame else None)
        self.note.setText(
            "Select a model first." if found is None else
            f"{'For' if frame is None else 'On'} {len(polygons):,} polygon{'' if len(polygons) == 1 else 's'}." if polygons else
            "Click how the picture goes on." if frame is None else "On the whole model.")
        framed = frame is not None and kind != "face"
        self.gizmo.setEnabled(framed)
        self.gizmo.setChecked(framed and tools.on)
        for made in (self.fit, self.middle, *self.axes, *self.sizes):
            made.setEnabled(framed)
        self.sizes[2].setEnabled(framed and kind != "planar")
        for made in (*self.tiles, *self.flips):
            made.setEnabled(frame is not None)
        self.cap.setVisible(kind == "cylindrical")
        if frame is None:
            return
        factor = window._unit_to_meters(window.display_unit)
        for made, value in (*zip(self.sizes, (value / factor for value in frame["size"])), *zip(self.tiles, frame["tile"])):
            blocker = QSignalBlocker(made)
            made.setValue(value)
            del blocker
        for made in self.sizes:
            made.setSuffix(f" {window.display_unit}")
        for made, value in (*zip(self.flips, frame["flip"]), (self.cap, frame["cap"])):
            made.setChecked(value)
