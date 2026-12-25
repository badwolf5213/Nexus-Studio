# SPDX-License-Identifier: GPL-2.0-or-later
"""Bend, Twist, Taper, Stretch and Noise in the window: their handles in the views and settings in the Modify tab."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QPushButton, QSpinBox, QWidget,
)

from .deforms import COUNTS, DEFAULTS, EFFECTS, Gizmo, MAIN, NAMES, RANGES, STRENGTHS, across_names, find, points_before, rows
from .line_models import is_flat
from .loft_tools import nearest_place
from .shape_drawing import _size
from .viewport_render import _transform_point, object_world_matrix, project_world_point

WORDS = {"angle": "Angle", "direction": "Direction", "bias": "Bias", "amount": "Amount", "curve": "Curve",
         "stretch": "Stretch", "amplify": "Amplify", "center": "Center", "upper": "Upper Limit", "lower": "Lower Limit",
         "strength_x": "Strength X", "strength_y": "Strength Y", "strength_z": "Strength Z", "scale": "Scale"}
TIPS = {"bend": "Curve the model, for arches, pipes and curved walls",
        "twist": "Turn one end against the other, for columns, ropes and drills",
        "taper": "Make one end narrower or wider, for table legs, lampshades and spikes",
        "stretch": "Pull the model longer while its middle gets thinner, or squash it",
        "noise": "Make a smooth surface uneven, for ground, rocks, water and old wood"}
_LENGTHS = ("center", "upper", "lower", "scale", *STRENGTHS)
_DEGREES = ("angle", "direction")
# How far the mouse can take a value, and how much of that is looked at around the present one
_DRAGS = {"angle": (-720.0, 720.0, 90.0), "direction": (-360.0, 360.0, 90.0),
          "amount": (-1.0, 10.0, 1.5), "curve": (-4.0, 4.0, 1.5), "stretch": (-5.0, 5.0, 1.0),
          "amplify": (-5.0, 5.0, 1.5)}
_STEPS = 32
_APART = 26.0  # pixels between two squares


class DeformHandles:
    """One per window. The tool itself is switched on and off by ``DragTools``."""

    def __init__(self, window):
        self.window = window
        self._points = None  # (what they belong to, points that reach the modifier)

    def model(self):
        """The selected object, when these modifiers fit it."""
        scene = self.window.scene
        obj = scene.objects.get(scene.active_object_id)
        if obj is None or obj.id not in scene.selected_object_ids or obj.group or is_flat(obj):
            return None
        return obj if obj.spline is not None or obj.mesh.faces else None

    def item(self, kind: str | None):
        """The modifier to work on: the one chosen in the Modifier Stack, or the last of its kind."""
        obj = self.model()
        if obj is None or kind not in DEFAULTS:
            return None
        return find(obj, kind, self.window.modifier_stack.currentData()) or find(obj, kind)

    def choose(self, modifier_id: str):
        stack = self.window.modifier_stack
        index = stack.findData(modifier_id)
        if index >= 0:
            stack.setCurrentIndex(index)

    def add(self, kind: str) -> bool:
        """Put a new one on the selected object."""
        obj = self.window.active_object()
        result = self.window._run("deform_object", {"object_id": obj.id, "kind": kind, "new": True}) if obj else None
        if result is None:
            return False
        item = find(self.window.scene.objects[obj.id], kind)
        self.choose(item["id"])
        if self.few(self.window.scene.objects[obj.id], item):
            self.window.statusBar().showMessage(self.few_rows(kind), 12000)
        return True

    @staticmethod
    def few(obj, item) -> bool:
        """Whether the model has too few points to show what this one does."""
        if item["type"] == "noise":
            return len(points_before(obj, item["id"])) < 60
        return item["type"] in ("bend", "twist") and rows(obj, item) < 4

    @staticmethod
    def few_rows(kind: str) -> str:
        if kind == "noise":
            return ("This model has few points, so Noise only moves its corners. Raise its Segments in the Modify tab, or "
                    "add Subdivision below Noise.")
        return (f"This model has few rows of points along the axis, so {NAMES[kind]} looks angular. Raise its Segments in "
                "the Modify tab, or add rows with Connect.")

    def gizmo(self, obj, item) -> Gizmo:
        before = obj.modifiers[:next(index for index, other in enumerate(obj.modifiers) if other["id"] == item["id"])]
        key = (self.window.scene, obj.id, item["id"], self.window._scene_generation, self.window.engine.generation,
               repr(before))
        if self._points is None or self._points[0] != key:
            self._points = (key, points_before(obj, item["id"]))
        return Gizmo(self._points[1], item["type"], item["parameters"])

    def places(self, kind: str) -> list:
        """The handles for ``DragTools._places``."""
        obj, item = self.model(), self.item(kind)
        if item is None or not item["enabled"]:
            return []
        gizmo = self.gizmo(obj, item)
        return [(f"deform:{name}", gizmo.spot(name), (0.0, 0.0, 1.0)) for name in gizmo.names()]

    @staticmethod
    def spread(found: list) -> list:
        """Keep the squares of a small model far enough apart to grab each of them."""
        result = []
        for what, spot, foot, world, along in found:
            for _again in range(8):
                near = min((other[1] for other in result), key=lambda other: math.dist(other, spot), default=None)
                if near is None or math.dist(near, spot) >= _APART - 1e-6:
                    break
                dx, dy, gap = spot[0] - near[0], spot[1] - near[1], math.dist(near, spot)
                if gap < 1e-3:
                    dx, dy, gap = 0.6, -0.8, 1.0
                spot = (near[0] + _APART * dx / gap, near[1] + _APART * dy / gap)
                if _again > 3:  # caught between two others: go around them
                    spot = (spot[0] + _APART, spot[1])
            result.append((what, spot, foot, world, along))
        return result

    # -- dragging ----------------------------------------------------------

    def begin(self, drag, name: str):
        """Remember what a drag of one handle needs."""
        obj, item = self.model(), self.item(self.window.drag_tools.tool)
        start = 0.0 if name == "center" else item["parameters"][name]
        drag.update(name=name, item=item, gizmo=self.gizmo(obj, item), value=start, begin=start,
                    matrix=object_world_matrix(self.window.scene, obj.id))

    def _range(self, drag) -> tuple[float, float, float]:
        name, gizmo = drag["name"], drag["gizmo"]
        if gizmo.kind == "noise":
            size = max(1e-3, float((gizmo.high - gizmo.low).max()))
            low, high, window = (0.005 * size, 4.0 * size, size) if name == "scale" else (-2.0 * size, 2.0 * size, size)
        elif name in _LENGTHS:
            low, high = gizmo._box(gizmo.settings)
            low, high = min(0.0, float(low[2])), max(0.0, float(high[2]))
            window = high - low
            low, high = {"center": (low, high), "upper": (0.0, high), "lower": (low, 0.0)}[name]
        else:
            low, high, window = _DRAGS[name]
        return min(low, drag["begin"]), max(high, drag["begin"]), window

    def _track(self, drag, value: float):
        """Values around the present one, and where each would put the handle."""
        low, high, window = self._range(drag)
        first, last = max(low, value - window), min(high, value + window)
        if last - first < 1e-9:
            return []
        spots = []
        for step in range(_STEPS + 1):
            at = first + (last - first) * step / _STEPS
            spots.append((at, _transform_point(drag["matrix"], drag["gizmo"].spot(drag["name"], at))))
        return spots

    def _sideways(self, drag, project) -> bool:
        """Whether the handle would run toward the viewer, so following the mouse makes no sense."""
        seen = [(at, project(spot)) for at, spot in self._track(drag, drag["begin"])]
        speeds = [(abs((a + b) / 2.0 - drag["begin"]), math.dist(one, two) / (b - a))
                  for (a, one), (b, two) in zip(seen, seen[1:]) if one is not None and two is not None]
        if not speeds:
            return True
        most = max(speed for _gap, speed in speeds)
        return most * self._range(drag)[2] < 8.0 or min(speeds)[1] < 0.25 * most

    def value(self, drag, point: QPointF) -> float:
        """The value that brings the handle to the mouse."""
        canvas, window = drag["canvas"], self.window
        name = drag["name"]
        low, high, width = self._range(drag)

        def project(spot):
            seen = project_world_point(canvas.state, *_size(canvas), spot)
            return None if seen is None else seen[0]

        if "sideways" not in drag:
            drag["sideways"] = self._sideways(drag, project)
            foot = project(drag["world"])
            drag["grip"] = (foot[0] - drag["start"].x(), foot[1] - drag["start"].y())
        found = drag["value"]
        if drag["sideways"]:
            away = point - drag["start"]
            turning = name == "direction" or name == "angle" and drag["item"]["type"] == "twist"
            found = drag["begin"] + (away.x() if turning else -away.y()) * width / 180.0
        else:
            for _again in range(4):  # a quick mouse can be further away than the part looked at
                near = nearest_place(self._track(drag, found), project,
                                     (point.x() + drag["grip"][0], point.y() + drag["grip"][1]))
                if near is None or abs(near - found) < 0.98 * width:
                    found = found if near is None else near
                    break
                found = near
        found = min(high, max(low, found))
        if name in _DEGREES:
            step = window.angle_step.value() if window.angle_snap.isChecked() else 1.0
            return round(found / step) * step
        if drag["gizmo"].kind == "noise":  # the grid is much too coarse for bumps
            return min(high, max(low, round(found, 4)))
        if name in _LENGTHS:
            return min(high, max(low, window.snapping.step(found) if window.snap_toggle.isChecked() else found))
        return round(found, 2)

    def settings(self, drag, value: float) -> dict:
        return {drag["name"]: drag["gizmo"].center(value) if drag["name"] == "center" else value}

    def preview(self, drag, value: float):
        item = drag["item"]
        changed = {**item, "parameters": {**item["parameters"], **self.settings(drag, value)}}
        drag["object"].modifiers = [changed if other["id"] == item["id"] else other for other in drag["modifiers"]]

    def request(self, drag, value: float):
        return "deform_object", {"object_id": drag["object"].id, "kind": drag["item"]["type"],
                                 "modifier_id": drag["item"]["id"], **self.settings(drag, value)}

    def readout(self, drag) -> str:
        name, value = drag["name"], drag["value"]
        if name in _DEGREES:
            return f"{WORDS[name]} {value:.0f}\u00b0"
        if name in _LENGTHS:
            unit = self.window.display_unit
            return f"{WORDS[name]} {value / self.window._unit_to_meters(unit):.3f} {unit}"
        return f"{WORDS[name]} {value:.2f}"

    def draw(self, painter: QPainter, canvas, kind: str, color: QColor):
        """The box around the model, changed along with it."""
        obj, item = self.model(), self.item(kind)
        if item is None or not item["enabled"]:
            return
        matrix = object_world_matrix(self.window.scene, obj.id)
        faint = QColor(color)
        faint.setAlpha(150)
        painter.setPen(QPen(faint, 1.2, Qt.PenStyle.DashLine))
        for line in self.gizmo(obj, item).outline():
            before = None
            for spot in line.tolist():
                seen = project_world_point(canvas.state, *_size(canvas), _transform_point(matrix, spot))
                here = None if seen is None else QPointF(*seen[0])
                if before is not None and here is not None:
                    painter.drawLine(before, here)
                before = here


_FIELDS = (
    ("angle", "Angle", "How far, in degrees. Below zero goes the other way"),
    ("direction", "Direction", "Which way the model leans, in degrees around the axis"),
    ("bias", "Bias", "Above zero moves the twist away from the center, below zero toward it"),
    ("amount", "Amount", "How much wider the end gets. 0 keeps it, 1 makes it twice as wide and -1 makes a point"),
    ("curve", "Curve", "Above zero makes the sides bulge out, below zero pulls them in"),
    ("stretch", "Stretch", "How much longer the model gets. 1 is twice as long; below zero squashes it"),
    ("amplify", "Amplify", "How much the middle gets thinner or thicker while you stretch"),
    ("strength_x", "Strength X", "How far points move sideways, to both sides"),
    ("strength_y", "Strength Y", "How far points move forward and back"),
    ("strength_z", "Strength Z", "How far points move up and down. Use only this one for ground and water"),
    ("scale", "Scale", "How wide the bumps are. Smaller makes more of them"),
    ("seed", "Seed", "Another number gives other bumps of the same kind"),
    ("fractal", "Fractal", "Add smaller bumps on top of the large ones, for rocks and mountains"),
    ("roughness", "Roughness", "How strong the small bumps are. 0 is smooth and 1 is rough"),
    ("iterations", "Iterations", "How many sizes of bumps lie on top of each other"),
)
_ENDS = (("min", "Min", "Put the center at the low end of the axis"),
         ("center", "Center", "Put the center in the middle of the model"),
         ("max", "Max", "Put the center at the high end of the axis"))


class DeformPanel(QWidget):
    """Shown in the Modifier Stack while one of these is chosen. Changes work at once."""

    def __init__(self, window):
        super().__init__()
        self.window, self.loading = window, False
        form = self.form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.handles = QPushButton("Show Handles")
        self.handles.setCheckable(True)
        self.handles.setToolTip("Show orange squares in the views, to drag instead of typing")
        self.handles.clicked.connect(lambda _checked=False: self._toggle())
        form.addRow(self.handles)
        self.fields, self.labels = {}, {}
        for name, label, tip in _FIELDS:
            if name == "fractal":
                self.fractal = QCheckBox(label)
                self.fractal.setToolTip(tip)
                self.fractal.toggled.connect(lambda on: self._change(fractal=on))
                form.addRow(self.fractal)
                continue
            if name in COUNTS:
                field = QSpinBox()
                field.setRange(*RANGES[name])
                field.setToolTip(tip)
                self._add(name, label, field)
                continue
            if name in _LENGTHS:
                field = window._number(0.0, -100_000_000.0 if name in STRENGTHS else 0.0, 100_000_000.0)
                field.setToolTip(tip)
                self.labels[name] = QLabel()
                self._add(name, self.labels[name], field)
                continue
            field = QDoubleSpinBox()
            field.setRange(*RANGES[name])
            field.setDecimals(1 if name in (*_DEGREES, "bias") else 2)
            field.setSingleStep(5.0 if name in (*_DEGREES, "bias") else 0.1)
            field.setToolTip(tip)
            self._add(name, label, field)
        self.axis = QComboBox()
        self.axis.addItems(["X", "Y", "Z"])
        self.axis.setToolTip("Which way the modifier runs through the model. Z is up on most models")
        self.axis.activated.connect(lambda _index: self._change(axis=self.axis.currentText()))
        form.addRow("Axis", self.axis)
        self.effect = QComboBox()
        self.effect.setToolTip("Which sides get narrower or wider")
        self.effect.activated.connect(lambda index: self._change(effect=EFFECTS[index]))
        form.addRow("Effect", self.effect)
        self.symmetry = QCheckBox("Symmetry")
        self.symmetry.setToolTip("Do the same on both sides of the center")
        self.symmetry.toggled.connect(lambda on: self._change(symmetry=on))
        form.addRow(self.symmetry)
        ends = self.ends = QHBoxLayout()
        for name, label, tip in _ENDS:
            made = QPushButton(label)
            made.setToolTip(f"{tip}. The center is the part that stays where it is")
            made.clicked.connect(lambda _checked=False, align=name: self._change(align=align))
            ends.addWidget(made)
        form.addRow("Center at", ends)
        self.limit = QCheckBox("Limit Effect")
        self.limit.setToolTip("Change only the part between two limits. The rest follows without changing its form")
        self.limit.toggled.connect(lambda on: self._change(limit=on))
        form.addRow(self.limit)
        for name, tip in (("upper", "Where the change stops above the center"),
                          ("lower", "Where the change stops below the center. This is zero or less")):
            field = window._number(0.0, -100_000_000.0 if name == "lower" else 0.0, 0.0 if name == "lower" else 100_000_000.0)
            field.setToolTip(tip)
            self.labels[name] = QLabel()
            self._add(name, self.labels[name], field)
        self.note = QLabel()
        self.note.setWordWrap(True)
        form.addRow(self.note)

    def _add(self, name: str, label, field):
        field.setKeyboardTracking(False)
        field.valueChanged.connect(lambda value, setting=name: self._change(
            **{setting: value if setting in COUNTS else value * self._factor(setting)}))
        self.fields[name] = field
        self.form.addRow(label, field)

    def _factor(self, name: str) -> float:
        return self.window._unit_to_meters(self.window.display_unit) if name in _LENGTHS else 1.0

    def _toggle(self):
        _obj, item = self.window._selected_modifier()
        if item is not None and item["type"] in DEFAULTS:
            self.window.drag_tools.toggle(item["type"])
        self.refresh()

    def _change(self, **values):
        obj, item = self.window._selected_modifier()
        if self.loading or item is None or item["type"] not in DEFAULTS:
            return
        self.window._run("deform_object", {"object_id": obj.id, "kind": item["type"], "modifier_id": item["id"], **values})
        self.refresh()  # a refused value goes back

    def refresh(self):
        obj, item = self.window._selected_modifier()
        if item is None or item["type"] not in DEFAULTS:
            return
        kind, settings, self.loading = item["type"], item["parameters"], True
        try:
            self.handles.setChecked(self.window.drag_tools.tool == kind)
            for name, field in self.fields.items():
                shown = (name in settings and (name not in ("upper", "lower") or settings["limit"])
                         and (name not in ("roughness", "iterations") or settings["fractal"]))
                self.form.setRowVisible(field, shown)
                if shown:
                    field.setValue(settings[name] if name in COUNTS else settings[name] / self._factor(name))
            for name, label in self.labels.items():
                label.setText(f"{WORDS[name]} ({self.window.display_unit})")
            noisy = kind == "noise"
            for row in (self.axis, self.ends, self.limit):
                self.form.setRowVisible(row, not noisy)
            self.form.setRowVisible(self.fractal, noisy)
            self.fractal.setChecked(bool(settings.get("fractal")))
            self.axis.setCurrentText(settings["axis"])
            self.form.setRowVisible(self.effect, kind == "taper")
            self.form.setRowVisible(self.symmetry, kind == "taper")
            if kind == "taper":
                first, second = across_names(settings["axis"])
                self.effect.clear()
                self.effect.addItems([f"{first} and {second}", first, second])
                self.effect.setCurrentIndex(EFFECTS.index(settings["effect"]))
                self.symmetry.setChecked(settings["symmetry"])
            self.limit.setChecked(settings["limit"])
            gizmo = self.window.drag_tools.deforms.gizmo(obj, item)
            flat = not gizmo.names()
            few = any(settings[name] for name in (STRENGTHS if noisy else (MAIN[kind],))) and DeformHandles.few(obj, item)
            self.note.setText("The model is flat along this axis, so nothing changes. Choose another Axis." if flat else
                              DeformHandles.few_rows(kind) if few else "")
            self.form.setRowVisible(self.note, bool(flat or few))
        finally:
            self.loading = False
