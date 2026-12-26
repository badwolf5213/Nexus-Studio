# SPDX-License-Identifier: GPL-2.0-or-later
"""The Focus button and what it does: bring the selection or the whole scene to the middle of a view."""

from __future__ import annotations

import itertools

from PySide6.QtWidgets import QMenu, QToolButton

from .reference_pictures import bounds_of
from .soft_selection import component_vertices, world_points
from .toolbar_icons import toolbar_icon
from .viewport_render import (
    ViewportRenderError, _world_matrices, hidden_object_ids, object_bounds, project_world_point, scene_bounds,
)

FOCUS_TIP = ("Focus\nFill the active view with what is selected, or with the whole scene when nothing is (Z).\n"
             "The arrow beside it has more choices")
ISOLATE_TIP = "Show only what is selected and hide the rest. Click again to bring the rest back (Alt+Q)"
_EDGE = 0.04  # the part of a view that stays free around what is in focus


class FocusButton(QToolButton):
    """A click focuses on the selection; its arrow opens the list."""

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.setText("Focus")
        self.setToolTip(FOCUS_TIP)
        self.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.clicked.connect(window.frame_selected_or_all)
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        self.pictures = []  # (action, name of its icon)
        self._add(menu, "Selected", "frame_selected", window.frame_selected,
                  "Fill the active view with the selected objects, points, edges or polygons")
        self._add(menu, "Whole Scene", "frame_all", lambda: window.frame_all(every_view=False),
                  "Fill the active view with everything in the scene")
        menu.addSeparator()
        self._add(menu, "Selected in All Views", "frame_selected", lambda: window.frame_selected(every_view=True),
                  "The same, in every view at once")
        self._add(menu, "Whole Scene in All Views", "frame_all", window.frame_all,
                  "The same, in every view at once")
        self.setMenu(menu)

    def _add(self, menu, label, icon_name, run, tip):
        action = menu.addAction(label)
        action.setToolTip(tip)
        action.setIconVisibleInMenu(True)
        action.triggered.connect(lambda _checked=False: run())
        self.pictures.append((action, icon_name))

    def draw_icons(self):
        """The look changed between dark and light."""
        self.setIcon(toolbar_icon("frame_selected", self.window.light_mode))
        for action, name in self.pictures:
            action.setIcon(toolbar_icon(name, self.window.light_mode))


def _around(boxes):
    return (tuple(min(box[0][axis] for box in boxes) for axis in range(3)),
            tuple(max(box[1][axis] for box in boxes) for axis in range(3)))


def middle(bounds):
    return tuple((bounds[0][axis] + bounds[1][axis]) * 0.5 for axis in range(3))


def everything_bounds(scene):
    return scene_bounds(scene) or bounds_of(scene.reference_pictures.values())


def selection_bounds(scene, object_ids=None):
    """Bounds of the selected points, edges or polygons, else of the selected objects in sight; ``None`` without any."""
    hidden = hidden_object_ids(scene)
    if object_ids is None:
        chosen = component_vertices(scene)
        if chosen and scene.component_object_id not in hidden:
            vertices = scene.objects[scene.component_object_id].mesh.vertices
            points = world_points(_world_matrices(scene)[scene.component_object_id], [vertices[i] for i in chosen])
            return tuple(points.min(axis=0).tolist()), tuple(points.max(axis=0).tolist())
        object_ids = scene.selected_object_ids
    boxes = []
    for item in object_ids:
        if item in scene.objects and item not in hidden:
            try:
                boxes.append(object_bounds(scene, item))
            except ViewportRenderError:
                continue  # an empty group or line has no place of its own
    return _around(boxes) if boxes else None


def selection_size(scene, bounds, object_ids=None) -> float:
    """How large the selection is to look at. A light counts as its reach, a single point as a bit of its object."""
    size = max(bounds[1][axis] - bounds[0][axis] for axis in range(3))
    if component_vertices(scene) and object_ids is None:
        whole = object_bounds(scene, scene.component_object_id)
        return max(size, 0.1 * max(whole[1][axis] - whole[0][axis] for axis in range(3)))
    if size <= 0.0:
        ids = scene.selected_object_ids if object_ids is None else object_ids
        size = max((scene.objects[item].light["reach"] for item in ids
                    if item in scene.objects and scene.objects[item].light), default=0.0)
    return size


def _spots(state, width, height, bounds):
    return [project_world_point(state, width, height, corner)
            for corner in itertools.product(*zip(*bounds))]


def in_sight(state, width, height, bounds) -> bool:
    """Whether any of it can be inside the view."""
    spots = [spot[0] for spot in _spots(state, width, height, bounds) if spot is not None]
    if not spots:
        return False
    return (min(x for x, _y in spots) <= width and max(x for x, _y in spots) >= 0.0
            and min(y for _x, y in spots) <= height and max(y for _x, y in spots) >= 0.0)


def focus_view(state, width, height, bounds, distance) -> None:
    """Put the bounds in the middle of a view, further away than asked when they would not fit."""
    state.target = middle(bounds)
    state.distance = min(100_000.0, max(0.05, distance))
    if width < 50 or height < 50:
        return  # not on the screen yet
    for _step in range(60):
        if state.distance >= 100_000.0 or all(
                spot is not None and _EDGE * width <= spot[0][0] <= (1 - _EDGE) * width
                and _EDGE * height <= spot[0][1] <= (1 - _EDGE) * height
                for spot in _spots(state, width, height, bounds)):
            return
        state.distance = min(100_000.0, state.distance * 1.1)
