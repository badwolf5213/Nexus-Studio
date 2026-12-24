# SPDX-License-Identifier: GPL-2.0-or-later
"""The settings of Loft in the Modify tab, and following the path with the mouse."""

from __future__ import annotations

import math

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGridLayout, QHBoxLayout, QPushButton, QSpinBox, QWidget,
)

from .line_models import surface_maker
from .lofts import MAX_ANGLE, MAX_STEPS

_SWITCHES = (("linear", "Straight Between Shapes", "On: straight from one shape to the next, with an edge at every shape. "
              "Off: smooth curves through all of them. 3ds Max calls this Linear Interpolation"),
             ("banking", "Banking", "Lean along with bends that also go up or down. Off keeps the shapes upright"),
             ("smooth_section", "Smooth Shapes", "Round off curves around the shapes"),
             ("smooth_path", "Smooth Path", "Round off curves along the path"),
             ("cap_start", "Cap Start", "Close the model where the path starts"),
             ("cap_end", "Cap End", "Close the model where the path ends"),
             ("flip", "Flip Normals", "Turn the surface inside out, when you see the wrong side"))


def nearest_place(track, project, point) -> float | None:
    """The percent of the path closest to the mouse, or ``None`` when the path points at the viewer."""
    spots = [(percent, project(spot)) for percent, spot in track]
    seen = [spot for _percent, spot in spots if spot is not None]
    if not seen or max(max(spot[axis] for spot in seen) - min(spot[axis] for spot in seen) for axis in (0, 1)) < 8.0:
        return None
    best, found = math.inf, None
    for (low, a), (high, b) in zip(spots, spots[1:]):
        if a is None or b is None:
            continue
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = dx * dx + dy * dy
        part = min(1.0, max(0.0, ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / length)) if length else 0.0
        gap = math.hypot(a[0] + part * dx - point[0], a[1] + part * dy - point[1])
        if gap < best - 1e-9:
            best, found = gap, low + part * (high - low)
    return found


class LoftPanel(QWidget):
    """Shown in the Modifier Stack while Loft is chosen. Changes work at once."""

    def __init__(self, window):
        super().__init__()
        self.window, self.loading = window, False
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.shape = QComboBox()
        self.shape.setToolTip("The shape to change. You can also click its square in a view")
        self.shape.currentIndexChanged.connect(self._shape_chosen)
        form.addRow("Shape", self.shape)
        row = QHBoxLayout()
        self.add = QPushButton("Add Shape")
        self.add.setCheckable(True)
        self.add.setToolTip("Click this, then click a line in a view. The first goes to the start of the path and the "
                            "second to its end")
        self.add.clicked.connect(lambda _checked=False: (window.drag_tools.add_shape(), self.refresh()))
        self.remove = QPushButton("Remove Shape")
        self.remove.setToolTip("Take the chosen shape off the path")
        self.remove.clicked.connect(lambda _checked=False: window.drag_tools.remove_shape())
        row.addWidget(self.add)
        row.addWidget(self.remove)
        form.addRow(row)
        self.fields = {}
        for name, label, low, high, suffix, tip in (
                ("place", "Place", 0.0, 100.0, " %", "Where the shape is. 0 is the start of the path and 100 its end"),
                ("scale", "Size", 0.01, 1_000_000.0, " %", "The size of the shape. 100 is as large as you drew it"),
                ("angle", "Angle", -MAX_ANGLE, MAX_ANGLE, "", "Turn the shape around the path, in degrees. A different "
                 "angle on the next shape twists the model")):
            field = QDoubleSpinBox()
            field.setRange(low, high)
            field.setDecimals(1 if name != "scale" else 2)
            field.setSuffix(suffix)
            field.setToolTip(tip)
            field.setKeyboardTracking(False)
            field.valueChanged.connect(lambda value, setting=name: self._change(
                index=self.shape.currentIndex(), **{setting: value / 100.0 if setting == "scale" else value}))
            form.addRow(label, field)
            self.fields[name] = field
        self.steps = QSpinBox()
        self.steps.setRange(0, MAX_STEPS)
        self.steps.setKeyboardTracking(False)
        self.steps.setToolTip("How many pieces there are between two shapes. More looks smoother")
        self.steps.valueChanged.connect(lambda value: self._change(steps=value))
        form.addRow("Path Steps", self.steps)
        self.boxes, switches = {}, QGridLayout()
        for index, (name, label, tip) in enumerate(_SWITCHES):
            box = QCheckBox(label)
            box.setToolTip(tip)
            box.toggled.connect(lambda on, setting=name: self._change(**{setting: on}))
            switches.addWidget(box, (index + 1) // 2, (index + 1) % 2 if index else 0, 1, 1 if index else 2)
            self.boxes[name] = box
        form.addRow(switches)

    def _shape_chosen(self, index: int):
        if not self.loading and index >= 0:
            self.window.drag_tools.choose_shape(index)

    def _change(self, **values):
        obj = self.window.active_object()
        if self.loading or obj is None or surface_maker(obj, "loft") is None:
            return
        self.window.drag_tools.change_loft(obj, **values)
        self.refresh()  # a refused value goes back

    def refresh(self):
        obj = self.window.active_object()
        maker = surface_maker(obj, "loft") if obj is not None else None
        if maker is None:
            return
        settings, tools, self.loading = maker["parameters"], self.window.drag_tools, True
        try:
            shapes = settings["shapes"]
            chosen = min(tools.loft_shape, len(shapes) - 1)
            blocker = QSignalBlocker(self.shape)
            self.shape.clear()
            self.shape.addItems([f"Shape {number + 1} of {len(shapes)}" for number in range(len(shapes))])
            self.shape.setCurrentIndex(chosen)
            del blocker
            self.add.setChecked(tools.tool == "loft" and tools.picking)
            self.remove.setEnabled(len(shapes) > 1)
            for name, field in self.fields.items():
                field.setValue(shapes[chosen][name] * (100.0 if name == "scale" else 1.0))
            self.steps.setValue(settings["steps"])
            for name, box in self.boxes.items():
                box.setChecked(settings[name])
        finally:
            self.loading = False
