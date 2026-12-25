# SPDX-License-Identifier: GPL-2.0-or-later
"""Weld for lines: two open ends become one point, like Weld for vertices of a spline in 3ds Max.

Two ends of the same line close it. Ends of two lines make one line of them, and lines in
different objects are attached to each other first.
"""

from __future__ import annotations

from typing import Any, Mapping

import numpy as np

from .line_corners import bend_type
from .splines import _is_straight, _part_ends, controls, handles, part_with, parts_of

TOUCHING = 0.001  # meters: ends closer than this touch


def open_ends(spline: Mapping[str, Any]) -> list[int]:
    """The points where the lines of an object end."""
    return [number for start, stop, closed in parts_of(spline) if not closed for number in (start, stop - 1)]


def can_close(points: np.ndarray, spline: Mapping[str, Any], part) -> bool:
    """Whether something is left inside when both ends of a line become one point."""
    count = part[1] - part[0]
    return count > 3 or count == 3 and not _is_straight(_part_ends(points, spline, part)).all()


def _turned(points: np.ndarray, types):
    """The same line from its other end."""
    return points[::-1][:, [0, 2, 1]], list(types)[::-1]


def weld_ends(points: np.ndarray, spline: Mapping[str, Any], moving: int, target: int):
    """Return (points, types, parts, number of the new point). The moving end goes to the other one."""
    from .scene import SceneError
    ends = open_ends(spline)
    if moving == target or moving not in ends or target not in ends:
        raise SceneError("Weld joins two open ends. Choose the end of a line and then another end")
    one, other = part_with(spline, moving), part_with(spline, target)
    pieces = {}
    for start, stop, closed in parts_of(spline):
        types = spline["types"][start:stop]
        pieces[start] = [points[start:stop], types, closed, handles(points[start:stop], types, closed)]
    if one == other:
        if not can_close(points, spline, one):
            raise SceneError("This line is too short to close. Add a point to it first")
        line, types, _closed, ready = pieces[one[0]]
        line, types = line.copy(), list(types)
        spot = line[0 if target == other[0] else -1, 0]
        point = np.array([spot, spot + ready[-1, 1] - line[-1, 0], spot + ready[0, 2] - line[0, 0]])
        line[0], types[0] = point, bend_type(point)
        pieces[one[0]] = [line[:-1], types[:-1], True, None]
        inside = 0
    else:
        line, types, _closed, ready = pieces.pop(one[0])
        goal, goal_types, _closed, goal_ready = pieces[other[0]]
        at_start = target == other[0]
        if (moving == one[0]) == at_start:  # both start or both end there, so one has to turn around
            line, types = _turned(line, types)
            ready = ready[::-1][:, [0, 2, 1]]
        spot = goal[0 if at_start else -1, 0]
        if at_start:
            point = np.array([spot, spot + ready[-1, 1] - line[-1, 0], goal_ready[0, 2]])
            made = np.concatenate((line[:-1], point[None], goal[1:]))
            made_types = [*types[:-1], bend_type(point), *goal_types[1:]]
            inside = len(line) - 1
        else:
            point = np.array([spot, goal_ready[-1, 1], spot + ready[0, 2] - line[0, 0]])
            made = np.concatenate((goal[:-1], point[None], line[1:]))
            made_types = [*goal_types[:-1], bend_type(point), *types[1:]]
            inside = len(goal) - 1
        pieces[other[0]] = [made, made_types, False, None]
    found, types, parts, number = [], [], [], 0
    for start, (line, line_types, closed, _ready) in sorted(pieces.items(), key=lambda item: item[0]):
        if start == other[0]:
            number = len(types) + inside
        found.append(line)
        types += line_types
        parts.append([len(line_types), closed])
    return np.concatenate(found), types, parts, number


def _merge(scene, keep_id: str, moving, target) -> int:
    """Weld two (object, point) ends, and attach their objects to the one that is kept."""
    from .joining import _take_in
    from .splines import _apply, join_lines
    keep = scene.objects[keep_id]
    first = {keep_id: 0}
    for item in dict.fromkeys((moving[0], target[0])):
        if item != keep_id:
            first[item] = len(keep.spline["types"])
            join_lines(scene, keep_id, [item])
            _take_in(scene, keep_id, [scene.objects[item]])
    points, types, parts, number = weld_ends(controls(keep.mesh.vertices), keep.spline,
                                             first[moving[0]] + moving[1], first[target[0]] + target[1])
    _apply(scene, keep, points, types, parts)
    return number


