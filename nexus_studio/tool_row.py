# SPDX-License-Identifier: GPL-2.0-or-later
"""The row of tool buttons above the views, so nothing but handles covers the model."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QFormLayout, QHBoxLayout, QLabel, QMenu, QPushButton, QSlider, QSpinBox, QToolButton, QVBoxLayout,
    QWidget, QWidgetAction,
)

from .drag_tools import TOOLS
from .line_models import surface_maker
from .line_tools import POINT_TYPES
from .poly_tool_panels import SelectPanel, TidyPanel
from .smoothing_tools import MODES
from .snap_tools import SnapPanel
from .sweep_tools import section_menu
from .sweeps import SECTIONS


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
        self.undo_point = button("Undo Point", "Take back the last point of the line (Backspace)",
                                 window.shape_drawing.pen.undo_point, checkable=False)
        lines = window.line_tools
        self.points = button("Edit Points", "Show the points of this line, to select and drag them",
                             lines.toggle_points)
        self.point_type = QToolButton()
        self.point_type.setText("Point Type")
        self.point_type.setToolTip("Choose how the line bends at the selected points")
        self.point_type.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.point_type)
        menu.setToolTipsVisible(True)
        for kind, label, tip in POINT_TYPES:
            menu.addAction(label, lambda chosen=kind: lines.set_type(chosen)).setToolTip(tip)
        self.point_type.setMenu(menu)
        layout.addWidget(self.point_type)
        self.add_point = button("Add Point", "Click on the line to add points. It keeps its form", lines.toggle_adding)
        self.delete_point = button("Delete Point", "Remove the selected points", lines.delete_points, checkable=False)
        self.close_line = button("Close Line", "Join the last point to the first", self._close_line, checkable=False)
        self.attach = button("Attach", "Click other lines to make them part of this one. "
                             "A closed line inside another one becomes a hole",
                             lambda: window.attach_tools.set_on(not window.attach_tools.on))
        self.select = panel_button("Select", "Make the selection larger or smaller, or follow a row of edges",
                                   SelectPanel(window))
        layout.addWidget(self.select)
        self.pulls = {tool: button(label, f"{tip}. {todo}", lambda chosen=tool: window.drag_tools.toggle(chosen))
                      for tool, (label, _mode, tip, todo) in TOOLS.items()}
        self.section = QToolButton()
        self.section.setToolTip("Choose the shape that runs along the line")
        self.section.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.section.setMenu(QMenu(self.section))
        section_menu(self.section.menu(), window.drag_tools)
        layout.addWidget(self.section)
        self.pick = button("Pick Shape", "Click this, then click a line you drew to run its form along this one",
                           window.drag_tools.start_picking)
        self.add_shape = button("Add Shape", "Click this, then click a line you drew. The first goes to the start of the "
                                "path and the second to its end", window.drag_tools.add_shape)
        self.loft_shape = QToolButton()
        self.loft_shape.setToolTip("Choose which shape to change. You can also click its square in a view")
        self.loft_shape.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.loft_shape.setMenu(QMenu(self.loft_shape))
        layout.addWidget(self.loft_shape)
        self.remove_shape = button("Remove Shape", "Take the chosen shape off the path",
                                   window.drag_tools.remove_shape, checkable=False)
        self.separate = QCheckBox("Each Polygon")
        self.separate.setToolTip("On: every polygon moves by itself. Off: polygons that touch move together")
        self.separate.toggled.connect(window.drag_tools.set_separate)
        layout.addWidget(self.separate)
        self.connect_points = button("Connect", "Put an edge between two selected points of the same polygon",
                                     window.poly_tools.connect, checkable=False)
        self.tidy = panel_button("Tidy Up", "Collapse shrinks the selected part to one point, Make Planar flattens it, and "
                                 "Relax evens out bumps",
                                 TidyPanel(window))
        layout.addWidget(self.tidy)
        self.connect_segments = QSpinBox()
        self.connect_segments.setRange(1, 64)
        self.connect_segments.setPrefix("Segments ")
        self.connect_segments.setToolTip("How many new edges there are between two selected ones")
        self.connect_segments.setKeyboardTracking(False)
        self.connect_segments.valueChanged.connect(lambda value: self._changed_connect(segments=value))
        self.connect_pinch = QSpinBox()
        self.connect_pinch.setRange(-100, 100)
        self.connect_pinch.setSingleStep(5)
        self.connect_pinch.setPrefix("Pinch ")
        self.connect_pinch.setToolTip("Below zero brings the new edges closer together, above zero spreads them")
        self.connect_pinch.setKeyboardTracking(False)
        self.connect_pinch.valueChanged.connect(lambda value: self._changed_connect(pinch=value / 100.0))
        layout.addWidget(self.connect_segments)
        layout.addWidget(self.connect_pinch)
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

    def _changed_connect(self, **values):
        self.window.drag_tools.set_connect(**values)
        self.refresh()

    def _refresh_parts(self, window, whole: bool, line_chosen: bool):
        """The everyday tools for points, edges and polygons."""
        tool, found = window.drag_tools.tool, window.poly_tools.selection()
        shown = not whole and not line_chosen and tool is None and not window.shape_drawing.active
        self.select.setVisible(shown or tool == "connect")
        self.tidy.setVisible(shown)
        self.connect_points.setVisible(shown and window.scene.selection_mode == "vertex")
        self.connect_points.setEnabled(found is not None and len(found[2]) > 1)
        self.connect_segments.setVisible(tool == "connect")
        self.connect_pinch.setVisible(tool == "connect" and window.drag_tools.segments > 1)
        for panel in (self.select, self.tidy):
            panel.menu().actions()[0].defaultWidget().refresh()

    def _close_line(self):
        pen = self.window.shape_drawing.pen
        if pen.points:
            pen.finish(True)
        else:
            self.window.line_tools.toggle_closed()

    def _refresh_lines(self, window):
        lines, pen = window.line_tools, window.shape_drawing.pen
        drawing = window.shape_drawing.kind == "line"
        line, editing = lines.chosen(), lines.editing() is not None and not window.shape_drawing.active
        self.undo_point.setVisible(drawing)
        self.undo_point.setEnabled(bool(pen.points))
        self.points.setVisible(line is not None and not window.shape_drawing.active)
        self.points.setChecked(editing)
        for made in (self.point_type, self.add_point, self.delete_point):
            made.setVisible(editing)
        self.add_point.setChecked(lines.adding)
        for made in (self.point_type, self.delete_point):
            made.setEnabled(bool(lines.numbers()))
        self.close_line.setVisible(drawing or editing)
        self.close_line.setEnabled(pen.can_close() if drawing else True)
        self.close_line.setText("Open Line" if editing and lines.is_closed() else "Close Line")
        self.smooth.setVisible(line is None and not drawing)  # that button is about surfaces
        return drawing, editing

    def _refresh_loft(self, tools):
        lofting, shapes = tools.tool == "loft", tools.shapes()
        for made in (self.add_shape, self.loft_shape, self.remove_shape):
            made.setVisible(lofting)
        self.loft_shape.setEnabled(bool(shapes))
        self.remove_shape.setEnabled(len(shapes) > 1)
        self.add_shape.setChecked(lofting and tools.picking)
        if lofting:
            chosen, menu = min(tools.loft_shape, len(shapes) - 1), self.loft_shape.menu()
            self.loft_shape.setText(f"Shape {chosen + 1} of {len(shapes)}" if shapes else "No Shapes")
            if len(menu.actions()) != len(shapes):
                menu.clear()
                for index in range(len(shapes)):
                    menu.addAction(f"Shape {index + 1}", lambda number=index: tools.choose_shape(number))
        return lofting

    def refresh(self):
        window, scene = self.window, self.window.scene
        whole = scene.selection_mode == "object"
        drawing, editing = self._refresh_lines(window)
        line_chosen = window.line_tools.chosen() is not None
        chosen = any(item in scene.objects for item in scene.selected_object_ids)
        for tool, made in self.pulls.items():  # each level shows its own tools, so the row stays short
            made.setVisible(window.drag_tools.fits(tool) and not window.shape_drawing.active)
            made.setChecked(window.drag_tools.tool == tool)
        sweeping = window.drag_tools.tool == "sweep"
        lofting = self._refresh_loft(window.drag_tools)
        self.section.setVisible(sweeping)
        self.pick.setVisible(sweeping)
        self.pick.setChecked(window.drag_tools.picking)
        maker = surface_maker(window.line_tools.chosen(), "sweep") if sweeping and line_chosen else None
        name = maker["parameters"]["section"] if maker else ""
        self.section.setText(f"Section: {SECTIONS[name][0] if name in SECTIONS else 'Your Own'}")
        self._refresh_parts(window, whole, line_chosen)
        self.separate.setVisible(window.drag_tools.tool in ("extrude", "inset", "bevel"))
        self.segments.setVisible(window.drag_tools.tool == "chamfer")
        for made in (self.soft, self.angle, self.percent):  # these do nothing while a polygon or edge tool is on
            made.setVisible(window.drag_tools.tool is None and not drawing)
        if line_chosen:
            self.soft.setVisible(editing and not drawing)  # works on points
            self.percent.setVisible(False)
            self.angle.setVisible(False)  # also in Snap Settings; the line tools need the room
        for made in (window.snap_toggle, window.snap_spacing):
            made.setVisible(not lofting)  # shapes move in percent of the path
        self.attach.setVisible(line_chosen and whole and not drawing and window.drag_tools.tool is None)
        self.attach.setChecked(window.attach_tools.on)
        if drawing or not whole:  # the buttons of this level need the room; Snap Settings has these two as well
            self.angle.setVisible(drawing)
            self.percent.setVisible(False)
        self.copy.setVisible(whole and not drawing and not sweeping and not lofting)
        self.size.setVisible(whole and not drawing and not sweeping and not lofting)
        if sweeping or lofting:  # Section, Pick Shape and Add Shape need the room
            self.points.setVisible(False)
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
                             or window.drag_tools.tool is not None or window.line_tools.adding)
        self.done.setToolTip("Stop placing the pivot" if window.pivot_tools.on else
                             "Stop joining objects" if window.attach_tools.on else
                             "Stop this tool. A right click in the view does the same."
                             if window.drag_tools.tool or window.line_tools.adding else
                             "Finish the line and stop drawing" if window.shape_drawing.kind == "line" else
                             "Stop drawing shapes. A right click in the view does the same.")
        for canvas in window._canvases.values():
            canvas.update()
