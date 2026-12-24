# SPDX-License-Identifier: GPL-2.0-or-later
"""The Snap button in the views, its settings, and the marker on the spot things stick to.

As in 3ds Max there are three separate snaps: one for moving, one for turning and one for
scaling. The Snap button always means the one for the tool in use.
"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPen, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox, QDoubleSpinBox, QFormLayout, QLabel, QMenu, QToolButton, QVBoxLayout, QWidget, QWidgetAction,
)

from .snapping import POINTS, SnapGeometry
from .soft_selection import component_vertices
from .viewport_render import project_world_point

# (kind, button, name of one, explanation, on from the start)
KINDS = (("grid", "Grid", "Grid", "Land on the steps of the grid when nothing else is near", True),
         ("vertex", "Points", "Point", "Stick to the corners of other objects", True),
         ("midpoint", "Middles", "Middle", "Stick to the middle of an edge", True),
         ("edge", "Edges", "Edge", "Stick anywhere along an edge", False),
         ("face", "Faces", "Face", "Stick anywhere on a surface", False),
         ("center", "Face Centers", "Face center", "Stick to the middle of a polygon", False),
         ("pivot", "Pivots", "Pivot", "Stick to the pivot of another object", False))
_NAMES = {kind: name for kind, _label, name, _tip, _on in KINDS}
SNAP_TIP = ("Snap: move, turn or scale in exact steps. While moving, put the pointer on a corner of another "
            "object to stick to it. To move an object by one of its corners, drag that corner.")
ANGLE_TIP = "Drag left or right: how many degrees each step turns"
PERCENT_TIP = "Drag left or right: how much each step scales"
GRAB_TIP = "Drag this spot onto another object"
_COLOR = QColor("#ffe14d")


class SnapTools:
    """One per window: what is switched on, where to stick, and the marker to show."""

    def __init__(self, window):
        self.window = window
        self.shown = None  # the Snap marked in the views
        self._everything = (None, None)
        self._own = (None, None)

    # -- switches ----------------------------------------------------------

    def _toggle_for(self, tool):
        window = self.window
        return {"rotate": window.angle_snap, "scale": window.percent_snap}.get(tool, window.snap_toggle)

    def current_tool(self) -> str:
        """Which of the three snaps the Snap button means now."""
        window = self.window
        if window.shape_drawing.active or window.shape_sizer.on:
            return "move"
        tool = window.transform_tool.currentData()
        return tool if tool in ("rotate", "scale") else "move"

    def is_on(self, tool: str | None = None) -> bool:
        return self._toggle_for(tool or self.current_tool()).isChecked()

    def toggle(self):
        self._toggle_for(self.current_tool()).toggle()

    def kinds(self) -> set[str]:
        return {kind for kind, box in self.window.snap_kinds.items() if box.isChecked()}

    def step(self, value: float) -> float:
        """Round to the grid when that is switched on."""
        if not self.window.snap_kinds["grid"].isChecked():
            return value
        spacing = self.window.snap_spacing.value()
        return round(value / spacing) * spacing

    # -- where to stick ----------------------------------------------------

    def everything(self) -> SnapGeometry:
        window = self.window
        key = (window.scene, window._scene_generation, window.scene.selection_mode, window.scene.component_object_id)
        if self._everything[0] != key:
            self._everything = (key, SnapGeometry(window.scene, window._mesh_display_cache))
        return self._everything[1]

    def others(self, moving_ids, part=None) -> SnapGeometry:
        """Everything except what moves: whole objects with their children, or some points of one mesh."""
        scene = self.window.scene
        if part is not None:
            object_id, indices = part
            usable = {item: True for item in scene.objects}
            still = np.ones(len(scene.objects[object_id].mesh.vertices), dtype=bool)
            still[indices] = False
            usable[object_id] = still
        else:
            moving = self._with_children(moving_ids)
            usable = {item: True for item in scene.objects if item not in moving}
        return SnapGeometry(scene, self.window._mesh_display_cache, usable)

    def _with_children(self, object_ids) -> set[str]:
        scene, found = self.window.scene, set(object_ids)
        for start in scene.objects:
            chain, current = [], start
            while current is not None and current not in found and current not in chain:
                chain.append(current)
                current = scene.objects[current].parent_id if current in scene.objects else None
            if current in found:
                found.update(chain)
        return found

    @staticmethod
    def _look(geometry, canvas, point: QPointF, kinds):
        return geometry.find(canvas.state, max(1, canvas.width()), max(1, canvas.height()), point.x(), point.y(), kinds)

    def target(self, canvas, point: QPointF, geometry=None):
        """Return the spot to stick to under the pointer, and mark it. ``None`` when there is none."""
        kinds = self.kinds() - {"grid"}
        found = None
        if self.is_on("move") and kinds:
            found = self._look(geometry or self.everything(), canvas, point, kinds)
        self.shown = found
        return found

    def grab_at(self, canvas, point: QPointF):
        """Return the spot of the selection under the pointer, so it can be moved by that spot."""
        window, scene = self.window, self.window.scene
        kinds = self.kinds() & set(POINTS)
        if (not window.snap_toggle.isChecked() or not kinds or window._gizmo_tool() != "move"
                or window.shape_drawing.active or window.rotate_view_action.isChecked()):
            return None
        chosen = (tuple(scene.selected_vertex_indices), tuple(scene.selected_edges), tuple(scene.selected_face_indices))
        key = (scene, window._scene_generation, scene.selection_mode, scene.component_object_id,
               tuple(scene.selected_object_ids), chosen)
        if self._own[0] != key:
            if scene.selection_mode == "object":
                usable = {item: True for item in self._with_children(scene.selected_object_ids)}
            else:
                obj = scene.objects.get(scene.component_object_id)
                if obj is None:
                    return None
                flags = np.zeros(len(obj.mesh.vertices), dtype=bool)
                flags[component_vertices(scene)] = True
                usable = {obj.id: flags}
            self._own = (key, SnapGeometry(scene, window._mesh_display_cache, usable, whole_surfaces=True))
        return self._look(self._own[1], canvas, point, kinds)

    # -- marker ------------------------------------------------------------

    def clear(self):
        if self.shown is not None:
            self.shown = None
            for canvas in self.window._canvases.values():
                canvas.update()

    def draw(self, painter, canvas, spot=None):
        """Mark a spot: a square on points, a triangle on middles, a circle elsewhere."""
        spot = spot or self.shown
        if spot is None:
            return None
        placed = project_world_point(canvas.state, max(1, canvas.width()), max(1, canvas.height()), spot.point)
        if placed is None:
            return None
        x, y = placed[0]
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for pen in (QPen(QColor("#101820"), 5), QPen(_COLOR, 2.4)):
            painter.setPen(pen)
            if spot.kind == "vertex":
                painter.drawRect(QRectF(x - 7, y - 7, 14, 14))
            elif spot.kind == "midpoint":
                painter.drawPolygon(QPolygonF([QPointF(x, y - 9), QPointF(x + 9, y + 7), QPointF(x - 9, y + 7)]))
            else:
                painter.drawEllipse(QPointF(x, y), 8, 8)
        return QPointF(x + 14, y - 26), _NAMES[spot.kind]


class SnapPanel(QWidget):
    """All snap settings in one place, opened from the top bar."""

    def __init__(self, window):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("While moving and drawing, snap to:"))
        window.snap_kinds = {}
        for kind, label, _name, tip, on in KINDS:
            box = QCheckBox(label)
            box.setChecked(on)
            box.setToolTip(tip)
            layout.addWidget(box)
            window.snap_kinds[kind] = box
        form = QFormLayout()
        window.angle_snap = QCheckBox("Angle Snap")
        window.angle_snap.setToolTip("Turn in even steps (A)")
        window.angle_step = QDoubleSpinBox()
        window.angle_step.setRange(0.5, 180.0)
        window.angle_step.setDecimals(1)
        window.angle_step.setSuffix("°")
        window.angle_step.setValue(5.0)
        window.percent_snap = QCheckBox("Percent Snap")
        window.percent_snap.setToolTip("Scale in even steps (Ctrl+Shift+P)")
        window.percent_step = QDoubleSpinBox()
        window.percent_step.setRange(1.0, 100.0)
        window.percent_step.setDecimals(0)
        window.percent_step.setSuffix(" %")
        window.percent_step.setValue(10.0)
        form.addRow(window.angle_snap, window.angle_step)
        form.addRow(window.percent_snap, window.percent_step)
        layout.addLayout(form)
        self.boxes = (window.snap_toggle, *window.snap_kinds.values(), window.angle_snap, window.percent_snap)
        for box in self.boxes:
            box.toggled.connect(lambda _on: self._changed(window))
        for field in (window.angle_step, window.percent_step):
            field.valueChanged.connect(lambda _value: self._changed(window))

    @staticmethod
    def _changed(window):
        window.snapping.clear()
        window._schedule_session_save()
        for canvas in window._canvases.values():
            canvas.update()


def snap_menu_button(window) -> QToolButton:
    button = QToolButton()
    button.setText("Snap Settings ▾")
    button.setToolTip("What to snap to, and the steps for turning and scaling")
    button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    menu = QMenu(button)
    holder = QWidgetAction(menu)  # a panel instead of menu lines, so it stays open while choosing
    holder.setDefaultWidget(SnapPanel(window))
    menu.addAction(holder)
    button.setMenu(menu)
    return button
