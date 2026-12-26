# SPDX-License-Identifier: GPL-2.0-or-later
"""Roofs on screen: the box in the Create tab, putting one on a room, the squares and the settings of Roof."""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QSignalBlocker
from PySide6.QtGui import QColor, QPen, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton, QWidget,
)

from .line_models import surface_maker
from .roofs import DEFAULTS, follows, handle_spots
from .shapes import SizeHandle
from .viewport_render import object_world_matrix, project_world_point
from .wall_tools import find_wall

KINDS = (("Gable", "gable", "Two slopes that meet at a ridge, with upright ends"),
         ("Hip", "hip", "Slopes on every side"),
         ("Shed", "shed", "One slope, from one side up to the other"),
         ("Flat", "flat", "Level, for modern houses"))


def roof_settings(obj) -> dict | None:
    """The settings of an object that is a roof now."""
    maker = surface_maker(obj, "roof") if obj is not None and obj.spline is not None else None
    return maker["parameters"] if maker is not None and maker["enabled"] else None


def roof_handles(obj) -> list[SizeHandle]:
    """A square on the ridge for the slope, and one at the eaves for the overhang."""
    settings, found = roof_settings(obj), []
    try:
        (top, away), (eave, out), up = handle_spots(obj, settings)
    except ValueError:
        return []
    if away > 1e-6:
        found.append(SizeHandle("pitch", "Slope", top, up, 1.0 / away))  # see pitched
    found.append(SizeHandle("overhang", "Overhang", eave, out, 1.0))
    return found


def pitched(before: float, rise: float) -> float:
    """The slope in degrees after the ridge went up by ``rise`` meters for every meter from the wall."""
    return min(max(math.degrees(math.atan(math.tan(math.radians(before)) + rise)), 1.0), 80.0)


class RoofPen:
    """Shows the roof on the room under the mouse. A click puts it there."""

    def __init__(self, drawing):
        self.drawing, self.window = drawing, drawing.window
        self.reset()

    def reset(self):
        self.wall = self._drawn = None

    def move(self, canvas, point):
        before, found = self.wall, find_wall(self.window, canvas, point)
        self.wall = found[0] if found else None
        if self.wall != before:
            self._drawn = self._preview() if self.wall else None
            self.drawing._show()

    def _preview(self):
        """(points in space, polygons) of the roof this wall would get, or ``None``."""
        from .roofs import _line_through, roofed, wall_outline
        from .walls import plan_of
        wall = self.window.scene.objects[self.wall]
        try:
            plan = plan_of(wall)
            mesh = roofed(*_line_through(wall_outline(wall)), {
                **DEFAULTS, **self.window.roof_box.settings(), "wall": plan.thickness, "direction": plan.up.tolist()})
        except ValueError:
            return None
        matrix = np.array(object_world_matrix(self.window.scene, self.wall))
        return (np.array(mesh.vertices) @ matrix[:3, :3].T + matrix[:3, 3]).tolist(), mesh.faces

    def press(self, canvas, point) -> bool:
        """True when a wall was clicked."""
        self.move(canvas, point)
        if self.wall is None:
            return False
        window = self.window
        name, generated = window._new_shape_name("roof")
        made = window._run("create_roof", {"wall_id": self.wall, "name": name, "settings": window.roof_box.settings()}) is not None
        if made and generated:
            window._advance_shape_name("roof")
        self.reset()
        self.drawing._show()
        if made:
            self.drawing.placed()
        return True

    def draw(self, painter, canvas):
        if self._drawn is not None and self.wall in self.window.scene.objects:
            draw_faces(painter, canvas, *self._drawn)


def draw_faces(painter, canvas, points, faces):
    size = max(1, canvas.width()), max(1, canvas.height())
    seen = [project_world_point(canvas.state, *size, tuple(point)) for point in points]
    painter.setPen(QPen(QColor("#ffe14d"), 1.2))
    painter.setBrush(QColor(57, 201, 183, 38))
    for face in faces:
        corners = [seen[index] for index in face]
        if all(corners):
            painter.drawPolygon(QPolygonF([QPointF(*corner[0]) for corner in corners]))


def _small(box: QComboBox) -> QComboBox:
    box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(8)
    return box


def _kinds() -> QComboBox:
    box = _small(QComboBox())
    for label, kind, about in KINDS:
        box.addItem(label, kind)
        box.setItemData(box.count() - 1, about, 3)
    return box


class RoofBox(QGroupBox):
    """The button in the Create tab."""

    def __init__(self, window):
        super().__init__("Roofs")
        self.window = window
        form, row = QFormLayout(self), QHBoxLayout()
        self.button, self.types = QPushButton("Roof"), _kinds()
        self.button.setToolTip("Click a room made with the Wall button to put a roof on it. The roof follows when the room "
                               "changes.\nOr drag from corner to corner beside it for a roof of its own")
        self.button.clicked.connect(lambda _checked=False: window.shape_drawing.start("roof"))
        self.types.setToolTip("Which kind of roof the button makes. The Modify tab can change it later")
        self.types.activated.connect(lambda _index: window.shape_drawing.kind == "roof" and window.shape_drawing.start("roof"))
        row.addWidget(self.button)
        row.addWidget(self.types, 1)
        form.addRow(row)

    def settings(self) -> dict:
        return {"kind": self.types.currentData()}


