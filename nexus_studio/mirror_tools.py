# SPDX-License-Identifier: GPL-2.0-or-later
"""Mirror and Symmetry in the window: their handles in the views, and Symmetry's settings in the Modify tab."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QPushButton, QWidget

from .groups import _roots
from .mirrors import center_of
from .shape_drawing import _size
from .symmetry import find, normal, other_lines, points_before, reach
from .viewport_render import (
    _transform_point, object_bounds, object_world_matrix, project_world_point, translate_object_world,
)

MIRROR_TIP = "Flip what is selected, or make a flipped copy of it"
SYMMETRY_TIP = "Work on one half of a model while Nexus keeps the other half the same"
_LINE = QColor("#ffb347")


def _plane(painter: QPainter, canvas, corners):
    """A see-through sheet where the mirror is."""
    seen = [project_world_point(canvas.state, *_size(canvas), corner) for corner in corners]
    if None in seen:
        return
    fill, edge = QColor(_LINE), QColor(_LINE)
    fill.setAlpha(28)
    edge.setAlpha(190)
    painter.setBrush(fill)
    painter.setPen(QPen(edge, 1.4, Qt.PenStyle.DashLine))
    painter.drawPolygon(QPolygonF([QPointF(*spot[0]) for spot in seen]))


def _sheet(middle, one, two):
    return [tuple((np.array(middle) + a * np.array(one) + b * np.array(two)).tolist())
            for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]


class MirrorTool:
    """The result shows at once. Every change takes it back and does it again, so it stays one undo step."""

    def __init__(self, window):
        self.window = window
        self.axis, self.clone = "X", False  # kept for the next time
        self.state = None
        self._busy = False

    @property
    def offset(self) -> float:
        return self.state["offset"] if self.state else 0.0

    def selected(self) -> list[str]:
        scene = self.window.scene
        return [item for item in scene.selected_object_ids if item in scene.objects]

    def start(self) -> bool:
        window, scene, ids = self.window, self.window.scene, self.selected()
        if not ids:
            window.report_error("Select something to mirror first.")
            return False
        active = scene.active_object_id if scene.active_object_id in ids else ids[-1]
        canvas = window._canvases.get(window.layout.active_viewport_id) or next(iter(window._canvases.values()))
        try:
            roots = _roots(scene, ids)
            boxes = [object_bounds(scene, item) for item in roots]
            self.state = {"ids": roots, "center": center_of(scene, roots), "offset": 0.0, "made": [], "generation": None,
                          "size": max(box[1][i] - box[0][i] for box in boxes for i in range(3)),
                          "directions": tuple(map(tuple, window.axis_tools.axes(canvas.state, active)))}
        except ValueError as exc:
            window.report_error(str(exc))
            return False
        self._busy = True
        try:
            if not self._apply():
                self.state = None
        finally:
            self._busy = False
        return self.state is not None

    def _apply(self) -> bool:
        state = self.state
        result = self.window._run("mirror_objects", {
            "object_ids": state["ids"], "axis": self.axis, "offset": state["offset"], "clone": self.clone,
            "directions": state["directions"], "center": state["center"]})
        if result is None:
            return False
        state.update(made=list(result.details["object_ids"]), generation=self.window.engine.generation,
                     selection=list(self.window.scene.selected_object_ids))
        return True

    def change(self, **values):
        """Another axis, a copy or not, or another offset."""
        if self.state is None or self._busy:
            return
        old = {"axis": self.axis, "clone": self.clone, "offset": self.offset}
        wanted = {**old, **values}
        if wanted == old:
            return
        self._busy = True
        try:
            self.window.engine.undo()
            self._use(wanted)
            if not self._apply():  # it was fine before, so go back to that
                self._use(old)
                if not self._apply():
                    self.state = None
        finally:
            self._busy = False
        if self.state is None:
            self.window.drag_tools.set_tool(None)
        self.window._refresh_tool_row()
        self.window._refresh_transform_preview()

    def _use(self, values):
        self.axis, self.clone, self.state["offset"] = values["axis"], values["clone"], values["offset"]

    def abandon(self):
        """Take the flip back and stop."""
        if self.state is None:
            return
        self._busy = True
        try:
            self.window.engine.undo()
        finally:
            self._busy = False
        self.window.drag_tools.set_tool(None)
        self.window.refresh_scene()
        self.window.statusBar().showMessage("Mirror cancelled", 4000)

    def stop(self):
        if not self._busy:
            self.state = None

    def finished(self) -> bool:
        """Whether something else changed the scene or the selection."""
        return not self._busy and (self.state is None or self.state["generation"] != self.window.engine.generation
                                   or self.state["selection"] != list(self.window.scene.selected_object_ids))

    def _along(self) -> np.ndarray:
        return np.sum([self.state["directions"]["XYZ".index(letter)] for letter in self.axis], axis=0)

    def places(self) -> list:
        """The Offset square, in world meters."""
        if self.state is None:
            return []
        spot = np.array(self.state["center"]) + self.offset * self._along()
        return [("offset", tuple(spot.tolist()), tuple(self._along().tolist()))]

    def preview(self, drag, value: float):
        scene = self.window.scene
        self.restore(drag)
        move = tuple(((value - drag["begin"]) * self._along()).tolist())
        for item in self.state["made"]:
            translate_object_world(scene, item, move)

    def restore(self, drag):
        spots = drag.setdefault("spots", {item: self.window.scene.objects[item].position for item in self.state["made"]})
        for item, position in spots.items():
            self.window.scene.objects[item].position = position

    def draw(self, painter: QPainter, canvas, value: float | None):
        if self.state is None:
            return
        offset = self.offset if value is None else value
        ways, half = np.array(self.state["directions"]), 0.65 * max(self.state["size"], 1e-6)
        for letter in self.axis:
            index = "XYZ".index(letter)
            middle = np.array(self.state["center"]) + offset / 2.0 * ways[index]
            _plane(painter, canvas, _sheet(middle, half * ways[index - 1], half * ways[index - 2]))


class SymmetryHandles:
    """One per window. The tool itself is switched on and off by ``DragTools``."""

    def __init__(self, window):
        self.window = window
        self._lines = None  # (what they belong to, edges of the other half)

    def model(self):
        return self.window.drag_tools.deforms.model()

    def item(self):
        """The one chosen in the Modifier Stack, or the last one."""
        obj = self.model()
        return None if obj is None else find(obj, self.window.modifier_stack.currentData()) or find(obj)

    def change(self, **values) -> bool:
        obj, item = self.model(), self.item()
        return item is not None and self.window._run("symmetry_object", {
            "object_id": obj.id, "modifier_id": item["id"], **values}) is not None

    def places(self) -> list:
        """The Mirror square: on the mirror, in the middle of the model."""
        obj, item = self.model(), self.item()
        if item is None or not item["enabled"]:
            return []
        middle, way, _sizes = self._middle(obj, item)
        return [("plane", tuple(middle.tolist()), tuple(way.tolist()))]

    @staticmethod
    def _middle(obj, item):
        settings, points = item["parameters"], points_before(obj, item["id"])
        turn = np.array(settings["turn"], dtype=float)
        spots = points @ turn.T
        low, high = spots.min(axis=0), spots.max(axis=0)
        way = normal(settings)
        middle = ((low + high) / 2.0) @ turn
        return middle + ((np.array(settings["center"], dtype=float) - middle) @ way) * way, way, high - low

    def begin(self, drag):
        item = self.item()
        settings = item["parameters"]
        start = float(np.array(settings["center"], dtype=float) @ normal(settings))
        drag.update(item=item, value=start, begin=start, reach=reach(points_before(drag["object"], item["id"]), settings))

    def value(self, drag, value: float) -> float:
        low, high = drag["reach"]
        return min(max(high, drag["begin"]), max(min(low, drag["begin"]), value))

    def _settings(self, drag, value: float) -> dict:
        settings = drag["item"]["parameters"]
        return {"center": (np.array(settings["center"], dtype=float) + (value - drag["begin"]) * normal(settings)).tolist()}

    def preview(self, drag, value: float):
        item = drag["item"]
        changed = {**item, "parameters": {**item["parameters"], **self._settings(drag, value)}}
        drag["object"].modifiers = [changed if other["id"] == item["id"] else other for other in drag["modifiers"]]

    def request(self, drag, value: float):
        return "symmetry_object", {"object_id": drag["object"].id, "modifier_id": drag["item"]["id"],
                                   **self._settings(drag, value)}

    def draw(self, painter: QPainter, canvas):
        obj, item = self.model(), self.item()
        if item is None or not item["enabled"]:
            return
        middle, _way, sizes = self._middle(obj, item)
        turn, index = np.array(item["parameters"]["turn"], dtype=float), "XYZ".index(item["parameters"]["axis"])
        least = 0.15 * float(sizes.max())
        one, two = ((0.6 * max(float(sizes[index - step]), least)) * turn[index - step] for step in (1, 2))
        matrix = object_world_matrix(self.window.scene, obj.id)
        _plane(painter, canvas, [_transform_point(matrix, corner) for corner in _sheet(middle, one, two)])

    def draw_half(self, painter: QPainter, canvas):
        """At the Vertex, Edge and Polygon levels: the edges Symmetry makes, when the model itself is in their way."""
        window, scene = self.window, self.window.scene
        obj = scene.objects.get(scene.component_object_id) if scene.selection_mode != "object" else None
        if obj is None or not obj.modifiers or obj.hidden:
            return
        key = (scene, obj.id, window._scene_generation, window.engine.generation)
        if self._lines is None or self._lines[0] != key:
            self._lines = (key, other_lines(obj))
        lines = self._lines[1]
        if lines is None:
            return
        matrix = object_world_matrix(scene, obj.id)
        faint = QColor(_LINE)
        faint.setAlpha(120)
        painter.setPen(QPen(faint, 1.0))
        for start, end in lines[:20_000].tolist():
            ends = [project_world_point(canvas.state, *_size(canvas), _transform_point(matrix, spot)) for spot in (start, end)]
            if None not in ends:
                painter.drawLine(QPointF(*ends[0][0]), QPointF(*ends[1][0]))


class SymmetryPanel(QWidget):
    """Shown in the Modifier Stack while Symmetry is chosen. Changes work at once."""

    def __init__(self, window):
        super().__init__()
        self.window, self.loading = window, False
        form = self.form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.handles = QPushButton("Show Handles")
        self.handles.setCheckable(True)
        self.handles.setToolTip("Show the mirror in the views, with an orange square to drag")
        self.handles.clicked.connect(lambda _checked=False: self._toggle())
        form.addRow(self.handles)
        self.axis = QComboBox()
        self.axis.addItems(["X", "Y", "Z"])
        self.axis.setToolTip("Which way the model is mirrored. X is left and right on most models")
        self.axis.activated.connect(lambda _index: self._change(axis=self.axis.currentText()))
        form.addRow("Mirror Axis", self.axis)
        self.place = QDoubleSpinBox()
        self.place.setDecimals(4)
        self.place.setKeyboardTracking(False)
        self.place.setToolTip("Where the mirror stands, measured from the pivot")
        self.place.valueChanged.connect(self._place)
        self.place_label = QLabel("Mirror at")
        form.addRow(self.place_label, self.place)
        spots = QHBoxLayout()
        for name, label, tip in (("min", "Min", "Put the mirror at the low side of the model"),
                                 ("center", "Center", "Put the mirror in the middle of the model"),
                                 ("max", "Max", "Put the mirror at the high side of the model"),
                                 ("pivot", "Pivot", "Put the mirror at the pivot")):
            made = QPushButton(label)
            made.setToolTip(tip)
            made.clicked.connect(lambda _checked=False, align=name: self._change(align=align))
            spots.addWidget(made)
        form.addRow("Place", spots)
        self.boxes = {}
        for name, label, tip in (
                ("flip", "Flip", "Keep the other half instead"),
                ("slice", "Slice Along Mirror", "Cut off what is past the mirror. Without this the whole model is mirrored"),
                ("weld", "Weld Seam", "Join both halves where they meet")):
            box = self.boxes[name] = QCheckBox(label)
            box.setToolTip(tip)
            box.toggled.connect(lambda on, setting=name: self._change(**{setting: on}))
            form.addRow(box)
        self.threshold = QDoubleSpinBox()
        self.threshold.setDecimals(5)
        self.threshold.setKeyboardTracking(False)
        self.threshold.setToolTip("Points this close to the mirror are joined on it")
        self.threshold.valueChanged.connect(lambda value: self._change(threshold=value * self._factor()))
        self.threshold_label = QLabel("Threshold")
        form.addRow(self.threshold_label, self.threshold)

    def _factor(self) -> float:
        return self.window._unit_to_meters(self.window.display_unit)

    def _toggle(self):
        self.window.drag_tools.toggle("symmetry")
        self.refresh()

    def _change(self, **values):
        obj, item = self.window._selected_modifier()
        if self.loading or item is None or item["type"] != "symmetry":
            return
        self.window._run("symmetry_object", {"object_id": obj.id, "modifier_id": item["id"], "enabled": item["enabled"],
                                             **values})
        self.refresh()  # a refused value goes back

    def _place(self, value: float):
        _obj, item = self.window._selected_modifier()
        if self.loading or item is None or item["type"] != "symmetry":
            return
        settings = item["parameters"]
        center, way = np.array(settings["center"], dtype=float), normal(settings)
        self._change(center=(center + (value * self._factor() - center @ way) * way).tolist())

    def refresh(self):
        _obj, item = self.window._selected_modifier()
        if item is None or item["type"] != "symmetry":
            return
        settings, factor, self.loading = item["parameters"], self._factor(), True
        try:
            self.handles.setChecked(self.window.drag_tools.tool == "symmetry")
            self.axis.setCurrentText(settings["axis"])
            self.place.setRange(-100_000.0 / factor, 100_000.0 / factor)
            self.place.setSingleStep(0.1 / factor)
            self.place.setValue(float(np.array(settings["center"]) @ normal(settings)) / factor)
            self.threshold.setRange(0.0, 1000.0 / factor)
            self.threshold.setSingleStep(0.001 / factor)
            self.threshold.setValue(settings["threshold"] / factor)
            self.place_label.setText(f"Mirror at ({self.window.display_unit})")
            self.threshold_label.setText(f"Threshold ({self.window.display_unit})")
            for name, box in self.boxes.items():
                box.setChecked(settings[name])
            self.form.setRowVisible(self.threshold, settings["weld"])
        finally:
            self.loading = False
