# SPDX-License-Identifier: GPL-2.0-or-later
"""The row of tool buttons above the views, so nothing but handles covers the model."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QMenu, QPushButton, QSlider, QSpinBox, QToolButton, QVBoxLayout,
    QWidget, QWidgetAction,
)

from .along_tools import ALIGN_TIP, fit_field
from .array_tools import TIP as ARRAY_TIP, TIPS as ARRAY_TIPS, ArrayPanel
from .arrays import KINDS as ARRAYS, MAX_COPIES
from .constraints import KINDS as CONSTRAINTS
from .deforms import NAMES as DEFORMS
from .ffd import NAMES as CAGES
from .drag_tools import MIRRORS, TOOLS
from .line_models import surface_maker
from .line_tools import BREAK_TIP, POINT_TYPES, TOUCHING_TIP, TRIM_TIP, WELD_TIP
from .mirrors import AXES
from .part_tools import PartPanel
from .paint_tools import LABELS as BRUSHES
from .picture_tools import SIZE_TIP as PICTURE_SIZE_TIP, PicturePanel
from .poly_tool_panels import SelectPanel, TidyPanel, constraint_menu
from .reference_pictures import SIDES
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
        self.window, self._loading = window, False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)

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
        self.size = button("Size", "Show orange squares that change the size of a starter shape, wall, door, window, staircase, railing or roof",
                           window.shape_sizer.toggle)
        self.undo_point = button("Undo Point", "Take back the last point of the line (Backspace)",
                                 lambda: window.drag_tools.line.undo_point() or window.shape_drawing.pen.undo_point(),
                                 checkable=False)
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
        self.add_point = button("Add", "Click on the line to add points. It keeps its form", lines.toggle_adding)
        self.delete_point = button("Delete", "Remove the selected points", lines.delete_points, checkable=False)
        self.close_line = button("Close Line", "Join the last point to the first", self._close_line, checkable=False)
        self.line_menu = QToolButton()
        self.line_menu.setText("Line Tools")
        self.line_menu.setToolTip("Fillet, Break, Trim, Weld, and open or close the line")
        self.line_menu.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.line_menu)
        menu.setToolTipsVisible(True)
        self.line_actions = {}
        for name, label, tip, action in (
                ("fillet", "Fillet", TOOLS["fillet"][2], lines.toggle_fillet),
                ("break", "Break", BREAK_TIP, lines.break_points),
                ("trim", "Trim", TRIM_TIP, lines.toggle_trimming),
                ("weld", "Weld", WELD_TIP, lines.toggle_welding),
                ("close", "Close Line", "Join the last point to the first, or open the line there", self._close_line)):
            self.line_actions[name] = menu.addAction(label, lambda chosen=action: (chosen(), self.refresh()))
            self.line_actions[name].setToolTip(tip)
        self.line_menu.setMenu(menu)
        layout.addWidget(self.line_menu)
        self.trim = button("Trim", TRIM_TIP, lines.toggle_trimming)
        self.weld = button("Weld", WELD_TIP, lines.toggle_welding)
        self.weld_touching = button("Weld Touching", TOUCHING_TIP, lines.weld_touching, checkable=False)
        self.attach = button("Attach", "Click other lines to make them part of this one. "
                             "A closed line inside another one becomes a hole",
                             lambda: window.attach_tools.set_on(not window.attach_tools.on))
        self.select = panel_button("Select", "Make the selection larger or smaller, or follow a row of edges or polygons",
                                   SelectPanel(window))
        layout.addWidget(self.select)
        self.pulls = {tool: button(label, f"{tip}. {todo}", lambda chosen=tool: window.drag_tools.toggle(chosen))
                      for tool, (label, _mode, tip, todo) in TOOLS.items() if tool not in DEFORMS and tool not in MIRRORS and tool not in ("array", "ffd", "slice")}
        self.deform = QToolButton()
        self.deform.setToolTip("Bend, Twist, Taper, Stretch or roughen the whole model. You can change or remove it later")
        self.deform.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.deform)
        menu.setToolTipsVisible(True)
        for tool, label in DEFORMS.items():
            made = menu.addAction(label, lambda chosen=tool: self._deform(chosen))
            made.setToolTip(TOOLS[tool][2])
            made.setCheckable(True)
        menu.addSeparator()
        for size, label in CAGES.items():
            menu.addAction(label, lambda chosen=size: (window.drag_tools.start_ffd(chosen), self.refresh())).setToolTip(
                f"{TOOLS['ffd'][2]}. This one has {size} points along each side")
        self.deform.setMenu(menu)
        layout.addWidget(self.deform)
        self.deform_axis = QToolButton()
        self.deform_axis.setToolTip("Which way it runs through the model. Z is up on most models")
        self.deform_axis.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.deform_axis)
        for axis in "XYZ":
            menu.addAction(axis, lambda chosen=axis: self._change_deform(axis=chosen))
        self.deform_axis.setMenu(menu)
        layout.addWidget(self.deform_axis)
        self.deform_limit = button("Limit Effect", "Change only the part between two orange squares. The rest follows "
                                   "without changing its form", self._toggle_limit)
        self.ffd_reset = button("Reset", "Put all control points back, in a cage that fits the model",
                                lambda: window.drag_tools.ffd.change(reset=True), checkable=False)
        self.mirror = QToolButton()
        self.mirror.setToolTip("Flip what is selected, or keep both halves of a model the same")
        self.mirror.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.mirror)
        menu.setToolTipsVisible(True)
        for tool in MIRRORS:
            made = menu.addAction(TOOLS[tool][0], lambda chosen=tool: self._deform(chosen))
            made.setToolTip(TOOLS[tool][2])
            made.setCheckable(True)
        self.mirror.setMenu(menu)
        layout.addWidget(self.mirror)
        self.mirror_axis = QToolButton()
        self.mirror_axis.setToolTip("Which way to flip. With two letters it is flipped both ways")
        self.mirror_axis.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.mirror_axis)
        for axis in AXES:
            menu.addAction(axis, lambda chosen=axis: self._mirror_axis(chosen))
        self.mirror_axis.setMenu(menu)
        layout.addWidget(self.mirror_axis)
        self.mirror_copy = button("Keep Original", "On: the original stays and a flipped copy is made. "
                                  "Off: the original itself is flipped",
                                  lambda: window.drag_tools.mirror.change(clone=not window.drag_tools.mirror.clone))
        self.mirror_offset = QDoubleSpinBox()
        self.mirror_offset.setPrefix("Offset ")
        self.mirror_offset.setDecimals(3)
        self.mirror_offset.setKeyboardTracking(False)
        self.mirror_offset.setToolTip("How far the result is moved. The orange square in the view does the same")
        self.mirror_offset.valueChanged.connect(self._mirror_offset)
        layout.addWidget(self.mirror_offset)
        self.mirror_flip = button("Flip", "Keep the other half of the model instead", self._flip_symmetry)
        self._build_array(window, layout, button)
        self._build_pictures(window, layout, button)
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
        self.along_pick = button("Pick Line", "Click this, then click another line in a view to follow that one instead",
                                 window.drag_tools.along.pick_again)
        self.along = {}
        for name, prefix, made in (("segments", "Segments ", QSpinBox()), ("taper", "Taper ", QDoubleSpinBox()),
                                   ("twist", "Twist ", QDoubleSpinBox())):
            made.setPrefix(prefix)
            fit_field(made, name)
            made.valueChanged.connect(lambda value, setting=name: self._change_along(**{setting: value}))
            layout.addWidget(made)
            self.along[name] = made
        self.along_align = QCheckBox("Align")
        self.along_align.setToolTip(f"Align to Face Normal. {ALIGN_TIP}")
        self.along_align.toggled.connect(lambda on: self._change_along(align=on))
        layout.addWidget(self.along_align)
        self.connect_points = button("Connect", "Put an edge between two selected points of the same polygon",
                                     window.poly_tools.connect, checkable=False)
        self.tidy = panel_button("Tidy Up", "Remove takes points or edges away without a hole, Collapse shrinks the selected part to one point, Make Planar flattens it, "
                                 "Loop Tools make a row of edges straight, round or evenly spaced, and Relax evens out bumps",
                                 TidyPanel(window))
        layout.addWidget(self.tidy)
        self.constraints = QToolButton()
        self.constraints.setToolTip("Constraints: keep the points you move on their edges or on the surface, so the "
                                    "model keeps its form. Preserve UVs keeps pictures in place")
        self.constraints.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.constraints.setMenu(constraint_menu(QMenu(self.constraints), window.poly_tools))
        layout.addWidget(self.constraints)
        self.part_panel = PartPanel(window)
        self.part_exact = panel_button("Exact", "Exact Values: type the position, turn or size of the selected part",
                                       self.part_panel)
        layout.addWidget(self.part_exact)
        self.fillet_radius = QDoubleSpinBox()
        self.fillet_radius.setPrefix("Radius ")
        self.fillet_radius.setDecimals(3)
        self.fillet_radius.setKeyboardTracking(False)
        self.fillet_radius.setToolTip("How round Round Off makes the selected corners. Dragging fills this in")
        self.fillet_radius.valueChanged.connect(self._fillet_radius)
        layout.addWidget(self.fillet_radius)
        self.round_off = button("Round Off", "Give the selected corners this radius",
                                window.drag_tools.round_off, checkable=False)
        self._build_brush(window, layout, button)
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
        self.segments.setKeyboardTracking(False)
        layout.addWidget(self.segments)
        self.depth = QSpinBox()
        self.depth.setKeyboardTracking(False)
        self.depth.setRange(-100, 100)
        self.depth.setSingleStep(10)
        self.depth.setPrefix("Depth ")
        self.depth.setSuffix(" %")
        self.depth.setToolTip("0 is flat, 50 is round, 100 keeps the sharp corner, below zero makes a hollow")
        self.depth.setValue(window.bevel_depth.value())
        self.depth.valueChanged.connect(window.bevel_depth.setValue)
        window.bevel_depth.valueChanged.connect(self.depth.setValue)
        layout.addWidget(self.depth)
        for made in (window.bevel_segments, window.bevel_depth):
            made.setKeyboardTracking(False)
            made.valueChanged.connect(lambda _value: (window.drag_tools.redo_chamfer(), self.refresh()))
        self.soft = button("Soft Selection", "Nearby points follow the ones you move, less and less with distance. "
                           "Pick points, edges or polygons first. Drag the orange ring in the view to change how far "
                           "it reaches; the Modify tab has the rest.", window.soft_enabled.toggle)
        self.smooth = panel_button("Smooth", "Round off curves or keep edges hard", SmoothMenuPanel(window))
        layout.addWidget(self.smooth)
        layout.addSpacing(10)
        layout.addWidget(window.snap_toggle)
        self.snap_settings = panel_button(
            "Snaps", "What to snap to, the grid step, Angle Snap (A) and Percent Snap (Ctrl+Shift+P)", SnapPanel(window))
        layout.addWidget(self.snap_settings)
        layout.addSpacing(10)
        self.done = button("Done", "", window._leave_view_tools, checkable=False)
        self.mirror_cancel = button("Cancel", "Take it back and stop", self._cancel_tool, checkable=False)
        self.measure_clear = button("Clear", "Remove all measurements from the views", window.measuring.clear,
                                    checkable=False)
        layout.addStretch(1)
        for box in (window.soft_enabled, window.angle_snap, window.percent_snap):
            box.toggled.connect(lambda _on: self.refresh())
        self.refresh()

    def _build_brush(self, window, layout, button):
        tool = window.drag_tools.painter
        self.brushes = {mode: button(label, tip, lambda chosen=mode: tool.change(mode=chosen))
                        for mode, (label, tip) in BRUSHES.items()}
        self.brush_size, self.brush_strength = QDoubleSpinBox(), QSpinBox()
        self.brush_size.setPrefix("Size ")
        self.brush_size.setDecimals(3)
        self.brush_size.setToolTip("How large the brush is. Ctrl + Shift + drag in a view changes it too")
        self.brush_size.valueChanged.connect(
            lambda value: self._loading or tool.change(radius=value * window._unit_to_meters(window.display_unit)))
        self.brush_strength.setRange(1, 100)
        self.brush_strength.setSingleStep(5)
        self.brush_strength.setPrefix("Strength ")
        self.brush_strength.setSuffix(" %")
        self.brush_strength.setToolTip("How much one touch of the brush changes")
        self.brush_strength.valueChanged.connect(lambda value: self._loading or tool.change(strength=value / 100.0))
        for made in (self.brush_size, self.brush_strength):
            made.setKeyboardTracking(False)
            layout.addWidget(made)

    def _refresh_brush(self, window):
        """Paint has one button for whole models and points. At the other levels it is in the right-click menu."""
        scene, tool = window.scene, window.drag_tools.painter
        painting = window.drag_tools.tool == "paint"
        model = window.drag_tools.deforms.model() if scene.selection_mode == "object" else None
        self.pulls["paint"].setVisible(painting or window.drag_tools.tool is None and not window.shape_drawing.active and (
            model is not None and model.spline is None or scene.selection_mode == "vertex" and window.drag_tools.fits("paint")
            and window.poly_tools.constraint == "none"))  # its longer text needs the room
        for made in (*self.brushes.values(), self.brush_size, self.brush_strength):
            made.setVisible(painting)
        if not painting:
            return
        self._only((self.pulls["paint"], *self.brushes.values(), self.brush_size, self.brush_strength, self.soft, self.done))
        for mode, made in self.brushes.items():
            made.setChecked(tool.mode == mode)
        factor, self._loading = window._unit_to_meters(window.display_unit), True
        self.brush_size.setRange(0.001, 10_000.0 / factor)
        self.brush_size.setSingleStep(max(0.001, round(0.1 * (tool.radius or 1.0) / factor, 3)))
        self.brush_size.setSuffix(f" {window.display_unit}")
        self.brush_size.setValue((tool.radius or 1.0) / factor)
        self.brush_strength.setValue(round(tool.strength * 100))
        self._loading = False

    def _build_array(self, window, layout, button):
        tool = window.drag_tools.array
        self.array = QToolButton()
        self.array.setToolTip(ARRAY_TIP)
        self.array.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.array)
        menu.setToolTipsVisible(True)
        for kind, label in ARRAYS.items():
            made = menu.addAction(label, lambda chosen=kind: (window.drag_tools.start_array(chosen), self.refresh()))
            made.setToolTip(ARRAY_TIPS[kind])
            made.setCheckable(True)
        self.array.setMenu(menu)
        layout.addWidget(self.array)
        self.array_axis = QToolButton()
        self.array_axis.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.array_axis)
        for axis in "XYZ":
            menu.addAction(axis, lambda chosen=axis: (tool.set_axis(chosen), self.refresh()))
        self.array_axis.setMenu(menu)
        layout.addWidget(self.array_axis)
        self.array_counts = []
        for index in range(3):
            count = QSpinBox()
            count.setKeyboardTracking(False)
            count.valueChanged.connect(lambda value, number=index: self._loading or tool.set_count(number, value))
            layout.addWidget(count)
            self.array_counts.append(count)
        self.array_pick = button("Pick", "", window.drag_tools.pick_for_array)
        self.array_turn = button("Turn Copies", "On: every copy turns along. Off: all of them face the same way",
                                 lambda: tool.change(turn=not tool.values.get("turn", True)))
        self.array_panel = ArrayPanel(window)
        self.array_exact = panel_button("Exact Values", "Type the distances and angles", self.array_panel)
        layout.addWidget(self.array_exact)

    def _build_pictures(self, window, layout, button):
        tool = window.picture_tools
        self.picture_add = QToolButton()
        self.picture_add.setText("Add Picture")
        self.picture_add.setToolTip("Choose which view the picture is for, and then the file")
        self.picture_add.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.picture_add)
        for side in SIDES:
            menu.addAction(side.title(), lambda chosen=side: tool.add(chosen))
        self.picture_add.setMenu(menu)
        self.picture_choice = QToolButton()
        self.picture_choice.setToolTip("Choose which picture to change. You can also click it in a flat view")
        self.picture_choice.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.picture_choice.setMenu(QMenu(self.picture_choice))
        self.picture_strength = QSpinBox()
        self.picture_strength.setRange(5, 100)
        self.picture_strength.setSingleStep(10)
        self.picture_strength.setPrefix("Strength ")
        self.picture_strength.setSuffix(" %")
        self.picture_strength.setKeyboardTracking(False)
        self.picture_strength.setToolTip("Lower lets more of the background through")
        self.picture_strength.valueChanged.connect(
            lambda value: self._loading or tool.change(opacity=value / 100.0))
        for made in (self.picture_add, self.picture_choice, self.picture_strength):
            layout.addWidget(made)
        self.picture_flip = button("Flip", "Swap left and right", lambda: tool.toggle("flipped"))
        self.picture_front = button("In Front", "On: the picture covers the model, so you can see its lines on top. "
                                    "Off: it stands behind the model", lambda: tool.toggle("in_front"))
        self.picture_size = button("Set Size", PICTURE_SIZE_TIP, tool.toggle_sizing)
        self.picture_length = QDoubleSpinBox()
        self.picture_length.setPrefix("Real Length ")
        self.picture_length.setDecimals(3)
        self.picture_length.setKeyboardTracking(False)
        self.picture_length.setToolTip("How far apart the two spots are in real life")
        self.picture_length.valueChanged.connect(
            lambda value: self._loading or tool.set_length(value * window._unit_to_meters(window.display_unit)))
        layout.addWidget(self.picture_length)
        self.picture_panel = PicturePanel(window)
        self.picture_exact = panel_button("Exact Values", "Type the position, size and turn, hide or lock the picture",
                                          self.picture_panel)
        layout.addWidget(self.picture_exact)
        self.picture_remove = button("Remove", "Take this picture out of the project (Delete). Undo brings it back",
                                     tool.remove, checkable=False)

    def _refresh_pictures(self, window):
        tool, picture = window.picture_tools, window.picture_tools.picture()
        ready = (self.picture_choice, self.picture_strength, self.picture_flip, self.picture_front, self.picture_size,
                 self.picture_exact, self.picture_remove)
        for made in (self.picture_add, self.picture_length, *ready):
            made.setVisible(False)
        if not tool.on:
            return
        if tool.sizing:  # one thing at a time, which also leaves room for the length
            self._only((self.picture_choice, self.picture_size, self.done,
                        *((self.picture_length,) if tool.length() else ())))
        else:
            self._only((self.picture_add, *(ready if picture is not None else ()), self.done))
        if picture is None:
            return
        self._loading = True
        pictures, menu = list(tool.all().values()), self.picture_choice.menu()
        self.picture_choice.setText(f"Picture {[item.id for item in pictures].index(picture.id) + 1} of {len(pictures)}")
        menu.clear()
        for item in pictures:
            made = menu.addAction(f"{item.side.title()}: {item.name[:40]}", lambda chosen=item.id: tool.choose(chosen))
            made.setCheckable(True)
            made.setChecked(item.id == picture.id)
        self.picture_strength.setValue(round(picture.opacity * 100))
        self.picture_flip.setChecked(picture.flipped)
        self.picture_front.setChecked(picture.in_front)
        self.picture_size.setChecked(tool.sizing)
        self.picture_size.setEnabled(not picture.locked)
        if tool.length():
            factor = window._unit_to_meters(window.display_unit)
            self.picture_length.setRange(0.001, 100_000.0 / factor)
            self.picture_length.setSingleStep(0.05 / factor)
            self.picture_length.setSuffix(f" {window.display_unit}")
            self.picture_length.setValue(tool.length() / factor)
        self.picture_panel.refresh()
        self._loading = False

    def _refresh_array(self, window, whole: bool, chosen: bool) -> bool:
        tools, tool = window.drag_tools, window.drag_tools.array
        kind = tool.kind if tools.tool == "array" else None
        ready = kind is not None and bool(tool.state["made"])
        self.array.setVisible(whole and not window.shape_drawing.active and (tools.tool is None or kind is not None))
        self.array.setEnabled(chosen)
        self.array.setText(ARRAYS[kind] if kind else "Array")
        for made, name in zip(self.array.menu().actions(), ARRAYS):
            made.setChecked(kind == name)
        self.array_axis.setVisible(ready and kind != "grid")
        self.array_pick.setVisible(kind in ("circle", "path"))
        self.array_pick.setChecked(kind is not None and tools.picking)
        self.array_turn.setVisible(ready and kind in ("circle", "path"))
        self.array_exact.setVisible(ready)
        for index, count in enumerate(self.array_counts):
            count.setVisible(ready and (index == 0 or kind == "grid"))
        if kind is None:
            return False
        values, self._loading = tool.values, True
        self.array_pick.setText("Pick Line" if kind == "path" else "Pick Center")
        self.array_pick.setToolTip("Click this, then click the line to put the copies along" if kind == "path" else
                                   "Click this, then click the object that should be in the middle, such as a table")
        if ready:
            self.array_axis.setText(f"Axis: {values.get('axis', 'X')}")
            self.array_axis.setToolTip({"row": "Which way the row runs", "circle": "What the copies turn around. Z is up",
                                        "path": "Which side of the object points along the line"}.get(kind, ""))
            self.array_turn.setChecked(values.get("turn", False))
            for index, count in enumerate(self.array_counts):
                count.setRange(1 if kind in ("grid", "path") else 2, MAX_COPIES)
                count.setPrefix(f"{'XYZ'[index]} " if kind == "grid" else "Count ")
                count.setToolTip("How many copies there are" if kind == "path" else
                                 "How many there are, the first one included")
                count.setValue(values["counts"][index] if kind == "grid" else values["count"])
            self.array_panel.refresh()
        self._loading = False
        return True

    def _cancel_tool(self):
        tools = self.window.drag_tools
        (tools.array if tools.tool == "array" else tools.mirror).abandon()

    def _refresh_measuring(self, window):
        """While measuring nothing else fits, so only its own buttons and the snaps stay."""
        measuring = window.measuring
        self.measure_clear.setVisible(measuring.on)
        self.measure_clear.setEnabled(bool(measuring.tapes))
        if not measuring.on:
            return
        self._only((self.measure_clear, self.done, self.snap_settings))

    def _only(self, kept):
        """Hide everything else in the row."""
        for index in range(self.layout().count()):
            made = self.layout().itemAt(index).widget()
            if made is not None:
                made.setVisible(made in kept and (made is not self.done or not self.done.isHidden()))

    def _changed_connect(self, **values):
        self.window.drag_tools.set_connect(**values)
        self.refresh()

    def _refresh_parts(self, window, whole: bool, line_chosen: bool):
        """The everyday tools for points, edges and polygons."""
        tool, found = window.drag_tools.tool, window.poly_tools.selection()
        shown = not whole and not line_chosen and tool is None and not window.shape_drawing.active
        self.select.setVisible(shown or tool == "connect")
        self.tidy.setVisible(shown)
        kind = window.poly_tools.constraint
        # Edges and polygons have many buttons already. There it is in the Modify tab and the right-click menu until it is on.
        self.constraints.setVisible(shown and (kind != "none" or window.scene.selection_mode == "vertex"))
        self.constraints.setText("Constraints" if kind == "none" else f"Constraint: {kind.title()}")
        for made, (own, _label, _tip) in zip(self.constraints.menu().actions(), CONSTRAINTS):
            made.setChecked(own == kind)
        self.constraints.menu().actions()[-1].setChecked(window.poly_tools.preserve_uvs)
        ready = not whole and window.part_tools.selected() is not None
        self.part_exact.setVisible(not whole and tool is None and not window.shape_drawing.active
                                   and not window.line_tools.clicking)
        self.part_exact.setEnabled(ready)
        if self.part_panel.isVisible():
            self.part_panel.refresh()
        self.connect_points.setVisible(shown and window.scene.selection_mode == "vertex")
        self.connect_points.setEnabled(found is not None and len(found[2]) > 1)
        self.connect_segments.setVisible(tool == "connect")
        self.connect_pinch.setVisible(tool == "connect" and window.drag_tools.segments > 1)
        for panel in (self.select, self.tidy):
            panel.menu().actions()[0].defaultWidget().refresh()

    def _change_along(self, **values):
        if not self._loading:
            self.window.drag_tools.along.change(**values)

    def _refresh_along(self, window):
        """Extrude Along Spline has its main settings here, so nobody has to scroll for them."""
        tools, own = window.drag_tools, (self.along_pick, *self.along.values(), self.along_align)
        for made in own:
            made.setVisible(tools.tool == "along")
        if tools.tool != "along":
            return
        settings, self._loading = tools.along.settings, True
        for name, made in self.along.items():
            made.setValue(settings[name])
        self.along_align.setChecked(settings["align"])
        self._loading = False
        self.along_pick.setChecked(tools.picking)
        self._only((self.pulls["along"], *own, self.done))

    def _fillet_radius(self, value: float):
        if not self._loading:
            self.window.drag_tools.radius = value * self.window._unit_to_meters(self.window.display_unit)

    def _refresh_fillet(self, window):
        tools = window.drag_tools
        for made in (self.fillet_radius, self.round_off):
            made.setVisible(tools.tool == "fillet")
        if tools.tool != "fillet":
            return
        factor, self._loading = window._unit_to_meters(window.display_unit), True
        self.fillet_radius.setRange(0.001, 100_000.0 / factor)
        self.fillet_radius.setSingleStep(0.05 / factor)
        self.fillet_radius.setSuffix(f" {window.display_unit}")
        self.fillet_radius.setValue(tools.radius / factor)
        self._loading = False
        self.round_off.setEnabled(bool(tools._parts()[1]))
        for made in (self.points, self.point_type, self.add_point, self.delete_point, self.line_menu):
            made.setVisible(False)

    def _deform(self, tool: str):
        if self.window.drag_tools.tool != tool:
            self.window.drag_tools.toggle(tool)
        self.refresh()

    def _change_deform(self, **values):
        tools, window = self.window.drag_tools, self.window
        item = tools.deforms.item(tools.tool)
        if item is not None:
            window._run("deform_object", {"object_id": window.scene.active_object_id, "kind": item["type"],
                                          "modifier_id": item["id"], **values})

    def _toggle_limit(self):
        item = self.window.drag_tools.deforms.item(self.window.drag_tools.tool)
        if item is not None:
            self._change_deform(limit=not item["parameters"]["limit"])

    def _refresh_deform(self, window, whole: bool, line_chosen: bool) -> bool:
        tools = window.drag_tools
        item = tools.deforms.item(tools.tool)
        fits = whole and tools.fits("bend")
        self.deform.setVisible(whole and not window.shape_drawing.active and (fits or not line_chosen)
                               and (tools.tool in (None, "ffd") or item is not None))
        self.deform.setEnabled(fits)
        caged = tools.ffd.item() if tools.tool == "ffd" else None
        self.deform.setText(DEFORMS[tools.tool] if item is not None else
                            CAGES[caged["parameters"]["size"]] if caged is not None else "Deform")
        self.ffd_reset.setVisible(caged is not None)
        for made, tool in zip(self.deform.menu().actions(), DEFORMS):
            made.setChecked(tools.tool == tool)
        for made in (self.deform_axis, self.deform_limit):
            made.setVisible(item is not None and item["type"] != "noise")
        if item is not None:
            self.deform_axis.setText(f"Axis: {item['parameters']['axis']}")
            self.deform_limit.setChecked(item["parameters"]["limit"])
        return item is not None or caged is not None

    def _mirror_axis(self, axis: str):
        tools = self.window.drag_tools
        if tools.tool == "mirror":
            tools.mirror.change(axis=axis)
        elif tools.tool == "slice":
            tools.slicer.change(axis=axis)
        else:
            tools.symmetry.change(axis=axis)
        self.refresh()

    def _mirror_offset(self, value: float):
        if not self._loading:
            window = self.window
            window.drag_tools.mirror.change(offset=value * window._unit_to_meters(window.display_unit))

    def _flip_symmetry(self):
        item = self.window.drag_tools.symmetry.item()
        if item is not None:
            self.window.drag_tools.symmetry.change(flip=not item["parameters"]["flip"])

    def _refresh_mirror(self, window, whole: bool, chosen: bool) -> bool:
        tools = window.drag_tools
        mirroring = tools.tool == "mirror"
        item = tools.symmetry.item() if tools.tool == "symmetry" else None
        cutting = tools.slicer.item() if tools.tool == "slice" else None
        self.mirror.setVisible(whole and not window.shape_drawing.active and (tools.tool is None or tools.tool in MIRRORS))
        self.mirror.setEnabled(chosen)
        self.mirror.setText("Symmetry" if item is not None else "Mirror")
        for made, tool in zip(self.mirror.menu().actions(), MIRRORS):
            made.setChecked(tools.tool == tool)
            made.setEnabled(whole and tools.fits(tool))
        for made in (self.mirror_copy, self.mirror_offset):
            made.setVisible(mirroring)
        self.mirror_cancel.setVisible(mirroring or tools.tool == "array")
        self.mirror_axis.setVisible(mirroring or item is not None or cutting is not None)
        self.mirror_flip.setVisible(item is not None)
        for made in self.mirror_axis.menu().actions():
            made.setVisible(mirroring or len(made.text()) == 1)
        if mirroring:
            factor, self._loading = window._unit_to_meters(window.display_unit), True
            self.mirror_axis.setText(f"Axis: {tools.mirror.axis}")
            self.mirror_copy.setChecked(tools.mirror.clone)
            self.mirror_offset.setRange(-100_000.0 / factor, 100_000.0 / factor)
            self.mirror_offset.setSingleStep(0.1 / factor)
            self.mirror_offset.setSuffix(f" {window.display_unit}")
            self.mirror_offset.setValue(tools.mirror.offset / factor)
            self._loading = False
        if item is not None:
            self.mirror_axis.setText(f"Axis: {item['parameters']['axis']}")
            self.mirror_flip.setChecked(item["parameters"]["flip"])
        if cutting is not None:
            self.mirror_axis.setText(f"Axis: {cutting['parameters']['axis']}")
        return mirroring or item is not None or cutting is not None

    def _close_line(self):
        pen = self.window.shape_drawing.pen
        if pen.points:
            pen.finish(True)
        else:
            self.window.line_tools.toggle_closed()

    def _refresh_lines(self, window):
        lines, pen = window.line_tools, window.shape_drawing.pen
        drawing = window.shape_drawing.penned
        line, editing = lines.chosen(), lines.editing() is not None and not window.shape_drawing.active
        cutting = window.drag_tools.tool in ("cut", "create")
        self.undo_point.setVisible(drawing or cutting)
        self.undo_point.setEnabled(bool(pen.points) or cutting and window.drag_tools.line.first is not None)
        self.points.setVisible(line is not None and not window.shape_drawing.active)
        self.points.setChecked(editing)
        for made in (self.point_type, self.add_point, self.delete_point, self.line_menu):
            made.setVisible(editing and lines.clicking in (None, "add"))
        for made in (self.weld, self.weld_touching):
            made.setVisible(editing and lines.clicking == "weld")
        self.weld.setChecked(lines.clicking == "weld")
        self.trim.setVisible(editing and lines.trimming)
        self.trim.setChecked(lines.trimming)
        self.line_actions["break"].setEnabled(lines.can_break())
        self.line_actions["close"].setText("Open Line" if editing and lines.is_closed() else "Close Line")
        self.add_point.setChecked(lines.adding)
        for made in (self.point_type, self.delete_point):
            made.setEnabled(bool(lines.numbers()))
        self.close_line.setVisible(drawing)  # for a finished line it is in Line Tools
        self.close_line.setEnabled(pen.can_close())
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
        self.snap_settings.setVisible(True)  # the picture buttons hide it
        whole = scene.selection_mode == "object"
        drawing, editing = self._refresh_lines(window)
        line_chosen = window.line_tools.chosen() is not None
        chosen = any(item in scene.objects for item in scene.selected_object_ids)
        for tool, made in self.pulls.items():  # each level shows its own tools, so the row stays short
            made.setVisible(window.drag_tools.fits(tool) and not window.shape_drawing.active
                            and (tool != "fillet" or window.drag_tools.tool == tool))  # else in Line Tools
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
        self._refresh_fillet(window)
        deforming = self._refresh_deform(window, whole, line_chosen)
        deforming = self._refresh_mirror(window, whole, chosen) or deforming
        deforming = self._refresh_array(window, whole, chosen) or deforming
        self.separate.setVisible(window.drag_tools.tool in ("extrude", "inset", "bevel"))
        self.segments.setVisible(window.drag_tools.tool == "chamfer")
        self.depth.setVisible(window.drag_tools.tool == "chamfer" and window.bevel_segments.value() > 1)
        self.soft.setVisible(window.drag_tools.tool is None and not drawing)  # does nothing while another tool is on
        if whole:
            self.soft.setVisible(False)  # works on points, edges and polygons
        if line_chosen:
            self.soft.setVisible(editing and not drawing and window.drag_tools.tool is None
                                 and window.line_tools.clicking in (None, "add"))  # works on points
        window.snap_toggle.setVisible(not lofting)  # shapes move in percent of the path
        self.attach.setVisible(line_chosen and whole and not drawing and window.drag_tools.tool is None)
        self.attach.setChecked(window.attach_tools.on)
        if scene.selection_mode == "vertex":
            self.smooth.setVisible(False)  # it works on polygons and edges
        polygons = scene.selection_mode == "face" and window.drag_tools.tool is None
        if not whole and not polygons:
            window._copy_next = False
        self.copy.setVisible((whole or polygons) and not drawing and not sweeping and not lofting and not deforming)
        if polygons and window.poly_tools.constraint != "none":  # its button needs the room; copies ignore it anyway
            for made in (self.copy, self.smooth, self.pulls["cut"]):
                made.setVisible(False)
        if scene.selection_mode == "edge" and window.drag_tools.tool != "target":
            self.pulls["target"].setVisible(False)  # no room: at this level it is in the Modify tab and the right-click menu
        for tool, level in (("swift", "edge"), ("create", None), ("along", None)):  # elsewhere in the Modify tab and the right-click menu
            if window.drag_tools.tool != tool and (
                    scene.selection_mode != level or window.drag_tools.tool is not None or window.poly_tools.constraint != "none"):
                self.pulls[tool].setVisible(False)
        if scene.selection_mode == "edge" and window.poly_tools.constraint != "none":
            self.smooth.setVisible(False)  # its button needs the room here too
        self.size.setVisible(whole and not drawing and not sweeping and not lofting and not deforming
                             and not (line_chosen and window.drag_tools.fits("bend")))  # Deform needs the room
        if deforming:  # Axis and Limit Effect need the room
            for made in (self.smooth, *self.pulls.values()):
                made.setVisible(False)
        if sweeping or lofting or deforming:  # Section, Pick Shape and Add Shape need the room
            self.points.setVisible(False)
        self.copy.setEnabled(whole and chosen or window.part_tools.can_copy())
        self.copy.setChecked(window._copy_next)
        self.size.setEnabled(window.shape_sizer.drag is not None or window.shape_sizer.shown() is not None)
        self.size.setChecked(window.shape_sizer.on)
        self.soft.setEnabled(not whole)
        self.soft.setChecked(window.soft_enabled.isChecked())
        self.smooth.setEnabled(chosen)
        steps = [name for name, box in (("Angle", window.angle_snap), ("Percent", window.percent_snap)) if box.isChecked()]
        self.snap_settings.setText(": ".join(("Snaps", ", ".join(steps))) if steps else "Snaps")  # seen without opening it
        self.done.setVisible(window.shape_drawing.active or window.pivot_tools.on or window.attach_tools.on
                             or window.drag_tools.tool is not None or window.line_tools.clicking is not None
                             or window.measuring.on or window.picture_tools.on or window.uvw_tools.on)
        self.done.setToolTip("Stop placing the pivot" if window.pivot_tools.on else
                             "Stop measuring. A right click in the view does the same." if window.measuring.on else
                             "Leave the pictures where they are and go on modeling" if window.picture_tools.on else
                             "Hide the orange frame. The picture stays as it is" if window.uvw_tools.on else
                             "Stop joining objects" if window.attach_tools.on else
                             "Make this cut and stop the tool" if window.drag_tools.tool == "cut" else
                             "Make this polygon and stop the tool" if window.drag_tools.tool == "create" else
                             "Stop this tool. A right click in the view does the same."
                             if window.drag_tools.tool or window.line_tools.clicking else
                             "Finish the line and stop drawing" if window.shape_drawing.penned else
                             "Stop drawing shapes. A right click in the view does the same.")
        self._refresh_brush(window)
        self._refresh_measuring(window)
        self._refresh_pictures(window)
        self._refresh_along(window)
        for canvas in window._canvases.values():
            canvas.update()
