# SPDX-License-Identifier: GPL-2.0-or-later
"""The Check Model box of the Utilities tab: a list of problems, shown on the model, and their repair.

Finding and mending is in mesh_check.py.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QPointF, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QListWidget, QWidget

from . import mesh_check
from .groups import meshes_of
from .layers import frozen_object_ids
from .shape_drawing import _size
from .uv_tools import _button, _column
from .viewport_render import _transform_point, hidden_object_ids, object_world_matrix, project_world_point

CHECK_TIP = ("Look for holes, loose points, doubled polygons and other mistakes that cause trouble in-world.\n"
             "Works on the selected objects, or on everything when nothing is selected. It changes nothing")
KINDS = {  # kind -> (one, several, what it means)
    "loose": ("loose point", "loose points",
              "Points that belong to no polygon. Repair takes them out."),
    "seams": ("split point", "split points",
              "Points that lie in the same place but are not joined, so the surface is open there. Repair joins them."),
    "flat": ("polygon without a size", "polygons without a size",
             "Polygons squashed to a line or a dot. You cannot see them. Repair takes them out."),
    "doubled": ("doubled polygon", "doubled polygons",
                "Polygons that lie exactly on another one. They flicker in-world. Repair keeps one of each."),
    "turned": ("polygon facing the wrong way", "polygons facing the wrong way",
               "Polygons that show their back, so they look like holes in-world. Repair turns them."),
    "shared": ("edge with too many polygons", "edges with too many polygons",
               "Three or more polygons meet at these edges, often because there is a polygon inside the model. "
               "Repair leaves them, because only you know which one is too many. Select that polygon and delete it."),
    "inside_out": ("part inside out", "parts inside out",
                   "Every polygon of this part faces inward. That is right for a room or a sky dome. "
                   "If not, click Flip in the Modify tab."),
    "holes": ("hole or open edge", "holes or open edges",
              "The surface ends here. That is fine for a flat sheet, or for the openings of clothes. "
              "If it should not be open, click Close Holes."),
}
_MARK = QColor("#ff8a3d")
_MOST_MARKS, _MOST_LINES = 400, 4000  # drawn at once


def _count(kind: str, number: int) -> str:
    return f"{number:,} {KINDS[kind][number != 1]}"


@dataclass
class _Checked:
    vertices: list
    faces: list
    report: mesh_check.Report

    def fits(self, obj) -> bool:
        return obj is not None and obj.mesh.vertices == self.vertices and obj.mesh.faces == self.faces


class CheckTools:
    """One per window. The list only stays while the models are as they were checked."""

    def __init__(self, window):
        self.window = window
        self.found: dict[str, _Checked] = {}
        self.rows: list[tuple[str, str]] = []  # (object, kind)
        self.row, self.place = None, None  # what is shown; no place: all of them
        self.marked = False  # whether what is shown is still what is selected
        self.said = ""
        self.panel = None

    # -- checking ------------------------------------------------------------

    def items(self) -> list[str]:
        """What a check looks at: the selected models, or everything in sight."""
        scene = self.window.scene
        hidden = hidden_object_ids(scene)
        chosen = [item for item in scene.selected_object_ids if item in scene.objects]
        return [item for item in meshes_of(scene, chosen or list(scene.objects))
                if item not in hidden and scene.objects[item].mesh.vertices]

    def open(self):
        """From a menu or another tab: show the box, and check."""
        window = self.window
        window.show_command_tab()
        window.command_tabs.setCurrentWidget(window.utilities_scroll)
        self.panel.section.toggle.setChecked(True)
        self.check()
        QTimer.singleShot(0, self.panel.come_in_sight)  # when the list has got its size

    def check(self, said: str = "", items=None):
        window, scene = self.window, self.window.scene
        if window._move_drag is not None:
            return
        items = self.items() if items is None else [item for item in items if item in scene.objects]
        if not items:
            window.statusBar().showMessage(
                "There is no model with polygons here. Lines and lights have nothing to check.", 6000)
            return
        meshes = {item: scene.objects[item].mesh for item in items}

        def task(progress, cancelled):
            found = {}
            for index, (item, mesh) in enumerate(meshes.items()):
                if cancelled():
                    break
                progress(index / len(meshes), "Checking")
                found[item] = _Checked(list(mesh.vertices), list(mesh.faces), mesh_check.check(mesh))
            return found

        def done(found):
            self.found, self.row, self.place, self.marked = found, None, None, False
            self.rows = [(item, kind) for item, checked in found.items() for kind in checked.report.places]
            clean = "No problems found." if len(found) == 1 else f"No problems found in {len(found)} objects."
            self.said = " ".join(part for part in (
                said, "" if self.rows else clean if not said else "No problems left.") if part)
            if self.panel is not None:
                self.panel.fill()
            listed = "one kind of problem. Click it" if len(self.rows) == 1 else f"{len(self.rows)} kinds of problems. Click one"
            window.statusBar().showMessage(self.said or f"Found {listed} in the list to see it on the model.", 9000)
            window._refresh_transform_preview()

        if sum(len(mesh.faces) for mesh in meshes.values()) <= 20_000:
            done(task(lambda *_args: None, lambda: False))
        else:
            window.uv_tools._start("Check Model", task, done)

    # -- showing -------------------------------------------------------------

    def _places(self) -> list[list]:
        item, kind = self.rows[self.row]
        return self.found[item].report.places[kind]

    def _shown(self) -> list[list]:
        places = self._places()
        return places if self.place is None else [places[self.place]]

    def _parts(self) -> list:
        return sorted({part for place in self._shown() for part in place})

    def show(self, row: int, place: int | None = None):
        """Select a problem on the model: all of its places, or one, which the view then moves to."""
        if not 0 <= row < len(self.rows):
            return
        window, (item, kind) = self.window, self.rows[row]
        if window._move_drag is not None:
            return
        self.row, self.place = row, place
        window._leave_view_tools()
        window._whole_part = None
        try:
            window.scene.set_component_selection(item, mesh_check.LEVELS[kind], self._parts())
        except ValueError as exc:
            window.statusBar().showMessage(f"{exc}.", 6000)
            self.row = None
            self.panel.refresh()
            return
        window.mark_dirty()  # as with a click
        window.refresh_scene()
        if place is not None:
            window.frame_selected()

    def step(self, way: int):
        if self.row is None:
            return
        count = len(self._places())
        self.show(self.row, (0 if way > 0 else count - 1) if self.place is None else (self.place + way) % count)

    def refresh(self):
        """After every change in the scene: is the list still true, and is its problem still selected?"""
        if self.found:
            scene = self.window.scene
            if not all(checked.fits(scene.objects.get(item)) for item, checked in self.found.items()):
                self.found, self.rows, self.row, self.place = {}, [], None, None
                self.said = "The model changed. Click Check Model to look again."
                self.panel.fill()
        self.marked = False
        if self.row is not None:
            scene, (item, kind) = self.window.scene, self.rows[self.row]
            level = mesh_check.LEVELS[kind]
            if scene.component_object_id == item and scene.selection_mode == level:
                chosen = {"vertex": scene.selected_vertex_indices, "edge": scene.selected_edges,
                          "face": scene.selected_face_indices}[level]
                self.marked = sorted(map(tuple, chosen) if level == "edge" else chosen) == self._parts()
        self.panel.refresh()

    def draw(self, painter: QPainter, canvas):
        """Rings around what is shown. They can be seen through the model."""
        if not self.marked:
            return
        scene, (item, kind) = self.window.scene, self.rows[self.row]
        if item in hidden_object_ids(scene):
            return
        mesh, matrix = scene.objects[item].mesh, object_world_matrix(scene, item)
        level, size = mesh_check.LEVELS[kind], _size(canvas)

        def spot(point):
            found = project_world_point(canvas.state, *size, _transform_point(matrix, point))
            return None if found is None else QPointF(*found[0])

        painter.setBrush(Qt.BrushStyle.NoBrush)
        lines = 0
        for place in self._shown()[:_MOST_MARKS]:
            if level == "edge":
                painter.setPen(QPen(_MARK, 2.5))
                for edge in place:
                    ends = [spot(mesh.vertices[index]) for index in edge]
                    lines += 1
                    if None not in ends and lines <= _MOST_LINES:
                        painter.drawLine(*ends)
                if len(place) > 1:
                    continue
            corners = {index for part in place for index in (
                mesh.faces[part] if level == "face" else part if level == "edge" else (part,))}
            middle = spot(tuple(np.mean([mesh.vertices[index] for index in corners], axis=0).tolist()))
            if middle is not None:
                painter.setPen(QPen(QColor(0, 0, 0, 150), 4.0))
                painter.drawEllipse(middle, 9.0, 9.0)
                painter.setPen(QPen(_MARK, 2.0))
                painter.drawEllipse(middle, 9.0, 9.0)

    # -- mending -------------------------------------------------------------

    def mendable(self) -> list[str]:
        return [item for item, checked in self.found.items()
                if any(checked.report.count(kind) for kind in mesh_check.MENDED)]

    def _free(self, items) -> tuple[list[str], str]:
        """Those whose polygons can change, and why the others can't."""
        scene = self.window.scene
        frozen, free, why = frozen_object_ids(scene), [], []
        for item in items:
            obj = scene.objects[item]
            reason = f"{obj.name} is frozen" if item in frozen else mesh_check.refusal(obj)
            if reason:
                why.append(f"{reason}.")
            else:
                free.append(item)
        return free, " ".join(why[:3]) + (f" And {len(why) - 3} more." if len(why) > 3 else "")

    def repair(self):
        window, every = self.window, list(self.found)
        items, why = self._free(self.mendable())
        if not items:
            if why:
                window.report_error(why)
            return
        result = window._run("repair_meshes", {"object_ids": items})
        if result is None:
            return
        self._whole_objects(items)
        done = [_count(kind, number) for kind, number in result.details["repaired"].items()]
        text = f"Repaired: {', '.join(done)}. Undo brings it all back." if done else "Nothing could be repaired."
        self.check(" ".join(part for part in (text, why) if part), every)

    def _whole_objects(self, items):
        """The numbers of the points changed, so nothing of them stays selected."""
        window = self.window
        if window.scene.selection_mode != "object":
            window.scene.set_object_selection(items, items[0])
            window.refresh_scene()

    def holes(self) -> dict[str, list]:
        """What Close Holes would close: the one that is shown, those of the chosen row, or all of them."""
        if self.row is not None and self.rows[self.row][1] == "holes":
            return {self.rows[self.row][0]: self._shown()}
        return {item: checked.report.places["holes"] for item, checked in self.found.items() if checked.report.count("holes")}

    def close(self):
        window, every, holes = self.window, list(self.found), self.holes()
        items, why = self._free(holes)
        if not items:
            if why:
                window.report_error(why)
            return
        if not window._ensure_editable():
            return
        result = window._run("close_holes", {"object_ids": items, "holes": [
            [[list(edge) for edge in hole] for hole in holes[item]] for item in items]})
        if result is None:
            return
        self._whole_objects(items)
        closed, reasons = result.details["closed"], result.details["reasons"]
        text = f"Closed {closed} hole{'' if closed == 1 else 's'}. Undo opens {'it' if closed == 1 else 'them'} again." if closed else ""
        if reasons:
            text += f" {len(reasons)} stayed open: {reasons[0]}."
        self.check(" ".join(part for part in (text.strip(), why) if part), every)


