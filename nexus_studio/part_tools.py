# SPDX-License-Identifier: GPL-2.0-or-later
"""Copying polygons with the handles, typing exact values for points, edges and polygons, and their right-click menu."""

from __future__ import annotations

import copy
import uuid

import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QGridLayout, QLabel, QLineEdit, QMenu,
    QWidget,
)

from .joining import _check, _free_name, _part, used_points
from .soft_selection import component_vertices, world_points
from .viewport_render import object_world_matrix

LEVELS = (("vertex", "Vertex"), ("edge", "Edge"), ("border", "Border"), ("face", "Polygon"), ("element", "Element"))
_NAMES = {"vertex": "points", "edge": "edges", "face": "polygons"}
_FLAT = 1e-6  # meters; a selection thinner than this has no size to change


class PartTools:
    """One per window. Everything here works on the selected part of one object."""

    def __init__(self, window):
        self.window = window

    # -- copying polygons ----------------------------------------------------

    def can_copy(self) -> bool:
        scene = self.window.scene
        return scene.selection_mode == "face" and bool(scene.selected_face_indices)

    def begin_copy(self, drag) -> bool:
        """Show a loose copy that follows the drag. False, with the reason shown, when it cannot be copied."""
        window, scene = self.window, self.window.scene
        obj = scene.objects[drag["object_id"]]
        try:
            _check(obj)
        except ValueError as exc:
            window.statusBar().showMessage(f"{exc}.", 8000)
            return False
        faces = sorted(set(scene.selected_face_indices))
        indices = used_points(obj.mesh, faces)
        # Soft Selection has no part in this: the copy keeps its form.
        matrix, points, _indices, _weights = drag["component"]
        drag["component"] = matrix, points, np.array(indices, dtype=int), np.ones(len(indices))
        twin = copy.copy(obj)
        twin.id, twin.mesh, twin.modifiers = str(uuid.uuid4()), _part(obj.mesh, faces), []
        twin.below = None
        drag["part_copy"] = twin, faces
        return True

    def show_copy(self, drag, positions):
        twin = drag["part_copy"][0]
        twin.mesh.vertices = list(positions)  # in the order of used_points, like the copied mesh itself
        drag["stand_ins"][twin.id] = twin
        self.window.scene.objects[twin.id] = twin

    def _ask(self, name: str):
        """The Clone Part of Mesh window of 3ds Max: (as its own object, name), or ``None``."""
        dialog = QDialog(self.window)
        dialog.setWindowTitle("Copy Polygons")
        form = QFormLayout(dialog)
        title = QLineEdit(name)
        title.setMaxLength(500)
        inside = QCheckBox("Keep it in this object as a loose piece")
        inside.setToolTip("Off: the copy becomes a new object")
        inside.toggled.connect(lambda on: title.setEnabled(not on))
        form.addRow("Name", title)
        form.addRow(inside)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return not inside.isChecked(), title.text().strip()

    def finish_copy(self, object_id: str, faces, indices, positions):
        window, scene = self.window, self.window.scene
        obj = scene.objects.get(object_id)
        if obj is None:
            return
        answer = self._ask(_free_name(scene, f"{obj.name}_Part"))
        if answer is None:
            return
        separate, name = answer
        result = window._run("detach_faces", {
            "object_id": object_id, "face_indices": list(faces), "keep_original": True, "to_element": not separate,
            "vertex_indices": list(indices), "positions": list(positions), **({"name": name} if separate and name else {})})
        if result is not None:
            window.statusBar().showMessage(
                f"{scene.objects[scene.active_object_id].name} is a new object, and is selected." if separate else
                "The copy is part of the same object, and is selected.", 6000)

    # -- exact values --------------------------------------------------------

    def selected(self):
        """The object whose points, edges or polygons are selected, or ``None``."""
        scene = self.window.scene
        if scene.selection_mode == "object":
            return None
        obj = scene.objects.get(scene.component_object_id)
        return obj if obj is not None and component_vertices(scene) else None

    def _axes(self, obj):
        window = self.window
        return window.axis_tools.axes(window._canvases[window.layout.active_viewport_id].state, obj.id)

    def middle(self) -> tuple[float, float, float] | None:
        obj = self.selected()
        return self.window._gizmo_origin(obj.id) if obj is not None else None

    def size(self) -> tuple[float, float, float] | None:
        """How long, wide and high the selected part is along the directions of the handles, in meters."""
        obj, scene = self.selected(), self.window.scene
        if obj is None:
            return None
        chosen = component_vertices(scene)
        if obj.spline is not None:
            chosen = [index for index in chosen if index % 3 == 0]  # its points, without their handles
        spots = world_points(object_world_matrix(scene, obj.id), [obj.mesh.vertices[index] for index in chosen])
        along = spots @ np.array(self._axes(obj)).T
        return tuple(float(value) for value in np.ptp(along, axis=0))

    def change(self, what: str, axis: int, value: float) -> bool:
        """Apply one typed number. ``axis`` 3 means all sides; lengths are in meters."""
        window, obj = self.window, self.selected()
        if obj is None or window._move_drag is not None:
            return False
        try:
            origin, axes = self.middle(), self._axes(obj)
            only = [axis in (index, 3) for index in range(3)]
            if what in ("position", "move"):
                way = np.eye(3)[axis] if what == "position" else np.array(axes[axis])
                amount = value - origin[axis] if what == "position" else value
                operation, values, nothing = "move_object_world", {"delta": tuple((way * amount).tolist())}, abs(amount) < 1e-12
            elif what == "turn":
                operation, nothing = "rotate_object", value == 0.0
                values = {"delta_degrees": tuple(value if own else 0.0 for own in only)}
            else:
                if what == "size":
                    now = self.size()[axis]
                    if now < _FLAT:
                        return False
                    value = value / now
                operation, nothing = "scale_object", abs(value - 1.0) < 1e-12
                values = {"factors": tuple(value if own else 1.0 for own in only)}
            if nothing:
                return False
            drag = {"component": window._component_weights(), "origin": origin, "axes": [(None, way) for way in axes]}
            indices, positions = window._component_positions(drag, operation, values)
        except ValueError as exc:
            window.report_error(str(exc))
            return False
        done = window._run("set_component_positions", {
            "object_id": obj.id, "vertex_indices": indices, "positions": positions}) is not None
        if done:
            window.statusBar().showMessage(f"Changed {len(indices):,} point{'' if len(indices) == 1 else 's'}", 3000)
        return done

    # -- right-click menu ----------------------------------------------------

    def fill_menu(self, menu: QMenu) -> QMenu:
        """The tools of the current level, greyed out while they have nothing to work on."""
        window = self.window
        scene, tools, pull = window.scene, window.poly_tools, window.drag_tools.toggle
        level, some = scene.selection_mode, tools.selection() is not None
        menu.setToolTipsVisible(True)

        def add(label, action, tip, ready=some, where=menu):
            made = where.addAction(label, action)
            made.setToolTip(tip)
            made.setEnabled(ready)
            return made

        from .along_tools import LABEL as ALONG, TIP as ALONG_TIP
        from .crease_tools import CLEAR_TIP, CREASE_TIP, SELECT_TIP
        from .loop_clicks import CREATE_TIP, SWIFT_TIP
        from .loops import ADJUST
        from .poly_tool_panels import REPEAT_TIP, SPLIT_TIP, TURN_TIP, repeat_text
        if tools.last is not None:
            add(repeat_text(tools), tools.repeat, REPEAT_TIP)
            menu.addSeparator()
        if level == "face":
            add("Extrude", lambda: pull("extrude"), "Pull polygons out or push them in")
            add("Inset", lambda: pull("inset"), "Make a smaller polygon inside the selected ones")
            add("Bevel", lambda: pull("bevel"), "Pull polygons out, then make their end smaller or larger")
            add(ALONG, lambda: pull("along"), ALONG_TIP)
            menu.addSeparator()
            add("Copy", window.toggle_copy_next, "Then drag an arrow, ring or box to place the copy")
            add("Detach…", window.attach_tools.detach, "Split the selected polygons off")
        elif level == "edge":
            add("Chamfer", lambda: pull("chamfer"), "Cut off or round the selected edges")
            add("Connect", tools.connect, "Put new edges between the selected ones")
            add("Turn", tools.turn, TURN_TIP)
            add("Split", tools.split, SPLIT_TIP)
            add("Target Weld", lambda: pull("target"), "Drag an open border edge onto another one to join them", True)
            add("Bridge", window.bridge_selected_boundaries, "Join two open borders with new polygons")
            add("Crease", lambda: window.crease_tools.set(100), CREASE_TIP)
            add("Remove Crease", lambda: window.crease_tools.set(0), CLEAR_TIP)
            add("Mark Seam", lambda: window.uv_tools.mark("add"), "Cut the model open here when it is unwrapped")
            add("Clear Seam", lambda: window.uv_tools.mark("remove"), "No longer cut the model here")
            add("Cap Hole", window.fill_selected_boundary, "Close the selected open border with one polygon")
        else:
            add("Connect", tools.connect, "Put an edge between two selected points of the same polygon")
            add("Target Weld", lambda: pull("target"), "Drag a point onto another one to join them", True)
        add("Cut", lambda: pull("cut"), "Click spots on the model to cut its polygons along a line", True)
        add("Swift Loop", lambda: pull("swift"), SWIFT_TIP, True)
        add("Create", lambda: pull("create"), CREATE_TIP, True)
        if level != "vertex":
            row = menu.addMenu("Loop Tools")
            row.setToolTipsVisible(True)
            row.setEnabled(some)
            for how, label, tip in ADJUST:
                add(label, lambda chosen=how: tools.adjust(chosen), tip, some, row)
        add("Paint", lambda: pull("paint"), "Pull, push or smooth the surface with a brush. A selection limits it", True)
        if level != "face":
            from .poly_tool_panels import REMOVE_TIP
            add("Remove", tools.remove, REMOVE_TIP)
        add("Collapse", tools.collapse, "Shrink the selected part to one point in its middle")
        add("Make Planar", lambda: tools.make_planar(), "Flatten the selected part")
        if level != "edge":
            add("Relax", tools.relax, "Even out bumps")
        if level == "face":
            smooth = menu.addMenu("Smooth")
            smooth.setToolTipsVisible(True)
            smooth.setEnabled(some)
            from .smoothing_tools import MODES
            for mode, label, tip in MODES:
                add(label, lambda chosen=mode: window.smoothing_tools.apply(chosen), tip, some, smooth)
            add("Put Picture…", window.put_picture, "Choose a picture file for the selected polygons")
            add("Flip", window.flip_selected_faces, "Turn the selected polygons inside out")
            add("Unify Normals", window.unify_normals, "Turn every polygon that faces the wrong way, in the whole object", True)
        menu.addSeparator()
        add("Exact Values…", lambda: QTimer.singleShot(0, window.tool_row, window.tool_row.part_exact.showMenu),
            "Type the position, turn or size of the selected part")
        select = menu.addMenu("Select")
        select.setToolTipsVisible(True)
        from .poly_tool_panels import SELECTING
        for how, label, tip, only in SELECTING:
            if only is None or level in only:
                add(label, lambda chosen=how: tools.select(chosen), tip, some, select)
        if level == "face":
            add("Whole Element", window.select_connected_element, "Select everything connected to the selection",
                some, select)
        if level == "edge":
            add("Open Borders", window.select_open_borders, "Select every edge at the rim of a hole", True, select)
            add("Creased", window.crease_tools.select, SELECT_TIP, True, select)
        if level != "edge":
            menu.addSeparator()
            if level == "face":
                add("Delete Polygons", window.delete_selected_faces, "Remove the selected polygons")
            else:
                add("Delete Points", window.delete_selected_vertices,
                    "Remove the selected points and the polygons that touch them")
        from .poly_tool_panels import constraint_menu
        limits = constraint_menu(menu.addMenu("Constraints"), tools)
        limits.menuAction().setToolTip("Keep the points you move on their edges or on the surface")
        menu.addSeparator()
        levels = menu.addMenu("Edit Level")
        for name, label in LEVELS:
            made = levels.addAction(label, lambda chosen=name: window.set_edit_level(chosen))
            made.setCheckable(True)
            made.setChecked((window._whole_part or level) == name)
        menu.addAction(f"Stop Editing {_NAMES[level].title()}", lambda: window.set_edit_level("object"))
        return menu


