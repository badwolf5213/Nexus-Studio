# SPDX-License-Identifier: GPL-2.0-or-later
"""The row of tool buttons above the views, so nothing but handles covers the model."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QFormLayout, QHBoxLayout, QLabel, QMenu, QPushButton, QSlider, QSpinBox, QToolButton, QVBoxLayout,
    QWidget, QWidgetAction,
)

from .drag_tools import TOOLS
from .smoothing_tools import MODES
from .snap_tools import SnapPanel


def panel_button(text: str, tip: str, panel: QWidget) -> QToolButton:
    """A button that opens a small panel, which stays open while its controls are used."""
    button = QToolButton()
    button.setText(text)
    button.setToolTip(tip)
    button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    menu = QMenu(button)
    holder = QWidgetAction(menu)
    holder.setDefaultWidget(panel)
    menu.addAction(holder)
    button.setMenu(menu)
    return button


class SmoothMenuPanel(QWidget):
    """Auto Smooth, Make Smooth and Make Sharp, with an Angle slider that shows its result live."""

    def __init__(self, window):
        super().__init__()
        self.window = window
        self._before = 0.0
        layout = QVBoxLayout(self)
        for mode, label, tip in MODES:
            button = QPushButton(label)
            button.setToolTip(tip)
            button.clicked.connect(lambda checked=False, chosen=mode: window.smoothing_tools.apply(chosen))
            layout.addWidget(button)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 180)
        self.slider.setMinimumWidth(180)
        self.slider.setToolTip("Auto Smooth with this angle: corners up to it look round, sharper ones stay hard")
        self.label = QLabel()
        form = QFormLayout()
        form.addRow(self.label, self.slider)
        layout.addLayout(form)
        self._show_angle(window.smooth_angle.value())
        window.smooth_angle.valueChanged.connect(self._show_angle)
        self.slider.sliderPressed.connect(self._press)
        self.slider.sliderMoved.connect(window.smoothing_tools.drag_angle)
        self.slider.sliderReleased.connect(self._release)
        self.slider.actionTriggered.connect(self._stepped)

    def _show_angle(self, value: float):
        self.label.setText(f"Angle {value:.0f}°")
        if not self.slider.isSliderDown():
            self.slider.setValue(round(value))

    def _press(self):
        self._before = self.window.smooth_angle.value()
        self.window.smoothing_tools.begin_angle()

    def _release(self):
        self.window.smoothing_tools.finish_angle(self.window.smooth_angle.value() != self._before)

    def _stepped(self, _action):
        if not self.slider.isSliderDown():  # a click beside the knob, or the arrow keys
            self.window.smooth_angle.setValue(self.slider.sliderPosition())


class ToolRow(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        def button(text, tip, action, checkable=True):
            made = QToolButton()
            made.setText(text)
            made.setToolTip(tip)
            made.setCheckable(checkable)
            made.clicked.connect(lambda _checked=False: (action(), self.refresh()))
            layout.addWidget(made)
            return made

        self.copy = button("Copy", "Click, then drag an arrow, ring or box to place a copy. "
                           "Shift + drag does the same.", window.toggle_copy_next)
        self.size = button("Size", "Show orange squares that change the size of a box, sphere or other starter shape",
                           window.shape_sizer.toggle)
        self.pulls = {tool: button(label, f"{tip}. {todo}", lambda chosen=tool: window.drag_tools.toggle(chosen))
                      for tool, (label, _mode, tip, todo) in TOOLS.items()}
        self.separate = QCheckBox("Each Polygon")
        self.separate.setToolTip("On: every polygon moves by itself. Off: polygons that touch move together")
        self.separate.toggled.connect(window.drag_tools.set_separate)
        layout.addWidget(self.separate)
        self.segments = QSpinBox()
        self.segments.setRange(1, 16)
        self.segments.setPrefix("Segments ")
        self.segments.setToolTip("1 cuts the edge off flat. More make it rounder")
        self.segments.setValue(window.bevel_segments.value())
        self.segments.valueChanged.connect(window.bevel_segments.setValue)
        window.bevel_segments.valueChanged.connect(self.segments.setValue)
        layout.addWidget(self.segments)
        self.soft = button("Soft Selection", "Nearby points follow the ones you move, less and less with distance. "
                           "Pick points, edges or polygons first. Drag the orange ring in the view to change how far "
                           "it reaches; the Modify tab has the rest.", window.soft_enabled.toggle)
        self.smooth = panel_button("Smooth", "Round off curves or keep edges hard", SmoothMenuPanel(window))
        layout.addWidget(self.smooth)
        layout.addSpacing(10)
        layout.addWidget(window.snap_toggle)
        layout.addWidget(window.snap_spacing)
        self.snap_settings = panel_button(
            "Snap Settings", "What to snap to, and the steps for turning and scaling", SnapPanel(window))
        self.angle = button("Angle Snap", "Turn in even steps (A)", window.angle_snap.toggle)
        self.percent = button("Percent Snap", "Scale in even steps (Ctrl+Shift+P)", window.percent_snap.toggle)
        layout.addWidget(self.snap_settings)
        layout.addSpacing(10)
        self.done = button("Done", "", window._leave_view_tools, checkable=False)
        layout.addStretch(1)
        for box in (window.soft_enabled, window.angle_snap, window.percent_snap):
            box.toggled.connect(lambda _on: self.refresh())
        self.refresh()

    def refresh(self):
        window, scene = self.window, self.window.scene
        whole = scene.selection_mode == "object"
        chosen = any(item in scene.objects for item in scene.selected_object_ids)
        for tool, made in self.pulls.items():  # each level shows its own tools, so the row stays short
            made.setVisible(window.drag_tools.fits(tool))
            made.setChecked(window.drag_tools.tool == tool)
        self.separate.setVisible(window.drag_tools.tool in ("extrude", "inset", "bevel"))
        self.segments.setVisible(window.drag_tools.tool == "chamfer")
        for made in (self.soft, self.angle, self.percent):  # these do nothing while a polygon or edge tool is on
            made.setVisible(window.drag_tools.tool is None)
        self.copy.setVisible(whole)
        self.size.setVisible(whole)
        self.copy.setEnabled(whole and chosen)
        self.copy.setChecked(window._copy_next)
        self.size.setEnabled(window.shape_sizer.drag is not None or window.shape_sizer.settings() is not None)
        self.size.setChecked(window.shape_sizer.on)
        self.soft.setEnabled(not whole)
        self.soft.setChecked(window.soft_enabled.isChecked())
        self.smooth.setEnabled(chosen)
        self.angle.setChecked(window.angle_snap.isChecked())
        self.percent.setChecked(window.percent_snap.isChecked())
        self.done.setVisible(window.shape_drawing.active or window.pivot_tools.on or window.attach_tools.on
                             or window.drag_tools.tool is not None)
        self.done.setToolTip("Stop placing the pivot" if window.pivot_tools.on else
                             "Stop joining objects" if window.attach_tools.on else
                             "Stop this tool. A right click in the view does the same." if window.drag_tools.tool else
                             "Stop drawing shapes. A right click in the view does the same.")
        for canvas in window._canvases.values():
            canvas.update()