class CheckPanel(QWidget):
    def __init__(self, tools: CheckTools):
        super().__init__()
        self.tools, self.section = tools, None
        tools.panel = self
        layout = _column(self)
        self.start = _button("Check Model", CHECK_TIP, tools.check)
        layout.addWidget(self.start)
        self.said = QLabel()
        self.said.setWordWrap(True)
        layout.addWidget(self.said)
        self.list = QListWidget()
        self.list.setToolTip("Click a problem to see it on the model")
        self.list.currentRowChanged.connect(lambda row: row >= 0 and tools.show(row))
        self.list.itemClicked.connect(lambda _item: self._again())
        layout.addWidget(self.list)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        steps = QHBoxLayout()
        self.before = _button("Previous", "Go to the one before, and move the view there", lambda: tools.step(-1))
        self.after = _button("Next", "Go to them one by one, and move the view there", lambda: tools.step(1))
        self.where = QLabel()
        self.where.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for part in (self.before, self.where, self.after):
            steps.addWidget(part)
        layout.addLayout(steps)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.mend = _button("Repair", "Fix what is safe to fix in all checked objects: loose points, split points, doubled polygons,\n"
                            "polygons without a size, and polygons facing the wrong way.\n"
                            "Colors, pictures and smoothing stay. One Undo brings everything back", tools.repair)
        self.close_holes = _button("Close Holes", "", tools.close)
        buttons.addWidget(self.mend)
        buttons.addWidget(self.close_holes)
        self.fill()

    def come_in_sight(self):
        scroll = self.tools.window.utilities_scroll
        top = self.section.mapTo(scroll.widget(), self.section.rect().topLeft()).y()
        scroll.verticalScrollBar().setValue(top)

    def _again(self):
        """A click on the row that is already chosen shows all of it again."""
        tools = self.tools
        if tools.row != self.list.currentRow() or tools.place is not None or not tools.marked:
            tools.show(self.list.currentRow())

    def fill(self):
        tools = self.tools
        with QSignalBlocker(self.list):
            self.list.clear()
            for item, kind in tools.rows:
                text = _count(kind, tools.found[item].report.count(kind))
                self.list.addItem(f"{tools.window.scene.objects[item].name}: {text}" if len(tools.found) > 1 else text)
                self.list.item(self.list.count() - 1).setToolTip(KINDS[kind][2])
            self.list.setCurrentRow(-1)
        rows = min(8, self.list.count())
        self.list.setFixedHeight(rows * max(18, self.list.sizeHintForRow(0)) + 2 * self.list.frameWidth() + 10)
        self.refresh()

    def refresh(self):
        tools = self.tools
        listed, chosen = bool(tools.rows), tools.row is not None
        self.said.setText(tools.said)
        self.said.setVisible(bool(tools.said))
        for part in (self.list, self.mend, self.close_holes):
            part.setVisible(listed)
        for part in (self.before, self.where, self.after, self.note):
            part.setVisible(chosen)
        if not listed:
            return
        if not chosen and self.list.currentRow() >= 0:
            with QSignalBlocker(self.list):
                self.list.setCurrentRow(-1)
        self.mend.setEnabled(bool(tools.mendable()))
        holes = tools.holes()
        number = sum(map(len, holes.values()))
        self.close_holes.setEnabled(bool(number))
        self.close_holes.setText("Close This Hole" if tools.place is not None and tools.rows[tools.row][1] == "holes" else "Close Holes")
        self.close_holes.setToolTip(
            "Put polygons in the hole you see now" if number == 1 else
            f"Put polygons in all {number:,} open places of the list. To close only one, click the holes in the list,\n"
            "then Next until you see it" if number else "There are no holes")
        if chosen:
            item, kind = tools.rows[tools.row]
            count, kept = len(tools._places()), tools.found[item].report.kept
            self.where.setText(f"{tools.place + 1:,} of {count:,}" if tools.place is not None else f"All {count:,}" if count > 1 else "1")
            self.note.setText(KINDS[kind][2] + (
                f" {kept:,} of them {'has' if kept == 1 else 'have'} another material and {'stays' if kept == 1 else 'stay'}: "
                "delete the one you do not want." if kind == "doubled" and kept else ""))
