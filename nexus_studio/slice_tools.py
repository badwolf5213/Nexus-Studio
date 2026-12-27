# SPDX-License-Identifier: GPL-2.0-or-later
"""Slice in the window: its sheet and three squares in the views, and its settings in the Modify tab."""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QPushButton, QWidget

from .mirror_tools import _plane, _sheet
from .slicing import KINDS, find, frame, reach
from .symmetry import points_before
from .viewport_render import _transform_point, object_world_matrix

SLICE_TIP = "Cut straight through the whole model with a flat sheet, and keep both halves or only one"
_TIPS = {"refine": "Only add edges where the sheet goes through. The model stays in one piece",
         "split": "Cut the model into two halves. Collapse, then Separate Pieces, makes them two objects",
         "remove_top": "Take away what is above the sheet: the side its arrow direction points to",
         "remove_bottom": "Take away what is below the sheet"}


class SliceHandles:
    """One per window. The tool itself is switched on and off by ``DragTools``."""

    def __init__(self, window):
        self.window = window

    def model(self):
        return self.window.drag_tools.deforms.model()

    def item(self):
        """The one chosen in the Modifier Stack, or the last one."""
        obj = self.model()
        return None if obj is None else find(obj, self.window.modifier_stack.currentData()) or find(obj)

    def change(self, **values) -> bool:
        obj, item = self.model(), self.item()
        return item is not None and self.window._run("slice_object", {
            "object_id": obj.id, "modifier_id": item["id"], "enabled": item["enabled"], **values}) is not None

    @staticmethod
    def _spot(obj, item):
        """The middle of the sheet, its directions, and how far it reaches along two of them."""
        settings, points = item["parameters"], points_before(obj, item["id"])
        ways = frame(settings)
        middle = (points.min(axis=0) + points.max(axis=0)) / 2.0
        center = np.array(settings["center"], dtype=float)
        middle = middle + ((center - middle) @ ways["normal"]) * ways["normal"]
        away = points - middle
        least = 0.15 * float(np.ptp(points, axis=0).max())
        return middle, ways, [1.15 * max(float(np.abs(away @ ways[name]).max()), least) for name in ("one", "two")]

    def places(self) -> list:
        """The Slice square in the middle, and a Tilt square at two sides of the sheet."""
        obj, item = self.model(), self.item()
        if item is None or not item["enabled"]:
            return []
        middle, ways, sizes = self._spot(obj, item)
        return [("slice", tuple(middle.tolist()), tuple(ways["normal"].tolist())),
                *((f"tilt:{index}", tuple((middle + size * ways[name]).tolist()),
                   tuple((math.radians(1.0) * size * ways[f"{name}_way"]).tolist()))
                  for index, (name, size) in zip((1, 0), zip(("one", "two"), sizes)))]

    def begin(self, drag, part: str):
        item = self.item()
        settings, points = item["parameters"], points_before(drag["object"], item["id"])
        middle, ways, _sizes = self._spot(drag["object"], item)
        drag.update(item=item, middle=middle, normal=ways["normal"])
        if part:  # it turns around the middle of the sheet
            drag["which"] = int(part)
            drag["value"] = drag["begin"] = settings["tilt"][drag["which"]]
        else:
            start = float(middle @ ways["normal"])
            drag.update(value=start, begin=start, reach=reach(points, settings))

    @staticmethod
    def value(drag, value: float) -> float:
        if "which" in drag:
            return (value + 180.0) % 360.0 - 180.0
        low, high = drag["reach"]
        return min(max(high, drag["begin"]), max(min(low, drag["begin"]), value))

    @staticmethod
    def _settings(drag, value: float) -> dict:
        if "which" in drag:
            tilt = list(drag["item"]["parameters"]["tilt"])
            tilt[drag["which"]] = value
            return {"tilt": tilt, "center": drag["middle"].tolist()}
        return {"center": (drag["middle"] + (value - drag["begin"]) * drag["normal"]).tolist()}

    def preview(self, drag, value: float):
        item = drag["item"]
        changed = {**item, "parameters": {**item["parameters"], **self._settings(drag, value)}}
        drag["object"].modifiers = [changed if other["id"] == item["id"] else other for other in drag["modifiers"]]

    def request(self, drag, value: float):
        return "slice_object", {"object_id": drag["object"].id, "modifier_id": drag["item"]["id"],
                                **self._settings(drag, value)}

    def draw(self, painter: QPainter, canvas):
        obj, item = self.model(), self.item()
        if item is None or not item["enabled"]:
            return
        middle, ways, sizes = self._spot(obj, item)
        matrix = object_world_matrix(self.window.scene, obj.id)
        _plane(painter, canvas, [_transform_point(matrix, corner) for corner in _sheet(
            middle, sizes[0] * ways["one"], sizes[1] * ways["two"])])