class RoofPanel(QWidget):
    """Shown in the Modifier Stack while Roof is chosen. Changes work at once."""

    def __init__(self, window):
        super().__init__()
        self.window, self.loading = window, False
        self.form = form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.fields, self.labels = {}, {}
        self.kind = _kinds()
        self.kind.activated.connect(lambda _index: self._change(kind=self.kind.currentData()))
        form.addRow("Roof type", self.kind)
        self.pitch = QDoubleSpinBox()
        self.pitch.setRange(1.0, 80.0)
        self.pitch.setDecimals(1)
        self.pitch.setKeyboardTracking(False)
        self.pitch.setToolTip("How steep the roof is")
        self.pitch.valueChanged.connect(lambda value: self._change(pitch=value))
        form.addRow("Slope (\u00b0)", self.pitch)

        def size(name, label, tip):
            field = window._number(0.0, 0.0, 1e7)
            field.setKeyboardTracking(False)
            field.setToolTip(tip)
            field.valueChanged.connect(lambda _value: self._typed(name))
            self.fields[name], self.labels[name] = field, (label, QLabel(label))
            form.addRow(self.labels[name][1], field)

        size("overhang", "Overhang", "How far the roof sticks out past the walls")
        size("thickness", "Roof thickness", "How thick the roof is")
        self.turn = QPushButton("Turn Roof")
        self.turn.setToolTip("Gable: let the ridge run the other way, on rooms with four corners.\n"
                             "Shed: let the roof go up from the next side")
        self.turn.clicked.connect(self._turn)
        form.addRow(self.turn)
        self.ends = QCheckBox("Close the ends")
        self.ends.setToolTip("Fill the open space between the walls and the roof")
        self.ends.toggled.connect(lambda on: self._change(ends=on))
        form.addRow(self.ends)
        size("wall", "Thickness of ends", "How thick the walls under the ends of the roof are")
        self.follow = QCheckBox("Follow the wall")
        self.follow.setToolTip("On: the roof changes along with the room it is on.\nEditing the points of the roof switches this off")
        self.follow.toggled.connect(lambda on: self._change(follow=on))
        form.addRow(self.follow)
        self.materials = []
        for label in ("Top", "Edges", "Ends"):
            box = _small(QComboBox())
            box.setToolTip({"Top": "A material of its own for the roof tiles", "Edges": "The underside and the rim",
                            "Ends": "The walls under the ends of the roof"}[label])
            box.activated.connect(lambda _index: self._change(materials=[item.currentData() for item in self.materials]))
            self.materials.append(box)
            form.addRow(label, box)

    def _maker(self):
        obj = self.window.active_object()
        return surface_maker(obj, "roof") if obj is not None and obj.spline is not None else None

    def _typed(self, name: str):
        if not self.loading:
            self._change(**{name: self.fields[name].value() * self.window._unit_to_meters(self.window.display_unit)})

    def _turn(self, _checked=False):
        maker = self._maker()
        if maker is not None:
            self._change(turn=(maker["parameters"]["turn"] + 1) % 1000)

    def _change(self, **values):
        if self.loading or self._maker() is None:
            return
        self.window._run("roof_spline", {"object_id": self.window.active_object().id, **values})
        self.refresh()  # a refused value goes back

    def refresh(self):
        from .walls import wall_of
        maker, obj = self._maker(), self.window.active_object()
        if maker is None:
            return
        settings, self.loading = maker["parameters"], True
        try:
            kind = settings["kind"]
            self.kind.setCurrentIndex(self.kind.findData(kind))
            self.pitch.setValue(settings["pitch"])
            for name, field in self.fields.items():
                field.setValue(settings[name] / self.window._unit_to_meters(self.window.display_unit))
                self.labels[name][1].setText(f"{self.labels[name][0]} ({self.window.display_unit})")
            self.ends.setChecked(settings["ends"])
            self.follow.setChecked(settings["outline"] is not None)
            self.form.setRowVisible(self.pitch, kind != "flat")
            self.form.setRowVisible(self.turn, kind in ("gable", "shed"))
            self.form.setRowVisible(self.ends, kind in ("gable", "shed"))
            self.form.setRowVisible(self.fields["wall"], kind in ("gable", "shed") and settings["ends"])
            self.form.setRowVisible(self.follow, follows(obj) or wall_of(self.window.scene, obj) is not None)
            for box, chosen in zip(self.materials, settings["materials"]):
                blocker = QSignalBlocker(box)
                box.clear()
                box.addItem("Same as the roof", None)
                for item, material in self.window.scene.materials.items():
                    box.addItem(material.name, item)
                box.setCurrentIndex(max(0, box.findData(chosen)))
                del blocker
        finally:
            self.loading = False
