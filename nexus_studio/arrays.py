# SPDX-License-Identifier: GPL-2.0-or-later
"""Rows, grids and circles of copies, and copies along a line: Array and the Spacing Tool of 3ds Max.

Every copy is a real object of its own. ``placements`` says where the copies go, as world
movements of the originals; the views use the same function for their preview.
"""

from __future__ import annotations

import math

import numpy as np

from .scene import SceneError
from .soft_selection import world_points
from .splines import curves, parts_of

KINDS = {"row": "Row", "grid": "Grid", "circle": "Circle", "path": "Along a Line"}
MAX_COPIES = 500
MAX_POINTS = 2_000_000
WORLD = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
DEFAULTS = {
    "row": {"axis": "X", "count": 3, "spacing": 1.0, "rise": 0.0},
    "grid": {"counts": (3, 3, 1), "spacings": (1.0, 1.0, 1.0)},
    "circle": {"axis": "Z", "count": 6, "angle": 360.0, "center": (0.0, 0.0, 0.0), "turn": True, "rise": 0.0},
    "path": {"axis": "X", "path_id": None, "count": 5, "start": 0.0, "end": 100.0, "turn": True},
}
_EPS = 1e-9


def _number(value, label: str, limit: float = 1e6) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or abs(value) > limit:
        raise SceneError(f"{label} must be a number")
    return float(value)


def _whole(value, label: str, least: int = 1) -> int:
    if type(value) is not int or value < least:
        raise SceneError(f"{label} must be a whole number from {least}")
    return value


def _three(value, label: str) -> np.ndarray:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise SceneError(f"{label} needs three numbers")
    return np.array([_number(part, label) for part in value])


def checked(kind: str, settings) -> dict:
    """The complete settings of one kind, or an error in words for the user."""
    if kind not in KINDS:
        raise SceneError("Choose Row, Grid, Circle or Along a Line")
    unknown = set(settings) - set(DEFAULTS[kind])
    if unknown:
        raise SceneError(f"{KINDS[kind]} does not use {', '.join(sorted(unknown))}")
    found = {**DEFAULTS[kind], **settings}
    if "axis" in found and found["axis"] not in ("X", "Y", "Z"):
        raise SceneError("Choose X, Y or Z")
    if "turn" in found and type(found["turn"]) is not bool:
        raise SceneError("Turning the copies must be on or off")
    for name in ("spacing", "rise", "angle"):
        if name in found:
            found[name] = _number(found[name], name.capitalize())
    if kind == "grid":
        for name in ("counts", "spacings"):
            if not isinstance(found[name], (list, tuple)) or len(found[name]) != 3:
                raise SceneError("A grid needs three counts and three distances")
        found["counts"] = tuple(_whole(value, "A count") for value in found["counts"])
        found["spacings"] = tuple(_three(found["spacings"], "The distances").tolist())
        total = math.prod(found["counts"])
        if any(count > 1 and abs(gap) < _EPS for count, gap in zip(found["counts"], found["spacings"])):
            raise SceneError("The copies need some distance between them")
    else:
        total = _whole(found["count"], "The count", 1 if kind == "path" else 2)
    if kind == "row" and max(abs(found["spacing"]), abs(found["rise"])) < _EPS:
        raise SceneError("The copies need some distance between them")
    if kind == "circle":
        found["center"] = tuple(_three(found["center"], "The center").tolist())
        if not 0.0 < abs(found["angle"]) <= 360.0:
            raise SceneError("The angle must be from -360 to 360 degrees, and not 0")
    if kind == "path":
        found["start"], found["end"] = _number(found["start"], "Start"), _number(found["end"], "End")
        if not 0.0 <= found["start"] < found["end"] <= 100.0:
            raise SceneError("Start must come before End, and both lie between 0 and 100 percent")
    if total < 2 and kind == "grid":
        raise SceneError("A grid needs at least two objects")
    if total > MAX_COPIES:
        raise SceneError(f"An array can hold at most {MAX_COPIES} objects")
    return found


def turn_around(axis, degrees: float) -> np.ndarray:
    """A turn around a direction."""
    x, y, z = np.asarray(axis, dtype=float) / np.linalg.norm(axis)
    angle = math.radians(degrees)
    cross = np.array([[0.0, -z, y], [z, 0.0, -x], [-y, x, 0.0]])
    return np.eye(3) + math.sin(angle) * cross + (1.0 - math.cos(angle)) * cross @ cross


def _between(old, new, spare) -> np.ndarray:
    """The shortest turn from one direction to another; around ``spare`` when they are opposite."""
    cross, same = np.cross(old, new), float(np.dot(old, new))
    size = float(np.linalg.norm(cross))
    if size > 1e-9:
        return turn_around(cross, math.degrees(math.atan2(size, same)))
    if same > 0.0:
        return np.eye(3)
    side = spare - np.dot(spare, old) * old
    if np.linalg.norm(side) < 1e-6:
        side = np.cross(old, WORLD[int(np.argmin(np.abs(old)))])
    return turn_around(side, 180.0)