class SlicePanel(QWidget):
    """Shown in the Modifier Stack while Slice is chosen. Changes work at once."""

    def __init__(self, window):
        super().__init__()
        self.window, self.loading = window, False
        form = self.form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.handles = QPushButton("Show Handles")
        self.handles.setCheckable(True)
        self.handles.setToolTip("Show the sheet in the views, with orange squares to move and tilt it")
        self.handles.clicked.connect(lambda _checked=False: self._toggle())
        form.addRow(self.handles)
        self.kind = QComboBox()
        for index, (kind, label) in enumerate(KINDS.items()):
            self.kind.addItem(label, kind)
            self.kind.setItemData(index, _TIPS[kind], 3)  # its tooltip
        self.kind.setToolTip("What happens to the two halves")
        self.kind.activated.connect(lambda _index: self._change(kind=self.kind.currentData()))
        form.addRow("Slice Type", self.kind)
        self.cap = QCheckBox("Cap")
        self.cap.setToolTip("Close the model where it was cut")
        self.cap.toggled.connect(lambda on: self._change(cap=on))
        form.addRow(self.cap)
        self.axis = QComboBox()
        self.axis.addItems(["X", "Y", "Z"])
        self.axis.setToolTip("Which way the sheet faces. Z lies flat, X and Y stand up. This also makes it straight again")
        self.axis.activated.connect(lambda _index: self._change(axis=self.axis.currentText()))
        form.addRow("Axis", self.axis)
        self.place = QDoubleSpinBox()
        self.place.setDecimals(4)
        self.place.setKeyboardTracking(False)
        self.place.setToolTip("Where the sheet is, measured from the pivot")
        self.place.valueChanged.connect(self._place)
        middle = QPushButton("Center")
        middle.setToolTip("Put the sheet in the middle of the model")
        middle.clicked.connect(lambda _checked=False: self._change(align="center"))
        row = QHBoxLayout()
        row.addWidget(self.place, 1)
        row.addWidget(middle)
        form.addRow("Slice at", row)
        self.tilts, row = [], QHBoxLayout()
        for index in (0, 1):
            made = QDoubleSpinBox()
            made.setRange(-180.0, 180.0)
            made.setDecimals(1)
            made.setSuffix("\u00b0")
            made.setKeyboardTracking(False)
            made.setToolTip("Lean the sheet over. The Tilt squares in the view do the same")
            made.valueChanged.connect(lambda _value: self._change(tilt=[field.value() for field in self.tilts]))
            self.tilts.append(made)
            row.addWidget(made)
        form.addRow("Tilt", row)

    def _factor(self) -> float:
        return self.window._unit_to_meters(self.window.display_unit)

    def _item(self):
        obj, item = self.window._selected_modifier()
        return (obj, item) if item is not None and item["type"] == "slice" else (None, None)

    def _toggle(self):
        self.window.drag_tools.toggle("slice")
        self.refresh()

    def _change(self, **values):
        obj, item = self._item()
        if self.loading or item is None:
            return
        self.window._run("slice_object", {"object_id": obj.id, "modifier_id": item["id"], "enabled": item["enabled"], **values})
        self.refresh()  # a refused value goes back

    def _place(self, value: float):
        _obj, item = self._item()
        if self.loading or item is None:
            return
        center, way = np.array(item["parameters"]["center"], dtype=float), frame(item["parameters"])["normal"]
        self._change(center=(center + (value * self._factor() - center @ way) * way).tolist())

    def refresh(self):
        _obj, item = self._item()
        if item is None:
            return
        settings, factor, self.loading = item["parameters"], self._factor(), True
        try:
            self.handles.setChecked(self.window.drag_tools.tool == "slice")
            self.kind.setCurrentIndex(self.kind.findData(settings["kind"]))
            self.cap.setChecked(settings["cap"])
            self.form.setRowVisible(self.cap, settings["kind"] != "refine")
            self.axis.setCurrentText(settings["axis"])
            self.place.setRange(-100_000.0 / factor, 100_000.0 / factor)
            self.place.setSingleStep(0.1 / factor)
            self.place.setSuffix(f" {self.window.display_unit}")
            self.place.setValue(float(np.array(settings["center"]) @ frame(settings)["normal"]) / factor)
            for made, value in zip(self.tilts, settings["tilt"]):
                made.setValue(value)
        finally:
            self.loading = False
