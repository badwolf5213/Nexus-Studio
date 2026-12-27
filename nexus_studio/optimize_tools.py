# SPDX-License-Identifier: GPL-2.0-or-later
"""The settings of Optimize in the Modify tab: a slider that shows its result while it is dragged."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QCheckBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QSlider, QSpinBox, QWidget

from .optimize import LEAST, numbers

OPTIMIZE_TIP = ("Use fewer polygons but keep the form, colors and pictures. Fewer polygons usually mean a lower land impact.\n"
                "Your model itself stays as it is until you click Collapse")


def patiently(action):
    """A large model takes a few seconds the first time, so the pointer shows that Nexus is busy."""
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        return action()
    finally:
        QApplication.restoreOverrideCursor()


class OptimizePanel(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window, self.loading = window, False
        self.drag = None  # (object, its modifiers before)
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(1, 100)
        self.slider.setToolTip("Drag to the left for fewer polygons. The views show the result while you drag")
        self.slider.valueChanged.connect(self._slid)
        self.slider.sliderReleased.connect(self._released)
        self.keep = QDoubleSpinBox()
        self.keep.setRange(LEAST, 100.0)
        self.keep.setDecimals(1)
        self.keep.setSuffix(" %")
        self.keep.setKeyboardTracking(False)
        self.keep.setToolTip("How much of the model is kept")
        self.keep.valueChanged.connect(lambda value: self._change(keep=value))
        row = QHBoxLayout()
        row.addWidget(self.slider, 1)
        row.addWidget(self.keep)
        form.addRow("Keep", row)
        self.triangles = QSpinBox()
        self.triangles.setKeyboardTracking(False)
        self.triangles.setGroupSeparatorShown(True)
        self.triangles.setToolTip("How many triangles are left. Type the number you want")
        self.triangles.valueChanged.connect(self._wanted)
        form.addRow("Triangles", self.triangles)
        self.borders = QCheckBox("Keep Open Edges")
        self.borders.setToolTip("Leave the points around holes and open sides where they are, so parts that meet still fit")
        self.borders.toggled.connect(lambda on: self._change(borders=on))
        form.addRow(self.borders)
        self.note = QLabel()
        self.note.setWordWrap(True)
        form.addRow(self.note)
        self.full = 1
        self._soon = QTimer(self)
        self._soon.setSingleShot(True)
        self._soon.setInterval(30)
        self._soon.timeout.connect(self._preview)

    def _item(self):
        obj, item = self.window._selected_modifier()
        return (obj, item) if item is not None and item["type"] == "optimize" else (None, None)

    def _with(self, obj, item, values) -> list:
        return [{**other, "parameters": {**other["parameters"], **values}} if other["id"] == item["id"] else other
                for other in obj.modifiers]

    def _change(self, **values):
        obj, item = self._item()
        if self.loading or item is None or self.drag is not None:
            return
        if any(item["parameters"][name] != value for name, value in values.items()):
            self.window._run("set_object_modifiers", {"object_id": obj.id, "modifiers": self._with(obj, item, values)})
        self.refresh()  # a refused value goes back

    def _wanted(self, count: int):
        if not self.loading:
            self._change(keep=min(100.0, max(LEAST, 100.0 * count / self.full)))

    # -- the slider ----------------------------------------------------------

    def _slid(self, value: int):
        if self.loading:
            return
        if not self.slider.isSliderDown():  # a click beside the handle, the wheel or the arrow keys
            self._change(keep=float(value))
            return
        obj, item = self._item()
        if item is None:
            return
        if self.drag is None:
            self.drag = obj, obj.modifiers
        if not self._soon.isActive():
            self._soon.start()

    def _preview(self):
        obj, item = self._item()
        if self.drag is None or obj is not self.drag[0]:
            return
        obj.modifiers = self._with(obj, item, {"keep": float(self.slider.value())})
        self.window._refresh_transform_preview()
        self.refresh()

    def _released(self):
        self._soon.stop()
        drag, self.drag = self.drag, None
        if drag is None:
            return
        value = float(self.slider.value())
        drag[0].modifiers = drag[1]  # the change itself is one step for Undo
        if self.window.scene.objects.get(drag[0].id) is drag[0]:
            self._change(keep=value)
        self.window._refresh_transform_preview()

    def refresh(self):
        obj, item = self._item()
        if item is None:
            return
        settings, self.loading = item["parameters"], True
        try:
            before, after = numbers(obj, item["id"])
            self.full = max(1, before)
            if not self.slider.isSliderDown():
                self.slider.setValue(round(settings["keep"]))
            self.keep.setValue(settings["keep"])
            self.triangles.setRange(1, self.full)
            self.triangles.setSingleStep(max(1, self.full // 100))
            self.triangles.setValue(after)
            self.borders.setChecked(settings["borders"])
            text = f"{before:,} triangles before, {after:,} now."
            if after > 1.02 * self.full * settings["keep"] / 100.0 + 4:
                text += " Fewer would break the form" + (", or move the open edges." if settings["borders"] else ".")
            self.note.setText(text if item["enabled"] else f"{text} Turned off at the moment.")
        finally:
            self.loading = False