def _checked(scene, object_id: str, keep_id: str):
    from .line_models import is_flat
    from .scene import SceneError
    from .splines import _line
    obj = _line(scene, object_id)
    if object_id != keep_id and not is_flat(obj):
        raise SceneError(f"{obj.name} is a model made from a line. Switch its Extrude, Lathe, Sweep or Loft off first")
    return obj


def weld(scene, object_id: str, point: int, other_id: str, other_point: int, keep_id: str | None = None) -> dict:
    """Move one end onto another and make them one point. Edited points stay visible."""
    from .scene import SceneError
    keep_id = keep_id or other_id
    if keep_id not in (object_id, other_id):
        raise SceneError("The object to keep must be one of the two")
    for item, number in ((object_id, point), (other_id, other_point)):
        if number not in open_ends(_checked(scene, item, keep_id).spline) or type(number) is not int:
            raise SceneError("Weld joins two open ends. Choose the end of a line and then another end")
    editing = scene.selection_mode == "vertex"
    number = _merge(scene, keep_id, (object_id, point), (other_id, other_point))
    if editing:
        scene.set_component_selection(keep_id, "vertex", [3 * number])
    return {"object_id": keep_id, "closed": part_with(scene.objects[keep_id].spline, number)[2]}


def places(scene, others: bool = True, object_id: str | None = None) -> list[tuple[str, int, np.ndarray]]:
    """(object, point, place in the world) of every open end in sight. A model shows the line of ``object_id`` only."""
    from .layers import frozen_object_ids
    from .line_models import is_flat
    from .soft_selection import world_points
    from .viewport_render import _world_matrices, hidden_object_ids
    hidden, matrices, found = hidden_object_ids(scene) | frozen_object_ids(scene), _world_matrices(scene), []
    for obj in scene.objects.values():
        if obj.spline is None or obj.id != object_id and (not others or obj.id in hidden or not is_flat(obj)):
            continue
        ends = open_ends(obj.spline)
        if ends:
            spots = world_points(matrices[obj.id], [obj.mesh.vertices[3 * number] for number in ends])
            found += [(obj.id, number, spot) for number, spot in zip(ends, np.asarray(spots))]
    return found


def _touching_pair(scene, object_id: str, distance: float):
    ends = [item for item in places(scene, object_id=object_id)
            if item[0] == object_id or item[0] not in scene.protected_components]
    obj, best = scene.objects[object_id], None
    points = controls(obj.mesh.vertices)
    for index, one in enumerate(ends):
        if one[0] != object_id:
            continue
        for position, other in enumerate(ends):
            if position == index or other[0] == object_id and position < index:
                continue
            away = float(np.linalg.norm(one[2] - other[2]))
            if away > distance or best is not None and away >= best[0]:
                continue
            if other[0] == object_id:
                part = part_with(obj.spline, one[1])
                if part == part_with(obj.spline, other[1]) and not can_close(points, obj.spline, part):
                    continue
            best = away, other[:2], one[:2]
    return best


def weld_touching(scene, object_id: str, distance: float = TOUCHING) -> dict:
    """Join every end of this line with an end that lies in the same spot, and go on from there."""
    from .scene import SceneError, _number
    _checked(scene, object_id, object_id)
    distance = _number(distance, "Weld distance")
    if distance < 0.0:
        raise SceneError("Weld distance must not be negative")
    editing, count = scene.selection_mode == "vertex", 0
    while (pair := _touching_pair(scene, object_id, distance)) is not None:
        _merge(scene, object_id, pair[1], pair[2])
        count += 1
    if not count:
        raise SceneError("No open ends touch this line. Drag one end onto another instead")
    if editing:
        scene.set_component_selection(object_id, "vertex", [])
    return {"object_id": object_id, "welds": count, "closed": scene.objects[object_id].spline["closed"]}
