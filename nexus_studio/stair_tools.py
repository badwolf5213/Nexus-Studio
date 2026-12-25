# SPDX-License-Identifier: GPL-2.0-or-later
"""Stairs and railings on screen: the box in the Create tab, the squares and the settings of Railing."""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QSignalBlocker
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton, QSpinBox, QWidget,
)

from .line_models import surface_maker
from .railings import DEFAULTS
from .shapes import FILL_CHOICES, SizeHandle

_COLOR = QColor("#ffe14d")
STAIRS = (("Straight", "straight_stairs", "One flight. Drag the floor it covers, then move the mouse up and click"),
          ("L-shaped", "l_stairs", "Two flights around a corner, with a landing"),
          ("U-shaped", "u_stairs", "Two flights side by side, with a landing at the back"),
          ("Spiral", "spiral_stairs", "Winds around a pole. Drag from the middle outward, then move the mouse up and click"))


def railing_settings(obj) -> dict | None:
    """The settings of an object that is a railing now."""
    maker = surface_maker(obj, "railing") if obj is not None and obj.spline is not None else None
    return maker["parameters"] if maker is not None and maker["enabled"] else None


def railing_handles(obj) -> list[SizeHandle]:
    """A square for the height, on the top rail in the middle of the longest stretch."""
    from .line_models import _outlines
    settings, best = railing_settings(obj), None
    up = np.array(settings["direction"], dtype=float)
    up /= np.linalg.norm(up)
    for line in _outlines(obj.mesh.vertices, obj.spline):
        points = np.concatenate((line.points, line.points[:1])) if line.closed else line.points
        for one, two in zip(points, points[1:]):
            size = round(float(np.linalg.norm(two - one)), 6)
            if best is None or size > best[0]:
                best = size, (one + two) / 2.0
    if best is None:
        return []
    return [SizeHandle("height", "Height", tuple((best[1] + up * settings["height"]).tolist()), tuple(up.tolist()), 1.0)]


def draw_railing(painter, screen, points, closed: bool, height: float, up: float):
    """The unfinished railing: its top and an upright at every corner."""
    spots = [tuple(point[:2]) for point in np.asarray(points, dtype=float)]
    if closed:
        spots.append(spots[0])
    painter.setPen(QPen(_COLOR, 1.4))
    feet, tops = [screen(spot, 0.0) for spot in spots], [screen(spot, up * height) for spot in spots]
    for one, two in (*zip(tops, tops[1:]), *zip(feet, tops)):
        if one and two:
            painter.drawLine(QPointF(*one), QPointF(*two))


def step_note(window, settings) -> str:
    """How high every step of a staircase is."""
    factor = window._unit_to_meters(window.display_unit)
    return f"Each step is {settings['height'] / settings['steps'] / factor:.3g} {window.display_unit} high."


def _small(box: QComboBox) -> QComboBox:
    box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(8)
    return box


class StairBox(QGroupBox):
    """The buttons in the Create tab."""

    def __init__(self, window):
        super().__init__("Stairs and Railings")
        self.window, self._factor = window, window._unit_to_meters(window.display_unit)
        form = QFormLayout(self)
        self.stairs, self.types = QPushButton("Stairs"), _small(QComboBox())
        self.stairs.setToolTip("Drag the floor the stairs cover in the Perspective or Top view, then move the mouse up and "
                               "click.\nThe Modify tab changes the steps, the railings and everything else")
        self.stairs.clicked.connect(lambda _checked=False: window.shape_drawing.start(self.types.currentData()))
        self.types.setToolTip("Which kind of stairs the button makes")
        for label, kind, about in STAIRS:
            self.types.addItem(label, kind)
            self.types.setItemData(self.types.count() - 1, about, 3)
        self.types.activated.connect(self._type_chosen)
        row = QHBoxLayout()
        row.addWidget(self.stairs)
        row.addWidget(self.types, 1)
        form.addRow(row)
        self.railed = QCheckBox("With railings")
        self.railed.setToolTip("New stairs get railings. The Modify tab can switch them on and off for each side")
        form.addRow(self.railed)
        self.railing = QPushButton("Railing")
        self.railing.setToolTip("Click the corners of the railing in the Perspective or Top view. Click the first point to "
                                "close it, or right-click to finish.\nPress and drag for a round railing")
        self.railing.clicked.connect(lambda _checked=False: window.shape_drawing.start("railing"))
        form.addRow(self.railing)
        self.height_field = window._number(DEFAULTS["height"] / self._factor, 0.0, 1e7)
        self.height_field.setToolTip("How tall new railings are")
        self.label = QLabel(f"Railing height ({window.display_unit})")
        form.addRow(self.label, self.height_field)

    def _type_chosen(self, _index):
        if self.window.shape_drawing.kind in [kind for _label, kind, _about in STAIRS]:  # already drawing them
            self.window.shape_drawing.start(self.types.currentData())

    def height_in_meters(self) -> float:
        return max(0.05, self.height_field.value() * self._factor)

    def settings(self) -> dict:
        return {"height": self.height_in_meters()}

    def stair_settings(self, kind: str) -> dict:
        """What the box sets on new stairs."""
        on = self.railed.isChecked()
        return {"rail_left": on and kind != "spiral_stairs", "rail_right": on,
                "rail_height": min(self.height_in_meters(), 10.0)}

    def show_unit(self):
        meters, self._factor = self.height_field.value() * self._factor, self.window._unit_to_meters(self.window.display_unit)
        self.height_field.setValue(meters / self._factor)
        self.label.setText(f"Railing height ({self.window.display_unit})")