class Track:
    """The longest line of a drawn object, measured in the world."""

    def __init__(self, scene, path_id):
        from .viewport_render import object_world_matrix
        obj = scene.objects.get(path_id)
        if obj is None or obj.spline is None:
            raise SceneError("Choose a line you drew to put the copies along")
        fine = {**obj.spline, "steps": max(obj.spline["steps"], 24) if obj.spline["steps"] > 2 else obj.spline["steps"]}
        matrix, best = object_world_matrix(scene, path_id), None
        for line, part in zip(curves(obj.mesh.vertices, fine), parts_of(obj.spline)):
            points = world_points(matrix, line.points)
            keep = np.concatenate(([True], np.linalg.norm(np.diff(points, axis=0), axis=1) > 1e-9))
            points = points[keep]
            lengths = np.concatenate(([0.0], np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))))
            if best is None or lengths[-1] > best[1][-1]:
                best = points, lengths, part[2]
        self.points, self.places, self.closed = best
        self.length = float(self.places[-1])
        if self.length <= 1e-6:
            raise SceneError("That line has no length")
        self.ways = np.diff(self.points, axis=0) / np.diff(self.places)[:, None]

    def at(self, distance: float) -> tuple[np.ndarray, int, bool]:
        """(spot, stretch, whether it is on the corner where that stretch starts)"""
        near = int(np.argmin(np.abs(self.places - distance)))
        if abs(self.places[near] - distance) <= 1e-7 * self.length:
            if near == len(self.places) - 1:
                return self.points[near], 0 if self.closed else near - 1, self.closed
            return self.points[near], near, near > 0 or self.closed
        index = min(max(int(np.searchsorted(self.places, distance, side="right")) - 1, 0), len(self.ways) - 1)
        return self.points[index] + (distance - self.places[index]) * self.ways[index], index, False

    def samples(self) -> list:
        """[(percent, spot)] for following the line with the mouse."""
        return [(100.0 * place / self.length, tuple(spot)) for place, spot in zip(self.places.tolist(), self.points.tolist())]

    def goes_round(self, start: float, end: float) -> bool:
        return self.closed and end - start >= 100.0 - 1e-6

    def distances(self, count: int, start: float, end: float) -> list[float]:
        low, high = start * self.length / 100.0, end * self.length / 100.0
        if self.goes_round(start, end):
            return [low + index * self.length / count for index in range(count)]
        if count == 1:
            return [(low + high) / 2.0]
        return np.linspace(low, high, count).tolist()

    def turns(self, facing) -> tuple[list, np.ndarray, bool]:
        """The turn at every stretch that points ``facing`` along the line, its directions, and whether things stay upright."""
        up = np.array(WORLD[2])
        upright = abs(facing[2]) < 0.7 and float(np.abs(self.ways[:, 2]).max()) < 0.7
        ways, first = self.ways, np.asarray(facing, dtype=float)
        if upright:  # lamp posts stay upright on a slope
            ways = ways * (1.0, 1.0, 0.0)
            ways = ways / np.linalg.norm(ways, axis=1)[:, None]
            first = first * (1.0, 1.0, 0.0)
            first = first / np.linalg.norm(first)
        found, turn, before = [], np.eye(3), first
        for way in ways:
            turn = _between(before, way, up) @ turn
            found.append(turn)
            before = way
        return found, ways, upright


def _move(shift, turn=None, around=None) -> np.ndarray:
    matrix = np.eye(4)
    matrix[:3, 3] = shift
    if turn is not None:
        matrix[:3, :3] = turn
        matrix[:3, 3] += np.asarray(around) - turn @ np.asarray(around)
    return matrix


