# SPDX-License-Identifier: GPL-2.0-or-later
"""Lines and curves made of points with handles, like the splines of 3ds Max.

A line is a scene object without polygons. Its mesh holds three vertices per point: the point
itself, its incoming handle and its outgoing handle. Whatever moves vertices (gizmos, pivots,
links, copies) therefore works on lines too. ``SceneObject.spline`` holds the rest: the type of
every point, whether the line is closed, and the steps drawn between two points.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Mapping

import numpy as np

TYPES = ("corner", "smooth", "bezier", "bezier_corner")
STEPS = 6  # between two points, as in 3ds Max
MAX_STEPS = 100
MAX_POINTS = 4096
_ROUND = 4.0 / 3.0 * (math.sqrt(2.0) - 1.0)  # handle length of a quarter circle


def record(types, closed: bool = False, steps: int = STEPS) -> dict[str, Any]:
    return {"types": list(types), "closed": bool(closed), "steps": int(steps)}


def problem(spline: Any, vertex_count: int) -> str | None:
    """Why this data is not a usable line, or ``None``."""
    if not isinstance(spline, dict) or set(spline) != {"types", "closed", "steps"}:
        return "Line data is incomplete"
    types = spline["types"]
    if not isinstance(types, list) or any(item not in TYPES for item in types):
        return "Line point types are invalid"
    if not 2 <= len(types) <= MAX_POINTS:
        return f"A line needs from 2 to {MAX_POINTS:,} points"
    if type(spline["closed"]) is not bool:
        return "Line closed state must be true or false"
    if type(spline["steps"]) is not int or not 0 <= spline["steps"] <= MAX_STEPS:
        return f"Line steps must be from 0 to {MAX_STEPS}"
    if vertex_count != 3 * len(types):
        return "Line points and handles do not match"
    return None


def controls(vertices) -> np.ndarray:
    """Points and handles as an array: [point number][point, incoming, outgoing][x, y, z]."""
    return np.array(vertices, dtype=float).reshape(-1, 3, 3)


def handles(points: np.ndarray, types, closed: bool) -> np.ndarray:
    """The same array with the handles that count: corners have none and smooth points find their own."""
    result = points.copy()
    knots, count = points[:, 0], len(points)
    for index, kind in enumerate(types):
        if kind in ("bezier", "bezier_corner"):
            continue
        result[index, 1:] = knots[index]
        if kind == "corner" or not closed and index in (0, count - 1):
            continue
        before, after = knots[index - 1], knots[(index + 1) % count]
        span = np.linalg.norm(after - before)
        if span > 0.0:
            along = (after - before) / span
            result[index, 1] -= along * np.linalg.norm(knots[index] - before) / 3.0
            result[index, 2] += along * np.linalg.norm(after - knots[index]) / 3.0
    return result


@dataclass(frozen=True)
class Curve:
    points: np.ndarray  # along the line; a closed line ends where it starts
    segments: np.ndarray  # which stretch between two points each one is on
    amounts: np.ndarray  # and how far along it, from 0 to 1


def _segment_ends(ready: np.ndarray, closed: bool) -> np.ndarray:
    """[stretch][start, its handle, handle of the end, end]"""
    following = np.roll(ready, -1, axis=0)
    ends = np.stack((ready[:, 0], ready[:, 2], following[:, 1], following[:, 0]), axis=1)
    return ends if closed else ends[:-1]


def _is_straight(ends: np.ndarray) -> np.ndarray:
    return ((ends[:, 0] == ends[:, 1]) & (ends[:, 2] == ends[:, 3])).all(axis=1)


def _bend(ends: np.ndarray, t):
    a, b, c, d = (ends[..., i, :] for i in range(4))
    return (1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b + 3 * (1 - t) * t * t * c + t ** 3 * d


def place_on(vertices, spline: Mapping[str, Any], segment: int, amount: float) -> np.ndarray | None:
    """The spot part of the way along one stretch, or ``None`` when that stretch does not exist."""
    ends = _segment_ends(handles(controls(vertices), spline["types"], spline["closed"]), spline["closed"])
    return _bend(ends[segment], amount) if segment < len(ends) else None


def curve(vertices, spline: Mapping[str, Any]) -> Curve:
    """The line as it is drawn. Straight stretches get no steps in between."""
    ends = _segment_ends(handles(controls(vertices), spline["types"], spline["closed"]), spline["closed"])
    counts = np.where(_is_straight(ends), 1, spline["steps"] + 1)
    starts = np.concatenate(([0], np.cumsum(counts)[:-1]))
    segments = np.repeat(np.arange(len(ends)), counts)
    amounts = (np.arange(len(segments)) - starts[segments]) / counts[segments]
    points = _bend(ends[segments], amounts[:, None])
    return Curve(np.concatenate((points, ends[-1:, 3])), np.append(segments, len(ends) - 1), np.append(amounts, 1.0))


def drawn_vertices(obj) -> list:
    """What an object shows: the points along a line, or the vertices of its mesh after modifiers."""
    if obj.spline is not None:
        return list(map(tuple, curve(obj.mesh.vertices, obj.spline).points.tolist()))
    return (obj.mesh.evaluated(obj.modifiers) if obj.modifiers else obj.mesh).vertices


def with_handles(vertex_indices) -> list[int]:
    """Points together with their handles, so both move as one."""
    return sorted({3 * (index // 3) + part for index in vertex_indices for part in range(3)})


# -- starter shapes ---------------------------------------------------------


def _arc(radius: float, start: float, sweep: float) -> list:
    """Points with handles along part of a circle, counterclockwise. Angles in radians."""
    parts = max(1, math.ceil(sweep / (math.pi / 2) - 1e-9))
    reach = 4.0 / 3.0 * math.tan(sweep / parts / 4.0) * radius
    found = []
    for index in range(parts + 1):
        angle = start + sweep * index / parts
        x, y = math.cos(angle), math.sin(angle)
        spot = (radius * x, radius * y)
        before = (spot[0] + reach * y, spot[1] - reach * x) if index else spot
        after = (spot[0] - reach * y, spot[1] + reach * x) if index < parts else spot
        found.append((spot, before, after))
    return found


def shape_line(kind: str, s: Mapping[str, float]) -> tuple[list, dict[str, Any]]:
    """Return (vertices, line data) of a rectangle, circle or arc lying flat around its middle."""
    if kind == "circle":
        found = _arc(s["radius"], 0.0, 2 * math.pi)
        found = [(found[0][0], found[-1][1], found[0][2]), *found[1:-1]]
        types, closed = ["bezier"] * 4, True
    elif kind == "arc":
        sweep = (s["end"] - s["start"]) % 360.0 or 360.0
        found = _arc(s["radius"], math.radians(s["start"]), math.radians(sweep))
        types, closed = ["bezier"] * len(found), False
    else:
        x, y, r = s["width"] / 2, s["depth"] / 2, s["corner_radius"]
        closed = True
        if r <= 0.0:
            found = [(spot, spot, spot) for spot in ((-x, -y), (x, -y), (x, y), (-x, y))]
            types = ["corner"] * 4
        else:
            found, types, k = [], ["bezier"] * 8, _ROUND * r
            for sx, sy, along in ((-1, -1, 1), (1, -1, 0), (1, 1, 1), (-1, 1, 0)):  # counterclockwise
                # One point where the rounding starts and one where it ends.
                on_side = ((sx * x, sy * (y - r)), (sx * x, sy * (y - r + k)))
                on_end = ((sx * (x - r), sy * y), (sx * (x - r + k), sy * y))
                first, second = (on_side, on_end) if along else (on_end, on_side)
                found.append((first[0], first[0], first[1]))
                found.append((second[0], second[1], second[0]))
    vertices = [(float(part[0]), float(part[1]), 0.0) for item in found for part in item]
    return vertices, record(types, closed)


# -- editing ----------------------------------------------------------------


def _line(scene, object_id: str):
    from .scene import SceneError
    obj = scene._object(object_id)
    if obj.spline is None:
        raise SceneError(f"{obj.name} is not a line")
    return obj


def _numbers(obj, point_numbers) -> list[int]:
    from .scene import SceneError
    count = len(obj.spline["types"])
    if (not isinstance(point_numbers, (list, tuple)) or not point_numbers
            or any(type(item) is not int or not 0 <= item < count for item in point_numbers)):
        raise SceneError("Select one or more points of the line first")
    return sorted(set(point_numbers))


def _apply(scene, obj, points: np.ndarray, types, closed: bool, chosen=None) -> None:
    """Store a changed line. ``chosen`` are the points to select when its points are being edited."""
    from .scene import MeshData
    obj.mesh = MeshData(list(map(tuple, points.reshape(-1, 3).tolist())), [])
    obj.spline = record(types, closed, obj.spline["steps"])
    obj.shape = None  # changed by hand
    if chosen is not None and scene.component_object_id == obj.id:
        scene.set_component_selection(obj.id, "vertex", [3 * item for item in chosen])


def add_line(scene, name: str, points, closed: bool = False, steps: int = STEPS):
    """Create a line from (place, type, incoming handle, outgoing handle) per point."""
    from .scene import MeshData, SceneError, _vector
    if not isinstance(points, (list, tuple)) or any(
            not isinstance(item, (list, tuple)) or len(item) != 4 for item in points):
        raise SceneError("Every point needs a place, a type and two handles")
    vertices = [_vector(part, 3, "Line point") for place, _kind, before, after in points
                for part in (place, before, after)]
    spline = record([item[1] for item in points], closed, steps)
    wrong = problem(spline, len(vertices))
    if wrong:
        raise SceneError(wrong)
    if len({item[:] for item in vertices[::3]}) < 2:
        raise SceneError("Place at least two points in different spots")
    obj = scene._add_object(name, MeshData(vertices, []))
    obj.spline = spline
    return obj


def set_type(scene, object_id: str, point_numbers, kind: str) -> None:
    """Change what points do with the line: sharp, smooth, or bent by handles."""
    from .scene import SceneError
    obj = _line(scene, object_id)
    if kind not in TYPES:
        raise SceneError("Unknown point type")
    chosen = _numbers(obj, point_numbers)
    points, types, closed = controls(obj.mesh.vertices), list(obj.spline["types"]), obj.spline["closed"]
    ready, count = handles(points, types, closed), len(types)
    for index in chosen:
        spot, old = points[index, 0].copy(), types[index]
        types[index] = kind
        if kind in ("corner", "smooth"):
            points[index, 1:] = spot
            continue
        points[index] = ready[index]
        if old in ("bezier", "bezier_corner") and kind == "bezier_corner":
            continue
        smooth = handles(points, ["smooth"] * count, closed)[index]
        neighbors = [points[(index + way) % count, 0] if closed or 0 <= index + way < count else spot
                     for way in (-1, 1)]
        for side in (1, 2):
            if not np.linalg.norm(points[index, side] - spot) > 0.0:
                # New handles start in line with the neighbors, or point at them for a corner.
                points[index, side] = smooth[side]
                if kind == "bezier_corner" or not np.linalg.norm(smooth[side] - spot) > 0.0:
                    points[index, side] = spot + (neighbors[side - 1] - spot) / 3.0
        if kind == "bezier":
            points[index, 1:] = in_line(points[index], 2)
    _apply(scene, obj, points, types, closed, chosen)


def in_line(point: np.ndarray, held: int) -> np.ndarray:
    """Both handles of a point after the ``held`` one (1 or 2) moved: the other turns along and keeps its length."""
    result, other = point[1:].copy(), 3 - held
    away, length = point[held] - point[0], np.linalg.norm(point[other] - point[0])
    size = np.linalg.norm(away)
    if size > 0.0 and length > 0.0:
        result[other - 1] = point[0] - away * (length / size)
    return result


def set_handles(scene, object_id: str, number: int, incoming, outgoing, free: bool = False) -> None:
    """Place both handles of one point. ``free`` lets them bend on their own from now on."""
    from .scene import SceneError, _vector
    obj = _line(scene, object_id)
    index, = _numbers(obj, [number])
    types = list(obj.spline["types"])
    if types[index] not in ("bezier", "bezier_corner"):
        raise SceneError("Only Bezier points have handles")
    if free:
        types[index] = "bezier_corner"
    points = controls(obj.mesh.vertices)
    points[index, 1] = _vector(incoming, 3, "Handle")
    points[index, 2] = _vector(outgoing, 3, "Handle")
    _apply(scene, obj, points, types, obj.spline["closed"])


def insert_point(scene, object_id: str, segment: int, amount: float) -> int:
    """Add a point on the line without changing how the line runs. Returns its number."""
    from .scene import SceneError, _number
    obj = _line(scene, object_id)
    types, closed = list(obj.spline["types"]), obj.spline["closed"]
    points = controls(obj.mesh.vertices)
    ready = handles(points, types, closed)
    ends = _segment_ends(ready, closed)
    amount = _number(amount, "Place on the line")
    if type(segment) is not int or not 0 <= segment < len(ends) or not 0.0 < amount < 1.0:
        raise SceneError("Click on the line, between two of its points")
    if len(types) >= MAX_POINTS:
        raise SceneError(f"A line can have at most {MAX_POINTS:,} points")
    a, b, c, d = ends[segment]
    after = (segment + 1) % len(types)
    if _is_straight(ends[segment:segment + 1])[0]:
        new, kind = np.array([a + (d - a) * amount] * 3), "corner"
    else:
        for index in (segment, after):  # freeze the bend these points found for themselves
            if types[index] == "smooth":
                types[index], points[index] = "bezier", ready[index]
        ab, bc, cd = (p + (q - p) * amount for p, q in ((a, b), (b, c), (c, d)))
        before, behind = ab + (bc - ab) * amount, bc + (cd - bc) * amount
        new, kind = np.array([before + (behind - before) * amount, before, behind]), "bezier"
        if types[segment] != "corner":
            points[segment, 2] = ab
        if types[after] != "corner":
            points[after, 1] = cd
    points = np.insert(points, segment + 1, new, axis=0)
    types.insert(segment + 1, kind)
    _apply(scene, obj, points, types, closed, [segment + 1])
    return segment + 1


def delete_points(scene, object_id: str, point_numbers) -> int:
    from .scene import SceneError
    obj = _line(scene, object_id)
    gone = set(_numbers(obj, point_numbers))
    keep = [index for index in range(len(obj.spline["types"])) if index not in gone]
    if len(keep) < 2:
        raise SceneError("A line needs at least two points. Delete the whole object instead")
    _apply(scene, obj, controls(obj.mesh.vertices)[keep], [obj.spline["types"][index] for index in keep],
           obj.spline["closed"] and len(keep) > 2, [])
    return len(gone)


def set_closed(scene, object_id: str, closed: bool) -> None:
    from .scene import SceneError
    obj = _line(scene, object_id)
    if closed and len(obj.spline["types"]) < 3:
        raise SceneError("A closed line needs at least three points")
    _apply(scene, obj, controls(obj.mesh.vertices), obj.spline["types"], closed)


def set_steps(scene, object_id: str, steps: int) -> None:
    from .scene import SceneError
    obj = _line(scene, object_id)
    if type(steps) is not int or not 0 <= steps <= MAX_STEPS:
        raise SceneError(f"Steps must be from 0 to {MAX_STEPS}")
    obj.spline = {**obj.spline, "steps": steps}
