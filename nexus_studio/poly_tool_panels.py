# SPDX-License-Identifier: GPL-2.0-or-later
"""Buttons for the everyday polygon tools, and joining points by dragging one onto another.

The same buttons are in the row above the views and in the Polygon Tools box of the Modify tab.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import (
    QCheckBox, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from .shape_drawing import _START, _size
from .soft_selection import component_vertices
from .viewport_render import _transform_point, object_world_matrix, pick_scene, project_world_point

SELECTING = (("grow", "Grow", "Also select everything beside the selection", None),
             ("shrink", "Shrink", "Drop the outermost part of the selection", None),
             ("loop", "Loop", "Select the edges that follow the selected one, end to end", "edge"),
             ("ring", "Ring", "Select the edges that lie side by side with the selected one", "edge"))
_LINE, _LIT = QColor("#ffb347"), QColor("#ffe14d")
_NOTHING = "Select some points, edges or polygons first."


class PolyTools:
    """One per window: what the buttons do."""

    def __init__(self, window):
        self.window = window
        self.amount, self.iterations, self.hold = 0.5, 1, True  # Relax

    def selection(self):
        """(object, level, selected parts), or ``None`` when nothing of a model is selected."""
        scene = self.window.scene
        obj = scene.objects.get(scene.component_object_id)
        if obj is None or obj.spline is not None:
            return None
        parts = {"vertex": scene.selected_vertex_indices, "edge": scene.selected_edges,
                 "face": scene.selected_face_indices}.get(scene.selection_mode)
        return (obj, scene.selection_mode, list(parts)) if parts else None

    def _run(self, operation: str, **values):
        found = self.selection()
        if found is None:
            self.window.report_error(_NOTHING)
            return None
        obj, mode, parts = found
        return self.window._run(operation, {"object_id": obj.id, "mode": mode, "indices": parts, **values})

    def select(self, how: str):
        found = self.selection()
        if found is None:
            self.window.report_error(_NOTHING)
            return
        obj, _mode, parts = found
        operation = {"grow": "grow_selection", "shrink": "shrink_selection", "loop": "select_edge_loop",
                     "ring": "select_edge_ring"}[how]
        if self.window._run(operation, {"object_id": obj.id, "edges": parts} if how in ("loop", "ring") else {}) is None:
            return
        found = self.selection()
        self.window.statusBar().showMessage(f"{len(found[2]) if found else 0} selected", 4000)

    def connect(self):
        """Points are connected at once. Edges keep a square to slide the new ones."""
        found = self.selection()
        if self.window.scene.selection_mode == "edge":
            self.window.drag_tools.toggle("connect")
        elif found is None or found[1] != "vertex":
            self.window.report_error("Select two points or two edges of the same polygon first.")
        else:
            self.window._leave_view_tools()
            self.window._run("connect_vertices", {"object_id": found[0].id, "vertex_indices": found[2]})

    def collapse(self):
        self.window._leave_view_tools()
        self._run("collapse_selection")

    def make_planar(self, axis: str | None = None):
        self._run("make_planar", **({"axis": axis} if axis else {}))

    def relax(self):
        """The selection, or the whole object when nothing is selected."""
        scene = self.window.scene
        obj = scene.objects.get(scene.component_object_id or scene.active_object_id)
        if obj is None or obj.spline is not None or not obj.mesh.vertices:
            self.window.report_error("Select a model, or a part of one, first.")
            return
        chosen = component_vertices(scene) if self.selection() else list(range(len(obj.mesh.vertices)))
        self.window._run("relax_mesh", {"object_id": obj.id, "vertex_indices": chosen, "amount": self.amount,
                                        "iterations": self.iterations, "hold_boundary": self.hold})


class SelectPanel(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        grid = QGridLayout(self)
        self.buttons = {}
        for index, (name, label, tip, level) in enumerate(SELECTING):
            made = QPushButton(label)
            made.setToolTip(tip + (". Works at the Edge level" if level else ""))
            made.clicked.connect(lambda _checked=False, how=name: window.poly_tools.select(how))
            grid.addWidget(made, index // 2, index % 2)
            self.buttons[name] = made

    def refresh(self):
        found = self.window.poly_tools.selection()
        for name, _label, _tip, level in SELECTING:
            self.buttons[name].setEnabled(found is not None and level in (None, found[1]))


class TidyPanel(QWidget):
    """Collapse, Make Planar and Relax."""

    def __init__(self, window, collapse: bool = True):
        super().__init__()
        self.window, tools = window, window.poly_tools
        layout = QVBoxLayout(self)

        def button(label, tip, action):
            made = QPushButton(label)
            made.setToolTip(tip)
            made.clicked.connect(lambda _checked=False: action())
            return made

        self.collapse = button("Collapse", "Shrink the selected part to one point in its middle", tools.collapse)
        self.collapse.setVisible(collapse)
        layout.addWidget(self.collapse)
        row = QHBoxLayout()
        self.planar = [button("Make Planar", "Flatten the selected part", tools.make_planar)]
        for axis in "XYZ":
            made = button(axis, f"Flatten the selected part so it faces {axis}, along the object's own directions",
                          lambda way=axis.lower(): tools.make_planar(way))
            made.setMaximumWidth(34)
            self.planar.append(made)
        for index, made in enumerate(self.planar):
            row.addWidget(made, 0 if index else 1)
        layout.addLayout(row)
        self.relax = button("Relax", "Even out bumps by moving points toward their neighbors. Click again for more. "
                            "Without a selection it works on the whole object", tools.relax)
        layout.addWidget(self.relax)
        grid = QGridLayout()
        self.amount = QDoubleSpinBox()
        self.amount.setRange(-1.0, 1.0)
        self.amount.setSingleStep(0.1)
        self.amount.setToolTip("How far points move each time. Below zero makes bumps stronger")
        self.iterations = QSpinBox()
        self.iterations.setRange(1, 200)
        self.iterations.setToolTip("How many times one click relaxes")
        self.hold = QCheckBox("Hold Boundary Points")
        self.hold.setToolTip("Leave the open borders of the model where they are")
        grid.addWidget(QLabel("Relax amount"), 0, 0)
        grid.addWidget(self.amount, 0, 1)
        grid.addWidget(QLabel("Iterations"), 1, 0)
        grid.addWidget(self.iterations, 1, 1)
        grid.addWidget(self.hold, 2, 0, 1, 2)
        layout.addLayout(grid)
        self.refresh()
        self.amount.valueChanged.connect(lambda value: setattr(tools, "amount", round(value, 4)))
        self.iterations.valueChanged.connect(lambda value: setattr(tools, "iterations", value))
        self.hold.toggled.connect(lambda on: setattr(tools, "hold", on))

    def refresh(self):
        tools = self.window.poly_tools
        for made in (self.collapse, *self.planar):
            made.setEnabled(tools.selection() is not None)
        for field, value in ((self.amount, tools.amount), (self.iterations, tools.iterations)):
            if field.value() != value:
                field.setValue(value)
        self.hold.setChecked(tools.hold)


class PolyPanel(QWidget):
    """The Polygon Tools box in the Modify tab."""

    def __init__(self, window):
        super().__init__()
        self.window, tools = window, window.poly_tools
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.note = QLabel("Choose Vertex, Edge or Polygon in Edit Level first.")
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.select, self.tidy = SelectPanel(window), TidyPanel(window, collapse=False)
        layout.addWidget(self.select)
        row = QGridLayout()
        self.actions = {}
        for name, label, tip, action, levels in (
                ("connect", "Connect", "Put new edges between the selected edges or points", tools.connect, ("vertex", "edge")),
                ("weld", "Target Weld", "Drag a point onto another one to join them",
                 lambda: window.drag_tools.toggle("target"), ("vertex",)),
                ("cut", "Cut", "Click spots on the model to cut its polygons along a line",
                 lambda: window.drag_tools.toggle("cut"), ("vertex", "edge", "face")),
                ("paint", "Paint", "Pull, push or smooth the surface with a brush",
                 lambda: window.drag_tools.toggle("paint"), ("vertex", "edge", "face")),
                ("collapse", "Collapse", "Shrink the selected part to one point", tools.collapse,
                 ("vertex", "edge", "face"))):
            made = QPushButton(label)
            made.setToolTip(tip)
            made.clicked.connect(lambda _checked=False, do=action: (do(), self.refresh()))
            row.addWidget(made, len(self.actions) // 3, len(self.actions) % 3)
            self.actions[name] = made, levels
        for name in ("connect", "weld", "cut", "paint"):
            self.actions[name][0].setCheckable(True)
        layout.addLayout(row)
        layout.addWidget(self.tidy)
        for part in (self.select, self.tidy):
            part.layout().setContentsMargins(0, 0, 0, 0)
        self.refresh()

    def refresh(self):
        window = self.window
        found, tool = window.poly_tools.selection(), window.drag_tools.tool
        self.note.setVisible(window.scene.selection_mode == "object")
        self.select.refresh()
        self.tidy.refresh()
        for name, (made, levels) in self.actions.items():
            made.setEnabled(window.drag_tools.fits({"weld": "target"}.get(name, name)) if name in ("weld", "cut", "paint") else found is not None and found[1] in levels)
        self.actions["connect"][0].setChecked(tool == "connect")
        self.actions["weld"][0].setChecked(tool == "target")
        for name in ("cut", "paint"):
            self.actions[name][0].setChecked(tool == name)


class TargetWeld:
    """Drag a point onto another, or click one and then the other. Used by DragTools."""

    def __init__(self, window):
        self.window = window
        self.first = self.over = self.start = self.point = self.canvas = None
        self.moving = False

    def clear(self):
        self.first = self.over = self.start = self.point = self.canvas = None
        self.moving = False

    def _at(self, canvas, point):
        try:
            hit = pick_scene(self.window.scene, canvas.state, *_size(canvas), point.x(), point.y(), "vertex",
                             validate_scene=False)
        except (ValueError, KeyError):
            return None
        return hit[1] if hit else None

    def press(self, canvas, point) -> bool:
        hit = self._at(canvas, point)
        if hit is None:
            self.clear()
            return False
        if self.first is not None and hit != self.first:
            self._weld(self.first, hit)
            return True
        self.first, self.canvas, self.start, self.point, self.moving = hit, canvas, point, point, False
        self.window.statusBar().showMessage("Now drag it onto another point, or click the other point.", 8000)
        return True

    def move(self, point):
        if self.start is None:
            return
        away = point - self.start
        self.moving = self.moving or math.hypot(away.x(), away.y()) >= _START
        self.point = point
        hit = self._at(self.canvas, point) if self.moving else None
        self.over = hit if hit != self.first else None
        self.canvas.update()

    def finish(self):
        if self.start is None:
            return
        first, over, moved = self.first, self.over, self.moving
        self.start = self.point = self.over = None
        self.moving = False
        if over is not None:
            self._weld(first, over)
        elif moved:
            self.clear()

    def _weld(self, source, target):
        self.clear()
        scene = self.window.scene
        self.window._run("target_weld", {"object_id": scene.component_object_id, "source": source, "target": target})

    def draw(self, painter, canvas, pill):
        scene = self.window.scene
        obj = scene.objects.get(scene.component_object_id)
        if self.first is None or obj is None or self.first >= len(obj.mesh.vertices):
            return
        matrix = object_world_matrix(scene, obj.id)

        def spot(index):
            found = project_world_point(canvas.state, *_size(canvas), _transform_point(matrix, obj.mesh.vertices[index]))
            return QPointF(*found[0]) if found else None

        first = spot(self.first)
        if first is None:
            return
        end = spot(self.over) if self.over is not None else self.point if self.moving and canvas is self.canvas else None
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if end is not None:
            painter.setPen(QPen(_LINE, 2.0, Qt.PenStyle.DashLine))
            painter.drawLine(first, end)
        painter.setPen(QPen(_LINE, 2.4))
        painter.drawEllipse(first, 8, 8)
        if self.over is not None and end is not None:
            painter.setPen(QPen(_LIT, 3.0))
            painter.drawEllipse(end, 10, 10)
            pill(painter, QPointF(end.x() + 14, end.y() + 12), "Weld")
