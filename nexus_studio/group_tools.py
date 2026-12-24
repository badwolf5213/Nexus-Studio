# SPDX-License-Identifier: GPL-2.0-or-later
"""Buttons, menu and view brackets for groups."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import QGridLayout, QGroupBox, QLabel, QPushButton, QVBoxLayout

from .groups import contents_of, enclosing_group, with_members
from .soft_selection import world_points
from .splines import drawn_vertices
from .viewport_render import _world_matrices, hidden_object_ids, project_world_point

ACTIONS = (("group", "Group", "Keep the selected objects together. A click then selects them all"),
           ("ungroup", "Ungroup", "Take the selected group apart; the objects stay where they are"),
           ("open", "Open Group", "Select and change single objects in the group without taking it apart"),
           ("close", "Close Group", "Make the opened group work as one again"),
           ("add", "Add to Group", "Select a group together with other objects to put them into it"),
           ("remove", "Remove from Group", "In an opened group: take the selected objects out"))
_CLOSED, _OPEN = QColor("#f1fbfc"), QColor("#ffb347")


class GroupTools:
    def __init__(self, window):
        self.window = window
        self.buttons, self.menu_actions = {}, {}
        self._boxes = {}

    def panel(self) -> QGroupBox:
        group = QGroupBox("Group")
        layout = QVBoxLayout(group)
        note = QLabel("A group keeps objects together without joining them.")
        note.setWordWrap(True)
        layout.addWidget(note)
        grid = QGridLayout()
        for index, (key, label, tip) in enumerate(ACTIONS):
            button = QPushButton(label)
            button.setToolTip(tip)
            button.clicked.connect(lambda _checked=False, chosen=key: self.apply(chosen))
            grid.addWidget(button, index // 2, index % 2)
            self.buttons[key] = button
        layout.addLayout(grid)
        return group

    def fill_menu(self, menu, *, only_usable: bool = False) -> dict:
        usable, made = self.usable(), {}
        for key, label, tip in ACTIONS:
            if only_usable and key not in usable:
                continue
            made[key] = menu.addAction(label, lambda chosen=key: self.apply(chosen))
            made[key].setToolTip(tip)
        return made

    def _chosen(self) -> list[str]:
        scene = self.window.scene
        return [item for item in scene.selected_object_ids if item in scene.objects]

    def usable(self) -> set[str]:
        scene, chosen = self.window.scene, self._chosen()
        heads = [item for item in chosen if scene.objects[item].group]
        inside = [item for item in chosen if enclosing_group(scene, item)]
        result = {"group"} if chosen else set()
        if heads:
            result.add("ungroup")
            if any(scene.objects[item].group == "closed" for item in heads):
                result.add("open")
            if len(chosen) > 1:
                result.add("add")
        if inside or any(scene.objects[item].group == "open" for item in heads):
            result.add("close")
        if inside:
            result.add("remove")
        return result

    def refresh(self):
        usable = self.usable()
        for controls in (self.buttons, self.menu_actions):
            for key, control in controls.items():
                control.setEnabled(key in usable)

    def apply(self, key: str):
        window, scene, chosen = self.window, self.window.scene, self._chosen()
        if key not in self.usable():
            return
        window._leave_view_tools(keep_pivot=True)
        if key == "add":
            heads = [item for item in chosen if scene.objects[item].group]
            target = scene.active_object_id if scene.active_object_id in heads else heads[-1]
            result = window._run("add_to_group", {"object_ids": chosen, "group_id": target})
        else:
            result = window._run(
                {"group": "group_objects", "ungroup": "ungroup_objects", "open": "set_group_open",
                 "close": "set_group_open", "remove": "remove_from_group"}[key],
                {"object_ids": chosen, **({"open": key == "open"} if key in ("open", "close") else {})})
        if result is not None:
            window.statusBar().showMessage({
                "group": "Grouped. A click on any of them now selects the whole group.",
                "ungroup": "Ungrouped. Everything stayed where it was.",
                "open": "Group opened: click a single object in it. Close Group when done.",
                "close": "Group closed.", "add": "Added to the group.",
                "remove": "Taken out of the group."}[key], 6000)

    # -- brackets in the views ----------------------------------------------

    def _box(self, head_id: str, matrices):
        """The corners around a group in its own space, kept while its content stays the same."""
        window, scene = self.window, self.window.scene
        inside = with_members(scene, [head_id])[1:]
        key = [(item, id(obj.mesh.vertices), len(obj.mesh.vertices), repr(obj.modifiers), repr(obj.spline), obj.position,
                obj.rotation_degrees, obj.scale, obj.parent_id)
               for item in inside for obj in (scene.objects[item],)]
        known = self._boxes.get(head_id)
        if known is None or known[0] != key:
            inverse, low, high = np.linalg.inv(np.array(matrices[head_id])), [], []
            for item in contents_of(scene, [head_id]):
                obj = scene.objects[item]
                vertices = (window._mesh_display_cache.evaluated(obj).vertices if obj.modifiers and obj.spline is None
                            else drawn_vertices(obj))
                if vertices:
                    points = world_points(inverse @ np.array(matrices[item]), vertices)
                    low.append(points.min(axis=0))
                    high.append(points.max(axis=0))
            box = (np.min(low, axis=0), np.max(high, axis=0)) if low else None
            known = self._boxes[head_id] = (key, box, [scene.objects[item].mesh.vertices for item in inside])
        return known[1]

    def draw(self, painter, canvas):
        scene = self.window.scene
        heads = [obj for obj in scene.objects.values() if obj.group
                 and (obj.group == "open" or obj.id in scene.selected_object_ids)]
        self._boxes = {item: box for item, box in self._boxes.items() if item in scene.objects}
        if not heads:
            return
        hidden, matrices = hidden_object_ids(scene), _world_matrices(scene)
        size = max(1, canvas.width()), max(1, canvas.height())
        for head in heads:
            try:
                box = None if head.id in hidden else self._box(head.id, matrices)
            except (ValueError, ArithmeticError, np.linalg.LinAlgError):
                box = None
            if box is None:
                continue
            painter.setPen(QPen(_OPEN if head.group == "open" else _CLOSED, 1.6))
            for corner in range(8):
                ends = [box[corner >> axis & 1][axis] for axis in range(3)]
                points = [ends]
                for axis in range(3):
                    other = box[1 - (corner >> axis & 1)][axis]
                    points.append([ends[i] + (0.2 * (other - ends[i]) if i == axis else 0.0) for i in range(3)])
                spots = [project_world_point(canvas.state, *size, tuple(point))
                         for point in world_points(matrices[head.id], points).tolist()]
                for spot in spots[1:]:
                    if spots[0] is not None and spot is not None:
                        painter.drawLine(QPointF(*spots[0][0]), QPointF(*spot[0]))
