# SPDX-License-Identifier: GPL-2.0-or-later
"""The settings of Sweep in the Modify tab, and the menu that chooses its section."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGridLayout, QHBoxLayout, QLabel, QMenu, QPushButton,
    QSpinBox, QToolButton, QWidget,
)

from .line_models import surface_maker
from .splines import MAX_STEPS
from .sweeps import CUSTOM, SECTIONS, sizes_of

_SIZES = (("radius", "Radius", "From the middle of the section to its outside"),
          ("length", "Length", "How tall the section is"),
          ("width", "Width", "How wide the section is"),
          ("thickness", "Thickness", "How thick the walls are"),
          ("corner_radius", "Corner Radius", "How far the corners are rounded. 0 keeps them sharp"),
          ("offset_x", "X Offset", "Move the section sideways from the line"),
          ("offset_y", "Y Offset", "Move the section up from the line"))
_ALIGN = ("Top left", "Top", "Top right", "Left", "Middle", "Right", "Bottom left", "Bottom", "Bottom right")
_SWITCHES = (("mirror_x", "Mirror sideways", "Swap the left and right side of the section"),
             ("mirror_y", "Mirror up", "Turn the section upside down"),
             ("smooth_section", "Smooth Section", "Round off curves around the section"),
             ("smooth_path", "Smooth Path", "Round off curves along the line"),
             ("cap_start", "Cap Start", "Close the model where the line starts"),
             ("cap_end", "Cap End", "Close the model where the line ends"),
             ("banking", "Banking", "Lean along with bends that also go up or down. Off keeps the section upright, "
              "for railings on stairs. Flat lines look the same either way"),
             ("flip", "Flip Normals", "Turn the surface inside out, when you see the wrong side"))


def section_menu(menu: QMenu, tools) -> None:
    """Fill a menu with the ready-made sections and Pick Shape."""
    menu.setToolTipsVisible(True)
    for name, (label, tip, _sizes) in SECTIONS.items():
        menu.addAction(label, lambda chosen=name: tools.set_section(chosen)).setToolTip(tip)
    menu.addSeparator()
    menu.addAction("Pick Shape", tools.start_picking).setToolTip(
        "Use a line you drew: click it in a view. Its form is copied")


class SweepPanel(QWidget):
    """Shown in the Modifier Stack while Sweep is chosen. Changes work at once."""

    def __init__(self, window):
        super().__init__()
        self.window, self.loading = window, False
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.form = form
        row = QHBoxLayout()
        self.section = QComboBox()
        self.section.setToolTip("The shape that runs along the line")
        for name, (label, tip, _sizes) in SECTIONS.items():
            self.section.addItem(label, name)
            self.section.setItemData(self.section.count() - 1, tip, 3)  # shown under the mouse
        self.section.addItem("Your Own Shape", CUSTOM)
        self.section.currentIndexChanged.connect(self._section_chosen)
        self.pick = QPushButton("Pick Shape")
        self.pick.setCheckable(True)
        self.pick.setToolTip("Click this, then click a line in a view to run its form along this line")
        self.pick.clicked.connect(lambda _checked=False: (window.drag_tools.start_picking(), self.refresh()))
        row.addWidget(self.section, 1)
        row.addWidget(self.pick)
        form.addRow("Section", row)
        self.fields, self.labels = {}, {}
        for name, label, tip in _SIZES:
            field = window._number(0.0, -100_000.0 if name.startswith("offset") else 0.0, 100_000_000.0)
            field.setToolTip(tip)
            self._add(name, label, field)
        self.scale = QDoubleSpinBox()
        self.scale.setRange(0.01, 1_000_000.0)
        self.scale.setSuffix(" %")
        self.scale.setToolTip("The size of your own shape. 100 is as large as you drew it")
        self._add("scale", "Size", self.scale)
        self.steps = QSpinBox()
        self.steps.setRange(0, MAX_STEPS)
        self.steps.setToolTip("How many corners round parts get. More looks rounder. "
                              "For your own shape, change the Steps of that line before picking it")
        self._add("steps", "Section steps", self.steps)
        self.angle = QDoubleSpinBox()
        self.angle.setRange(-360.0, 360.0)
        self.angle.setDecimals(1)
        self.angle.setToolTip("Turn the section around the line, in degrees")
        self._add("angle", "Angle", self.angle)
        grid = QGridLayout()
        grid.setSpacing(2)
        self.align = []
        for index, name in enumerate(_ALIGN):
            made = QToolButton()
            made.setText("•")
            made.setCheckable(True)
            made.setToolTip(f"{name} of the section runs along the line. Click again for its own middle point")
            made.clicked.connect(lambda checked, place=index: self._change(align=place if checked else -1))
            grid.addWidget(made, index // 3, index % 3)
            self.align.append(made)
        grid.setColumnStretch(3, 1)
        form.addRow("Pivot Alignment", grid)
        self.boxes, switches = {}, QGridLayout()
        for index, (name, label, tip) in enumerate(_SWITCHES):
            box = QCheckBox(label)
            box.setToolTip(tip)
            box.toggled.connect(lambda on, setting=name: self._change(**{setting: on}))
            switches.addWidget(box, index // 2, index % 2)
            self.boxes[name] = box
        form.addRow(switches)

    def _add(self, name: str, label: str, field):
        field.setKeyboardTracking(False)
        field.valueChanged.connect(lambda _value, setting=name: self._typed(setting))
        self.fields[name], self.labels[name] = field, (label, QLabel(label))
        self.form.addRow(self.labels[name][1], field)

    def _factor(self, name: str) -> float:
        if name == "scale":
            return 0.01
        return 1.0 if name in ("steps", "angle") else self.window._unit_to_meters(self.window.display_unit)

    def _typed(self, name: str):
        if not self.loading:
            value = self.fields[name].value()
            self._change(**{name: value if name == "steps" else value * self._factor(name)})

    def _change(self, **values):
        obj = self.window.active_object()
        if self.loading or obj is None or surface_maker(obj, "sweep") is None:
            return
        self.window._run("sweep_spline", {"object_id": obj.id, **values})
        self.refresh()  # a refused value goes back

    def _section_chosen(self):
        if self.loading:
            return
        name = self.section.currentData()
        self.window.drag_tools.set_section(name)
        self.refresh()

    def refresh(self):
        obj = self.window.active_object()
        maker = surface_maker(obj, "sweep") if obj is not None else None
        if maker is None:
            return
        settings, self.loading = maker["parameters"], True
        try:
            section = settings["section"]
            self.section.setCurrentIndex(self.section.findData(section))
            self.pick.setChecked(self.window.drag_tools.picking)
            shown = {*sizes_of(section), "offset_x", "offset_y", "angle"}
            if {"radius", "corner_radius"} & shown:
                shown.add("steps")
            for name, field in self.fields.items():
                self.form.setRowVisible(field, name in shown)
                field.setValue(settings[name] / self._factor(name) if name != "steps" else settings[name])
                label, widget = self.labels[name]
                widget.setText(f"{label} ({self.window.display_unit})" if any(name == size[0] for size in _SIZES) else label)
            for index, made in enumerate(self.align):
                made.setChecked(index == settings["align"])
            for name, box in self.boxes.items():
                box.setChecked(settings[name])
        finally:
            self.loading = False
