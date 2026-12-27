# SPDX-License-Identifier: GPL-2.0-or-later
"""Crease in the window: its row in Edit Part at the Edge level, and the creased edges in the 3D views."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QGridLayout, QLabel, QPushButton, QSlider, QSpinBox, QWidget

from .creases import real_creases
from .uv_tools import EdgeLines

CREASE_TIP = "Keep the selected edges sharp when Subdivision rounds the model. 0% is round, 100% is fully sharp"
CLEAR_TIP = "Let Subdivision round the selected edges again"
SELECT_TIP = "Select every creased edge of this model"
_COLOR = QColor("#5aa9ff")


class CreaseTools:
    """One per window."""

    def __init__(self, window):
        self.window, self._lines, self._known = window, EdgeLines(), None

    def weights(self, mesh) -> dict:
        known = self._known
        if known is None or known[0] is not mesh.creases or known[1] is not mesh.faces:
            known = self._known = mesh.creases, mesh.faces, real_creases(mesh)
        return known[2]

    def chosen(self):
        """(object, selected edges), or ``None``."""
        found = self.window.poly_tools.selection()
        return (found[0], [(min(edge), max(edge)) for edge in found[2]]) if found is not None and found[1] == "edge" else None

    def set(self, percent: float) -> bool:
        found = self.chosen()
        if found is None:
            self.window.report_error("Select some edges first.")
            return False
        obj, edges = found
        window = self.window
        if window._run("set_crease", {"object_id": obj.id, "edges": [list(edge) for edge in edges],
                                      "weight": percent / 100.0}) is None:
            return False
        count = f"{len(edges):,} edge{'' if len(edges) == 1 else 's'}"
        text = f"{count} creased {percent:.0f}%" if percent else f"{count} no longer creased"
        obj = window.scene.objects[obj.id]
        if percent and not any(item["type"] == "subdivision" and item["enabled"] for item in obj.modifiers):
            text += ". It shows once the model has Subdivision, from the Modifier List"
        elif percent:
            text += ". Click Object in the Modify tab to see the rounded model"
        window.statusBar().showMessage(text, 8000)
        return True

    def select(self):
        obj = self.window.active_object()
        if obj is None:
            self.window.report_error("Select a model first.")
            return
        result = self.window._run("select_creased_edges", {"object_id": obj.id})
        if result is not None:
            count = result.details["selected_count"]
            self.window.statusBar().showMessage(f"Selected {count:,} creased edge{'' if count == 1 else 's'}" if count
                                                else "This model has no creased edges", 5000)

    def draw(self, painter, canvas):
        """The creased edges as blue lines while edges are edited, thicker where they are sharper."""
        window = self.window
        obj = window.active_object()
        if (obj is None or not obj.mesh.creases or obj.hidden or window.scene.selection_mode != "edge"
                or window._viewer_morph_reference_preview is not None):
            return
        weights = self.weights(obj.mesh)
        self._lines.draw(painter, canvas, window.scene, obj, obj.mesh.creases, lambda: list(weights), _COLOR,
                         [1.5 + 2.5 * weight for weight in weights.values()])


class CreaseRow(QWidget):
    """A slider and a number for the selected edges. Every change works at once."""

    def __init__(self, window):
        super().__init__()
        self.window, self.loading = window, False
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.addWidget(QLabel("Crease"), 0, 0)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setPageStep(25)
        self.number = QSpinBox()
        self.number.setRange(0, 100)
        self.number.setSingleStep(10)
        self.number.setSuffix("%")
        self.number.setKeyboardTracking(False)
        for made in (self.slider, self.number):
            made.setToolTip(CREASE_TIP)
        self.slider.sliderMoved.connect(self._show)
        self.slider.sliderReleased.connect(lambda: self._set(self.slider.value()))
        self.slider.valueChanged.connect(lambda value: None if self.slider.isSliderDown() else self._set(value))
        self.number.valueChanged.connect(self._set)
        grid.addWidget(self.slider, 0, 1)
        grid.addWidget(self.number, 0, 2)
        self.select = QPushButton("Select Creased")
        self.select.setToolTip(SELECT_TIP)
        self.select.clicked.connect(lambda _checked=False: window.crease_tools.select())
        grid.addWidget(self.select, 1, 0, 1, 3)
        grid.setColumnStretch(1, 1)

    def _show(self, value: int):
        """The number follows while the slider is dragged; the model changes when it is let go."""
        self.loading = True
        self.number.setValue(value)
        self.loading = False

    def _set(self, value: int):
        if self.loading:
            return
        found = self.window.crease_tools.chosen()
        if found is not None:
            known = self.window.crease_tools.weights(found[0].mesh)
            if any(round(100.0 * known.get(edge, 0.0)) != value for edge in found[1]):
                self.window.crease_tools.set(value)
        self.refresh()

    def refresh(self):
        """Edges with different creases show the strongest one."""
        if self.slider.isSliderDown():
            return
        found, obj = self.window.crease_tools.chosen(), self.window.active_object()
        weight = 0.0
        if found is not None:
            known = self.window.crease_tools.weights(found[0].mesh)
            weight = max(known.get(edge, 0.0) for edge in found[1])
        self.loading = True
        for made in (self.slider, self.number):
            made.setEnabled(found is not None)
            made.setValue(round(100.0 * weight))
        self.select.setEnabled(obj is not None and bool(obj.mesh.creases))
        self.loading = False
