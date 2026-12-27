# SPDX-License-Identifier: GPL-2.0-or-later
"""Buttons for the everyday polygon tools, and joining points by dragging one onto another.

The same buttons are in the row above the views and in the boxes of the Modify tab.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import (
    QCheckBox, QDoubleSpinBox, QGridLayout, QComboBox, QHBoxLayout, QLabel, QMenu, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from .along_tools import LABEL as ALONG, TIP as ALONG_TIP, AlongPanel
from .constraints import KINDS as CONSTRAINTS
from .crease_tools import CreaseRow
from .loop_clicks import CREATE_TIP, SWIFT_TIP
from .loops import ADJUST
from .preserve_uvs import TIP as PRESERVE_TIP
from .shape_drawing import _START, _size
from .soft_selection import component_vertices
from .viewport_render import _transform_point, object_world_matrix, pick_scene, project_world_point

SELECTING = (("grow", "Grow", "Also select everything beside the selection", None),
             ("shrink", "Shrink", "Drop the outermost part of the selection", None),
             ("loop", "Loop", "Select the whole row: edges that follow each other end to end, or the row of polygons two "
              "selected neighbors lie in", ("edge", "face")),
             ("ring", "Ring", "Select across: edges that lie side by side, or the row of polygons that crosses the Loop",
              ("edge", "face")))
# operation: (what the button calls it, the level it works on, the setting that holds the selection)
_REPEATS = {"bevel_selected_edges": ("Chamfer", "edge", "edges"), "connect_edges": ("Connect", "edge", "edges"),
            "connect_vertices": ("Connect", "vertex", "vertex_indices"), "extrude_faces": ("Extrude", "face", "face_indices"),
            "extrude_along_spline": (ALONG, "face", "face_indices"),
            "triangulate_faces": ("Triangulate", "face", "face_indices"),
            "extrude_boundary_edges": ("Extrude Edges", "edge", "edges"),
            "collapse_selection": ("Collapse", None, "indices"), "remove_selection": ("Remove", None, "indices"),
            "turn_edges": ("Turn", "edge", "edges"), "split_edges": ("Split", "edge", "edges"),
            "adjust_loops": ("Loop Tools", None, "indices"),
            "make_planar": ("Make Planar", None, "indices"), "relax_mesh": ("Relax", None, "vertex_indices")}
_LEVELS = {"vertex": "points", "edge": "edges", "face": "polygons"}
_DRAGGED = {"extrude": "extrude", "bevel": "bevel", "inset": "inset", "chamfer": "chamfer", "connect": "connect", "along": "along",
            "weld": "target", "cut": "cut", "swift": "swift", "create": "create", "paint": "paint"}  # button -> its tool in the views
_ALWAYS = ("repeat", "collapse", "cut", "swift", "create", "paint")  # in Edit Geometry
REPEAT_TIP = "Do the last change again, with the same settings, on what is selected now (;)"
_LINE, _LIT = QColor("#ffb347"), QColor("#ffe14d")
REMOVE_TIP = "Take the selected points or edges away without leaving a hole (Backspace)"
TURN_TIP = "Turn the selected edges to the next corners of the polygons beside them. Click again to turn on"
SPLIT_TIP = "Open the model along the selected edges, so you can pull the two sides apart"
_NOTHING = "Select some points, edges or polygons first."


class PolyTools:
    """One per window: what the buttons do."""

    def __init__(self, window):
        self.window = window
        self.amount, self.iterations, self.hold = 0.5, 1, True  # Relax
        self.keep_points = False  # Remove
        self.last = None  # the newest change Repeat Last can do again: (name, operation, level, settings)
        self.preserve_uvs = False  # see preserve_uvs.py
        self.constraint = "none"  # what moved points stick to, see constraints.py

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
        obj, mode, parts = found
        operation, values = {"grow": "grow_selection", "shrink": "shrink_selection", "loop": "select_edge_loop",
                             "ring": "select_edge_ring"}[how], {}
        if how in ("loop", "ring"):
            values = {"object_id": obj.id, "edges": parts}
            if mode == "face":
                operation, values = "select_face_row", {"object_id": obj.id, "face_indices": parts, "how": how}
        if self.window._run(operation, values) is None:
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

    def constrain(self, kind: str):
        if self.window._move_drag is not None:
            self.window._cancel_transform_drag()
        self.constraint = kind
        self.window._refresh_tool_row()
        self.window.poly_panel.refresh()

    def set_preserve_uvs(self, on: bool):
        if self.window._move_drag is not None:
            self.window._cancel_transform_drag()
        self.preserve_uvs = bool(on)
        self.window._refresh_tool_row()
        self.window.poly_panel.refresh()

    def collapse(self):
        self.window._leave_view_tools()
        self._run("collapse_selection")

    def remove(self):
        """Take points or edges away without leaving a hole."""
        found = self.selection()
        if found is None or found[1] == "face":
            self.window.report_error("Select some points or edges first.")
            return
        self.window._leave_view_tools()
        result = self._run("remove_selection", **({"keep_points": self.keep_points} if found[1] == "edge" else {}))
        if result is not None:
            count, what = result.details["removed"], "point" if found[1] == "vertex" else "edge"
            self.window.statusBar().showMessage(f"Removed {count} {what}{'' if count == 1 else 's'}", 4000)

    def remember(self, operation: str, settings):
        """Called after every change, so Repeat Last knows the newest one it can repeat."""
        if operation == "bevel_faces":
            height, outline = settings["height"], settings.get("outline", 0.0)
            found = ("Inset" if height == 0.0 else "Extrude" if outline == 0.0 else "Bevel"), "face", "face_indices"
        else:
            found = _REPEATS.get(operation)
        if found is not None:
            name, level, key = found
            if operation == "adjust_loops":
                name = next(label for how, label, _tip in ADJUST if how == settings["how"])
            self.last = name, operation, level, {item: value for item, value in settings.items()
                                                 if item not in ("object_id", "mode", "preserve_uvs", key)}

    def repeat(self):
        found = self.selection()
        if self.window._move_drag is not None or self.window.drag_tools.drag is not None:
            return
        if self.last is None or found is None:
            self.window.report_error(_NOTHING if self.last else "There is nothing to repeat yet. Use a tool on a part "
                                     "of a model first.")
            return
        name, operation, level, settings = self.last
        obj, mode, parts = found
        if level not in (None, mode) or operation == "remove_selection" and mode == "face":
            wanted = _LEVELS[level] if level else "points or edges"
            self.window.report_error(f"The last change was {name}, which works on {wanted}. Select some {wanted} first.")
            return
        settings = dict(settings)
        if operation == "remove_selection" and mode == "vertex":
            settings.pop("keep_points", None)
        if operation == "relax_mesh":
            settings["vertex_indices"] = component_vertices(self.window.scene)
        elif operation == "bevel_faces" or level is not None:
            settings[_REPEATS.get(operation, (0, 0, "face_indices"))[2]] = [
                list(part) if isinstance(part, tuple) else part for part in parts]
        else:
            settings.update(mode=mode, indices=parts)
        if self.window._run(operation, {"object_id": obj.id, **settings}) is not None:
            self.window.statusBar().showMessage(f"Repeated {name}", 4000)

    def turn(self):
        result = self._edges("turn_edges")
        if result is not None:
            count, stuck = len(result.details["edges"]), result.details["not_turned"]
            self.window.statusBar().showMessage(f"Turned {count} edge{'' if count == 1 else 's'}" + (
                f". {stuck} had no room to turn" if stuck else ""), 5000)

    def split(self):
        if self._edges("split_edges") is not None:
            self.window.statusBar().showMessage("Split. One side is selected: move it to open the gap.", 8000)

    def _edges(self, operation: str):
        found = self.selection()
        if found is None or found[1] != "edge":
            self.window.report_error("Select some edges first.")
            return None
        self.window._leave_view_tools()
        return self.window._run(operation, {"object_id": found[0].id, "edges": [list(edge) for edge in found[2]]})

    def adjust(self, how: str):
        """Loop Tools: Straight, Circle or Space."""
        found = self.selection()
        if found is None or found[1] == "vertex":
            self.window.report_error("Select a row of edges, or some polygons, first.")
            return
        self.window._leave_view_tools()
        self._run("adjust_loops", how=how)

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


def repeat_text(tools: PolyTools) -> str:
    return f"Repeat Last: {tools.last[0]}" if tools.last else "Repeat Last"


def constraint_menu(menu: QMenu, tools: PolyTools) -> QMenu:
    menu.setToolTipsVisible(True)
    for kind, label, tip in CONSTRAINTS:
        made = menu.addAction(label, lambda chosen=kind: tools.constrain(chosen))
        made.setToolTip(tip)
        made.setCheckable(True)
        made.setChecked(tools.constraint == kind)
    menu.addSeparator()
    made = menu.addAction("Preserve UVs", lambda: tools.set_preserve_uvs(not tools.preserve_uvs))
    made.setToolTip(PRESERVE_TIP)
    made.setCheckable(True)
    made.setChecked(tools.preserve_uvs)
    return menu


class SelectPanel(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        grid = QGridLayout(self)
        self.buttons = {}
        for index, (name, label, tip, level) in enumerate(SELECTING):
            made = QPushButton(label)
            made.setToolTip(tip + (". Works at the Edge and Polygon levels" if level else ""))
            made.clicked.connect(lambda _checked=False, how=name: window.poly_tools.select(how))
            grid.addWidget(made, index // 2, index % 2)
            self.buttons[name] = made

    def refresh(self):
        found = self.window.poly_tools.selection()
        for name, _label, _tip, level in SELECTING:
            self.buttons[name].setEnabled(found is not None and (level is None or found[1] in level))


class TidyPanel(QWidget):
    """Remove, Collapse, Make Planar, Loop Tools and Relax."""

    def __init__(self, window, collapse: bool = True):
        super().__init__()
        self.window, tools = window, window.poly_tools
        layout = QVBoxLayout(self)

        def button(label, tip, action):
            made = QPushButton(label)
            made.setToolTip(tip)
            made.clicked.connect(lambda _checked=False: action())
            return made

        self.repeat = button("Repeat Last", REPEAT_TIP, tools.repeat)
        self.repeat.setVisible(collapse)
        layout.addWidget(self.repeat)
        self.remove = button("Remove", REMOVE_TIP, tools.remove)
        self.remove.setVisible(collapse)
        layout.addWidget(self.remove)
        self.keep = QCheckBox("Keep Points")
        self.keep.setToolTip("On: Remove leaves the points of removed edges on the model. "
                             "Off: points that are no longer needed go too")
        layout.addWidget(self.keep)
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
        row = QHBoxLayout()
        self.loops = [button(label, f"Loop Tools: {tip}", lambda chosen=how: tools.adjust(chosen)) for how, label, tip in ADJUST]
        layout.addWidget(QLabel("Loop Tools"))
        for made in self.loops:
            row.addWidget(made)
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
        self.keep.toggled.connect(lambda on: setattr(tools, "keep_points", on))
        self.hold.toggled.connect(lambda on: setattr(tools, "hold", on))

    def refresh(self):
        tools = self.window.poly_tools
        for made in (self.collapse, *self.planar):
            made.setEnabled(tools.selection() is not None)
        for field, value in ((self.amount, tools.amount), (self.iterations, tools.iterations)):
            if field.value() != value:
                field.setValue(value)
        for made in self.loops:
            made.setEnabled(tools.selection() is not None and tools.selection()[1] != "vertex")
        self.hold.setChecked(tools.hold)
        self.keep.setChecked(tools.keep_points)
        found = tools.selection()
        self.repeat.setText(repeat_text(tools))
        self.repeat.setEnabled(tools.last is not None and found is not None)
        self.remove.setEnabled(found is not None and found[1] != "face")
        self.keep.setEnabled(self.window.scene.selection_mode == "edge")


class PolyPanel(QWidget):
    """Edit Vertices, Edit Edges or Edit Polygons in the Modify tab: the buttons of the current level.

    It also makes the parts of the Selection and Edit Geometry boxes: ``select`` and ``geometry``.
    """

    def __init__(self, window):
        super().__init__()
        self.window, tools = window, window.poly_tools
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.select, self.tidy = SelectPanel(window), TidyPanel(window, collapse=False)
        self.grid, self.shown = QGridLayout(), None
        self.actions = {}
        drag = window.drag_tools.toggle
        for name, label, tip, action, levels in (
                ("extrude", "Extrude", "Pull polygons out or push them in", lambda: drag("extrude"), ("face",)),
                ("bevel", "Bevel", "Pull polygons out, then make their end smaller or larger", lambda: drag("bevel"), ("face",)),
                ("inset", "Inset", "Make a smaller polygon inside the selected ones", lambda: drag("inset"), ("face",)),
                ("along", ALONG, ALONG_TIP, lambda: drag("along"), ("face",)),
                ("flip", "Flip", "Turn the selected polygons to face the other way", window.flip_selected_faces, ("face",)),
                ("chamfer", "Chamfer", "Cut off or round the selected edges", lambda: drag("chamfer"), ("edge",)),
                ("connect", "Connect", "Put new edges between the selected edges or points", tools.connect, ("vertex", "edge")),
                ("turn", "Turn", TURN_TIP, tools.turn, ("edge",)),
                ("split", "Split", SPLIT_TIP, tools.split, ("edge",)),
                ("weld", "Target Weld", "Drag a point onto another one, or an open border edge onto another one, to join them",
                 lambda: drag("target"), ("vertex", "edge")),
                ("remove", "Remove", REMOVE_TIP, tools.remove, ("vertex", "edge")),
                ("cap", "Cap", "Close a hole: select its open border, then click this", window.fill_selected_boundary, ("edge",)),
                ("bridge", "Bridge", "Join two open borders that have the same number of edges",
                 window.bridge_selected_boundaries, ("edge",)),
                ("triangulate", "Triangulate", "Split the selected polygons into triangles", window.triangulate_selected_faces,
                 ("face",)),
                ("delete", "Delete", "Delete what is selected. This leaves a hole", self._delete, ("vertex", "face")),
                ("cut", "Cut", "Click spots on the model to cut its polygons along a line",
                 lambda: drag("cut"), ("vertex", "edge", "face")),
                ("swift", "Swift Loop", SWIFT_TIP, lambda: drag("swift"), ("vertex", "edge", "face")),
                ("create", "Create", CREATE_TIP, lambda: drag("create"), ("vertex", "edge", "face")),
                ("paint", "Paint", "Pull, push or smooth the surface with a brush",
                 lambda: drag("paint"), ("vertex", "edge", "face")),
                ("repeat", "Repeat Last", REPEAT_TIP, tools.repeat, ("vertex", "edge", "face")),
                ("collapse", "Collapse", "Shrink the selected part to one point", tools.collapse,
                 ("vertex", "edge", "face"))):
            made = QPushButton(label)
            made.setToolTip(tip)
            made.clicked.connect(lambda _checked=False, do=action: (do(), self.refresh()))
            made.setCheckable(name in _DRAGGED)
            self.actions[name] = made, levels
        layout.addLayout(self.grid)
        self.along = AlongPanel(window)
        layout.addWidget(self.along)
        layout.addWidget(self.tidy.keep)
        self.crease = CreaseRow(window)
        layout.addWidget(self.crease)
        self.constraint = QComboBox()
        for index, (kind, label, tip) in enumerate(CONSTRAINTS):
            self.constraint.addItem(label, kind)
            self.constraint.setItemData(index, tip, Qt.ItemDataRole.ToolTipRole)
        self.constraint.setToolTip("Keep the points you move on their edges or on the surface, so the model keeps its form")
        self.constraint.activated.connect(lambda _index: tools.constrain(self.constraint.currentData()))
        self.preserve = QCheckBox("Preserve UVs")
        self.preserve.setToolTip(PRESERVE_TIP)
        self.preserve.clicked.connect(lambda on: tools.set_preserve_uvs(on))
        self.geometry_box = QWidget()
        column, grid, row = QVBoxLayout(self.geometry_box), QGridLayout(), QHBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        for index, name in enumerate(_ALWAYS):
            grid.addWidget(self.actions[name][0], index // 2, index % 2)
        row.addWidget(QLabel("Constraints"))
        row.addWidget(self.constraint, 1)
        column.addLayout(grid)
        column.addLayout(row)
        column.addWidget(self.preserve)
        column.addWidget(self.tidy)
        for part in (self.select, self.tidy):
            part.layout().setContentsMargins(0, 0, 0, 0)
        self.refresh()

    def _delete(self):
        window = self.window
        (window.delete_selected_vertices if window.scene.selection_mode == "vertex" else window.delete_selected_faces)()

    def _show_level(self, level: str):
        """Lay out the buttons of this level again, so no gaps are left."""
        if level == self.shown or level == "object":
            return
        self.shown, place = level, 0
        for name, (made, levels) in self.actions.items():
            if name not in _ALWAYS:
                self.grid.removeWidget(made)
                made.setParent(self)
                if level in levels:
                    self.grid.addWidget(made, place // 2, place % 2)
                    place += 1
                made.setVisible(level in levels)
        self.tidy.keep.setVisible(level == "edge")
        self.crease.setVisible(level == "edge")

    def refresh(self):
        window = self.window
        found, tool = window.poly_tools.selection(), window.drag_tools.tool
        self._show_level(window.scene.selection_mode)
        self.select.refresh()
        self.tidy.refresh()
        self.crease.refresh()
        self.along.refresh()
        self.preserve.setChecked(window.poly_tools.preserve_uvs)
        self.constraint.setCurrentIndex(self.constraint.findData(window.poly_tools.constraint))
        for name, (made, levels) in self.actions.items():
            made.setEnabled(window.drag_tools.fits(_DRAGGED[name]) if name in _DRAGGED and name != "connect"
                            else found is not None and found[1] in levels)
        self.actions["repeat"][0].setEnabled(found is not None and window.poly_tools.last is not None)
        for name, own in _DRAGGED.items():
            self.actions[name][0].setChecked(tool == own)


class TargetWeld:
    """Drag a point or an open border edge onto another, or click one and then the other. Used by DragTools."""

    def __init__(self, window):
        self.window = window
        self.first = self.over = self.start = self.point = self.canvas = None
        self.moving = False

    def clear(self):
        self.first = self.over = self.start = self.point = self.canvas = None
        self.moving = False

    def _at(self, canvas, point):
        scene = self.window.scene
        try:
            hit = pick_scene(scene, canvas.state, *_size(canvas), point.x(), point.y(), scene.selection_mode,
                             validate_scene=False)
        except (ValueError, KeyError):
            return None
        return hit[1] if hit else None

    def _inside(self, hit) -> bool:
        """Whether this is an edge with polygons on both sides, which cannot be joined to another one."""
        if not isinstance(hit, tuple):
            return False
        scene, ends = self.window.scene, set(hit)
        found = sum(ends <= set(face) and any({a, b} == ends for a, b in zip(face, face[1:] + face[:1]))
                    for face in scene.objects[scene.component_object_id].mesh.faces)
        return found != 1

    def press(self, canvas, point) -> bool:
        hit = self._at(canvas, point)
        if hit is None:
            self.clear()
            return False
        if self._inside(hit):
            self.clear()
            self.window.statusBar().showMessage("Target Weld joins edges at an open border. This edge has a polygon on "
                                                "both sides.", 6000)
            return True
        if self.first is not None and hit != self.first:
            self._weld(self.first, hit)
            return True
        self.first, self.canvas, self.start, self.point, self.moving = hit, canvas, point, point, False
        self.window.statusBar().showMessage(
            "Now drag it onto another edge at an open border, or click that edge." if isinstance(hit, tuple) else
            "Now drag it onto another point, or click the other point.", 8000)
        return True

    def move(self, point):
        if self.start is None:
            return
        away = point - self.start
        self.moving = self.moving or math.hypot(away.x(), away.y()) >= _START
        self.point = point
        hit = self._at(self.canvas, point) if self.moving else None
        self.over = hit if hit != self.first and not (hit is not None and self._inside(hit)) else None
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
        self.window._run("target_weld", {"object_id": scene.component_object_id, "source": list(source) if isinstance(source, tuple) else source,
                                         "target": list(target) if isinstance(target, tuple) else target})

    def draw(self, painter, canvas, pill):
        scene = self.window.scene
        obj = scene.objects.get(scene.component_object_id)
        edges = isinstance(self.first, tuple)
        if self.first is None or obj is None or (max(self.first) if edges else self.first) >= len(obj.mesh.vertices):
            return
        matrix = object_world_matrix(scene, obj.id)

        def spot(index):
            found = project_world_point(canvas.state, *_size(canvas), _transform_point(matrix, obj.mesh.vertices[index]))
            return QPointF(*found[0]) if found else None

        if edges:
            self._draw_edges(painter, canvas, pill, spot)
            return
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

    def _draw_edges(self, painter, canvas, pill, spot):
        first = [spot(index) for index in self.first]
        over = [spot(index) for index in self.over] if self.over is not None else None
        if None in first or over is not None and None in over:
            return
        middle = (first[0] + first[1]) / 2.0
        end = (over[0] + over[1]) / 2.0 if over else self.point if self.moving and canvas is self.canvas else None
        if end is not None:
            painter.setPen(QPen(_LINE, 2.0, Qt.PenStyle.DashLine))
            painter.drawLine(middle, end)
        painter.setPen(QPen(_LINE, 4.0))
        painter.drawLine(*first)
        if over:
            painter.setPen(QPen(_LIT, 5.0))
            painter.drawLine(*over)
            pill(painter, QPointF(end.x() + 14, end.y() + 12), "Weld")