class PartPanel(QWidget):
    """Exact Values, opened from the row above the views: the Transform Type-In of 3ds Max."""

    ROWS = (("position", "Position", "Where the middle of the selection is in the world"),
            ("move", "Move by", "Moves the selection this far, then goes back to zero"),
            ("turn", "Turn by", "Turns the selection around its middle, then goes back to zero"),
            ("size", "Size", "How long the selection is this way. It grows or shrinks around its middle"),
            ("scale", "Scale", "100% leaves it as it is, 200% makes it twice as large. Then it goes back to 100%"))

    def __init__(self, window):
        super().__init__()
        self.window, self.loading = window, False
        grid = QGridLayout(self)
        self.fields = {}
        for column, name in enumerate("XYZ"):
            grid.addWidget(QLabel(name), 0, column + 1)
        for row, (what, label, tip) in enumerate(self.ROWS, 1):
            grid.addWidget(QLabel(label), row, 0)
            for axis in range(3):
                self._field(grid, row, what, axis, tip)
        grid.addWidget(QLabel("Scale all"), len(self.ROWS) + 1, 0)
        self._field(grid, len(self.ROWS) + 1, "scale", 3, "Scales every side by the same amount")
        self.note = QLabel()
        self.note.setWordWrap(True)
        grid.addWidget(self.note, len(self.ROWS) + 2, 0, 1, 4)

    def _field(self, grid, row: int, what: str, axis: int, tip: str):
        field = QDoubleSpinBox()
        field.setKeyboardTracking(False)
        field.setToolTip(tip)
        field.setFixedWidth(field.fontMetrics().horizontalAdvance("-0000.0000 mm") + 44)  # with its arrows
        field.valueChanged.connect(lambda value: self._changed(what, axis, value))
        grid.addWidget(field, row, axis % 3 + 1)
        self.fields[what, axis] = field

    def showEvent(self, event):  # noqa: N802
        self.refresh()
        super().showEvent(event)

    def _changed(self, what: str, axis: int, value: float):
        if self.loading:
            return
        factor = {"turn": 1.0, "scale": 0.01}.get(what) or self.window._unit_to_meters(self.window.display_unit)
        self.window.part_tools.change(what, axis, value * factor)
        self.refresh()  # the steps go back to zero, and a refused value goes back too

    def refresh(self):
        window, tools = self.window, self.window.part_tools
        factor, unit = window._unit_to_meters(window.display_unit), window.display_unit
        middle, size = tools.middle(), tools.size()
        self.loading = True
        try:
            for (what, axis), field in self.fields.items():
                field.setEnabled(middle is not None and (what != "size" or size[axis] >= _FLAT))
                plain = what in ("turn", "scale")
                low, high = {"turn": (-36_000.0, 36_000.0), "scale": (0.1, 100_000.0)}.get(
                    what, (0.001 if what == "size" and field.isEnabled() else 0.0 if what == "size" else -1e6 / factor,
                           1e6 / factor))
                field.setDecimals(2 if plain else 4)
                field.setRange(low, high)
                field.setSingleStep(5.0 if plain else 0.1 / factor)
                field.setSuffix({"turn": "°", "scale": "%"}.get(what, f" {unit}"))
                field.setValue(100.0 if what == "scale" else 0.0 if middle is None or what in ("move", "turn") else
                               (middle if what == "position" else size)[axis] / factor)
            axes = window.axis_tools.combo.currentText() if window.axis_tools.combo is not None else "Local"
            self.note.setText(f"Position is measured in the world. The other rows follow the Axes list beside Scale, "
                              f"now {axes}.")
        finally:
            self.loading = False