def placements(scene, reference, kind: str, settings, directions=WORLD) -> list[np.ndarray]:
    """Where every copy goes: world movements of the originals, whose middle or pivot is ``reference``."""
    values, ways = checked(kind, settings), np.asarray(directions, dtype=float)
    reference = np.asarray(reference, dtype=float)
    axis = ways["XYZ".index(values["axis"])] if "axis" in values else None
    if kind == "row":
        step = row_step(values, ways)
        return [_move(index * step) for index in range(1, values["count"])]
    if kind == "grid":
        nx, ny, nz = values["counts"]
        steps = np.array(values["spacings"])[:, None] * ways
        return [_move(x * steps[0] + y * steps[1] + z * steps[2])
                for z in range(nz) for y in range(ny) for x in range(nx) if x or y or z]
    if kind == "circle":
        center, count = np.array(values["center"]), values["count"]
        if values["rise"] == 0.0 and not values["turn"] and radius_of(reference, center, axis) < 1e-6:
            raise SceneError("The center is on the object itself. Move the center away from it")
        full, found = abs(values["angle"]) >= 360.0 - _EPS, []
        for index in range(1, count):
            turn = turn_around(axis, values["angle"] * index / (count if full else count - 1))
            shift = index * values["rise"] * axis
            found.append(_move(shift, turn, center) if values["turn"] else
                         _move(shift + center + turn @ (reference - center) - reference))
        return found
    track, found = Track(scene, values["path_id"]), []
    if values["turn"]:
        turns, along, upright = track.turns(axis)
    for distance in track.distances(values["count"], values["start"], values["end"]):
        spot, index, corner = track.at(distance)
        turn = np.eye(3)
        if values["turn"]:
            turn = turns[index]
            if corner:  # halfway between both stretches
                middle = along[index - 1] + along[index]
                size = float(np.linalg.norm(middle))
                if size > 1e-6:
                    turn = _between(along[index], middle / size, np.array(WORLD[2])) @ turn
        found.append(_move(spot - reference, turn, reference))
    return found


def row_step(values, ways) -> np.ndarray:
    """From one object of a row to the next. Rise goes up, or sideways when the row itself goes up."""
    return values["spacing"] * ways["XYZ".index(values["axis"])] + values["rise"] * rise_way(values["axis"], ways)


def rise_way(axis: str, ways) -> np.ndarray:
    return np.asarray(ways[0 if axis == "Z" else 2], dtype=float)


def radius_of(spot, center, axis) -> float:
    away = np.asarray(spot, dtype=float) - np.asarray(center, dtype=float)
    return float(np.linalg.norm(away - (away @ np.asarray(axis)) * np.asarray(axis)))


def sources(scene, object_ids) -> list[str]:
    """The objects to copy, without those that go along with another one. Refuses what cannot be moved freely."""
    from .groups import _roots
    from .walls import together
    ids = _roots(scene, object_ids)
    if not ids:
        raise SceneError("Select something to copy")
    for item in together(scene, ids):
        obj = scene.objects[item]
        if obj.skin_binding is not None or obj.unresolved_skin is not None or obj.collada_skin_controller is not None:
            raise SceneError(f"{obj.name} is attached to a skeleton, so Array cannot copy it")
        if obj.cloth_settings is not None:
            raise SceneError(f"{obj.name} is cloth. Make the array before turning it into cloth")
    return ids


def place(scene, obj, local) -> None:
    """Give a copy its place, without bending it."""
    from .pivots import settle
    if not settle(scene, obj, local):
        raise SceneError(f"{obj.name} would be bent out of shape, because it is linked to something with uneven "
                         "sizes. Unlink it first")


def array_objects(scene, object_ids, kind: str, directions=WORLD, **settings) -> list[list[str]]:
    """Make the copies and return their IDs, one list for every place. The originals stay where they are."""
    from .mirrors import center_of
    from .viewport_render import _world_matrices
    from .walls import together
    ids = sources(scene, object_ids)
    if not isinstance(directions, (list, tuple)) or len(directions) != 3:
        raise SceneError("Array needs three directions")
    ways = np.array([_three(way, "An Array direction") for way in directions])
    if np.abs(ways @ ways.T - np.eye(3)).max() > 1e-6:
        raise SceneError("The Array directions must stand square to each other")
    parts = together(scene, ids)
    if kind == "path" and settings.get("path_id") in parts:
        raise SceneError("Choose another line than the one that is copied")
    places = placements(scene, center_of(scene, ids), kind, settings, ways)
    if len(places) * sum(len(scene.objects[item].mesh.vertices) for item in parts) > MAX_POINTS:
        raise SceneError("That many copies would be too heavy. Make fewer copies")
    worlds = {item: np.array(matrix) for item, matrix in _world_matrices(scene).items()
              if item in ids or any(scene.objects[one].parent_id == item for one in ids)}
    made: list[str] = []
    for start in range(0, len(places), 200):
        scene.copy_objects(ids, min(200, len(places) - start))
        made += scene.selected_object_ids
    groups = [made[index:index + len(ids)] for index in range(0, len(made), len(ids))]
    for movement, copies in zip(places, groups):
        for source, twin in zip(ids, copies):
            obj, local = scene.objects[twin], movement @ worlds[source]
            if obj.parent_id:
                local = np.linalg.solve(worlds[obj.parent_id], local)
            local[3] = (0.0, 0.0, 0.0, 1.0)
            place(scene, obj, local)
    # Everything that belongs together stays selected, ready to be grouped.
    chosen = [*([] if kind == "path" else ids), *made]
    scene.set_object_selection(chosen, made[-1] if kind == "path" else ids[-1])
    return groups