class RailingPanel(QWidget):
    """Shown in the Modifier Stack while Railing is chosen. Changes work at once."""

    def __init__(self, window):
        super().__init__()
        self.window, self.loading = window, False
        self.form = form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.fields, self.labels = {}, {}

        def size(name, label, tip):
            field = window._number(0.0, 0.0, 1e7)
            field.setKeyboardTracking(False)
            field.setToolTip(tip)
            field.valueChanged.connect(lambda _value: self._typed(name))
            self.fields[name], self.labels[name] = field, (label, QLabel(label))
            form.addRow(self.labels[name][1], field)

        size("height", "Railing height", "From the line to the top of the railing")
        size("rail_width", "Rail width", "How wide the top rail is")
        size("rail_depth", "Rail thickness", "How thick the top rail is")
        self.round = QCheckBox("Round top rail")
        self.round.toggled.connect(lambda on: self._change(round=on))
        form.addRow(self.round)
        self.lower = QSpinBox()
        self.lower.setRange(0, 20)
        self.lower.setKeyboardTracking(False)
        self.lower.setToolTip("Thinner rails below the top one")
        self.lower.valueChanged.connect(lambda value: self._change(lower_rails=value))
        form.addRow("Lower rails", self.lower)
        size("post", "Post width", "How thick the posts are")
        size("spacing", "Post spacing", "The most space between two posts. Corners and ends always get one")
        self.fill = _small(QComboBox())
        for label, value in FILL_CHOICES:
            self.fill.addItem(label, value)
        self.fill.setToolTip("What is between the posts")
        self.fill.activated.connect(lambda _index: self._change(fill=self.fill.currentData()))
        form.addRow("Between posts", self.fill)
        size("picket", "Picket width", "How thick the thin uprights are")
        size("gap", "Picket spacing", "From one thin upright to the next")
        self.materials = []
        for label in ("Rails", "Posts", "Between"):
            box = _small(QComboBox())
            box.setToolTip("A material of its own for this part")
            box.activated.connect(lambda _index: self._change(materials=[item.currentData() for item in self.materials]))
            self.materials.append(box)
            form.addRow(label, box)

    def _typed(self, name: str):
        if not self.loading:
            self._change(**{name: self.fields[name].value() * self.window._unit_to_meters(self.window.display_unit)})

    def _change(self, **values):
        obj = self.window.active_object()
        if self.loading or obj is None or obj.spline is None or surface_maker(obj, "railing") is None:
            return
        self.window._run("railing_spline", {"object_id": obj.id, **values})
        self.refresh()  # a refused value goes back

    def refresh(self):
        obj = self.window.active_object()
        maker = surface_maker(obj, "railing") if obj is not None and obj.spline is not None else None
        if maker is None:
            return
        settings, self.loading = maker["parameters"], True
        try:
            for name, field in self.fields.items():
                field.setValue(settings[name] / self.window._unit_to_meters(self.window.display_unit))
                self.labels[name][1].setText(f"{self.labels[name][0]} ({self.window.display_unit})")
            self.round.setChecked(settings["round"])
            self.lower.setValue(settings["lower_rails"])
            self.fill.setCurrentIndex(self.fill.findData(settings["fill"]))
            for name in ("picket", "gap"):
                self.form.setRowVisible(self.fields[name], settings["fill"] == "pickets")
            for box, chosen in zip(self.materials, settings["materials"]):
                blocker = QSignalBlocker(box)
                box.clear()
                box.addItem("Same as the railing", None)
                for item, material in self.window.scene.materials.items():
                    box.addItem(material.name, item)
                box.setCurrentIndex(max(0, box.findData(chosen)))
                del blocker
        finally:
            self.loading = False
