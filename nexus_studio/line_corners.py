# SPDX-License-Identifier: GPL-2.0-or-later
"""Fillet: round off corners of a line, like the Fillet of 3ds Max.

A corner can be rounded when the line runs straight to and from it. The rounding never goes past
the next point; two rounded corners next to each other share the stretch between them.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Mapping

import numpy as np

from .splines import MAX_POINTS, controls, handles, parts_of

_WIDEST = 2.0 * math.pi / 3.0 + 1e-9  # one curve follows a circle closely up to here
_SAME = 1e-6  # of a stretch: points closer than this become one


@dataclass(frozen=True)
class Corner:
    spot: np.ndarray
    back: np.ndarray  # directions to the points before and after
    ahead: np.ndarray
    turn: float  # how far the line turns here, in radians
    room: tuple[float, float]  # how much of both stretches the rounding can use

    @property
    def reach(self) -> float:
        """How far a rounding with radius 1 starts from the corner."""
        return math.tan(self.turn / 2.0)

    @property
    def most(self) -> float:
        return min(self.room) / self.reach


def _straight(start, out, into, end) -> bool:
    """Whether a stretch runs straight. Handles may lie on it, as a Bezier Corner has them."""
    along = end - start
    length = np.linalg.norm(along)
    if length < 1e-9:
        return False
    for handle in (out - start, into - start):
        place = handle @ along / length ** 2
        if not -_SAME <= place <= 1.0 + _SAME or np.linalg.norm(handle - along * place) > _SAME * length:
            return False
    return True


def _ready(points, spline) -> np.ndarray:
    return np.concatenate([handles(points[a:b], spline["types"][a:b], shut) for a, b, shut in parts_of(spline)])


def corners(points: np.ndarray, spline: Mapping[str, Any], numbers) -> dict[int, Corner]:
    """Those of the points that can be rounded, by their number."""
    ready, wanted, found = _ready(points, spline), set(numbers), {}
    for start, stop, closed in parts_of(spline):
        for number in range(start, stop):
            if number not in wanted or not closed and number in (start, stop - 1):
                continue
            before = number - 1 if number > start else stop - 1
            after = number + 1 if number + 1 < stop else start
            here, one, other = ready[number], ready[before], ready[after]
            if not (_straight(one[0], one[2], here[1], here[0]) and _straight(here[0], here[2], other[1], other[0])):
                continue
            lengths = np.linalg.norm(one[0] - here[0]), np.linalg.norm(other[0] - here[0])
            back, ahead = (one[0] - here[0]) / lengths[0], (other[0] - here[0]) / lengths[1]
            turn = math.pi - math.acos(min(1.0, max(-1.0, float(back @ ahead))))
            if 1e-3 < turn < math.pi - 1e-3:  # not in the middle of a straight line, and not straight back
                found[number] = before, after, here[0], back, ahead, turn, lengths
    return {number: Corner(spot, back, ahead, turn, (float(lengths[0]) / (2.0 if before in found else 1.0),
                                                     float(lengths[1]) / (2.0 if after in found else 1.0)))
            for number, (before, after, spot, back, ahead, turn, lengths) in found.items()}


def _rounding(corner: Corner, radius: float) -> list:
    """Points with handles from where the rounding starts to where it ends."""
    if radius >= corner.most * (1.0 - _SAME):
        radius = corner.most
    middle = corner.back + corner.ahead
    center = corner.spot + middle / np.linalg.norm(middle) * radius / math.cos(corner.turn / 2.0)
    out = (corner.spot + corner.back * radius * corner.reach - center) / radius
    pieces = math.ceil(corner.turn / _WIDEST)
    pull = 4.0 / 3.0 * math.tan(corner.turn / pieces / 4.0) * radius
    found = []
    for index in range(pieces + 1):
        angle = corner.turn * index / pieces
        spot = center + radius * (math.cos(angle) * out - math.sin(angle) * corner.back)
        way = pull * (-math.sin(angle) * out - math.cos(angle) * corner.back)
        found.append(np.array([spot, spot - way if index else spot, spot + way if index < pieces else spot]))
    return found


def bend_type(point: np.ndarray) -> str:
    """The point type that fits these handles."""
    into, out = point[1] - point[0], point[2] - point[0]
    sizes = np.linalg.norm(into), np.linalg.norm(out)
    if not sizes[0] > 0.0 and not sizes[1] > 0.0:
        return "corner"
    if sizes[0] > 0.0 and sizes[1] > 0.0 and np.linalg.norm(into / sizes[0] + out / sizes[1]) > 1e-3:
        return "bezier_corner"
    return "bezier"


def round_corners(points: np.ndarray, spline: Mapping[str, Any], radii: Mapping[int, float]):
    """Return (points, types, parts, numbers of the new points) with these corners rounded."""
    found = corners(points, spline, [number for number, radius in radii.items() if radius > 0.0])
    ready, points, types = _ready(points, spline), points.copy(), spline["types"]
    made, made_types, parts, fresh = [], [], [], []
    for start, stop, closed in parts_of(spline):
        count = stop - start
        for number in range(start, stop):  # a straight stretch that gets shorter needs no handles
            if number in found:
                for near, side in ((start + (number - start - 1) % count, 2), (start + (number - start + 1) % count, 1)):
                    points[near, side] = ready[near, side] = points[near, 0]
        items = []  # [point with handles, type, is new]
        for number in range(start, stop):
            if number in found:
                items += [[item, "bezier", True] for item in _rounding(found[number], radii[number])]
            else:
                items.append([points[number], types[number], False, ready[number]])
        size = max(1e-9, float(np.ptp(points[start:stop, 0], axis=0).max()))
        kept = []
        for item in items:
            if kept and _meet(kept[-1], item, size):
                kept[-1] = _merged(kept[-1], item)
            else:
                kept.append(item)
        if closed and len(kept) > 2 and _meet(kept[-1], kept[0], size):
            kept[0] = _merged(kept.pop(), kept[0])
        fresh += [len(made) + index for index, item in enumerate(kept) if item[2]]
        made += [item[0] for item in kept]
        made_types += [item[1] for item in kept]
        parts.append([len(kept), closed])
    return np.array(made), made_types, parts, fresh


def _meet(first, second, size: float) -> bool:
    return (first[2] or second[2]) and np.linalg.norm(first[0][0] - second[0][0]) <= _SAME * size


def _merged(first, second):
    """One point instead of two in the same spot. A Smooth one keeps the bend it had."""
    one, other = (item[3] if item[1] == "smooth" else item[0] for item in (first, second))
    point = np.array([one[0], one[1], other[2] + one[0] - other[0]])
    if first[1] == "corner":
        point[1] = point[0]
    if second[1] == "corner":
        point[2] = point[0]
    return [point, bend_type(point), True]


def largest(points: np.ndarray, spline: Mapping[str, Any], numbers) -> float:
    """The radius at which none of these corners can get any rounder, or 0."""
    return max((corner.most for corner in corners(points, spline, numbers).values()), default=0.0)


def fillet_points(scene, object_id: str, numbers, radius: float) -> int:
    """Round off corners of a line. Returns how many were rounded."""
    from .scene import SceneError, _number
    from .splines import _apply, _line, _numbers
    obj = _line(scene, object_id)
    chosen, radius = _numbers(obj, numbers), _number(radius, "Fillet radius")
    if not radius > 0.0:
        raise SceneError("The Fillet radius must be greater than zero")
    points = controls(obj.mesh.vertices)
    found = corners(points, obj.spline, chosen)
    if not found:
        raise SceneError("Fillet rounds off a corner between two straight pieces. Select a point like that first")
    points, types, parts, fresh = round_corners(points, obj.spline, dict.fromkeys(found, radius))
    if len(types) > MAX_POINTS:
        raise SceneError(f"A line can have at most {MAX_POINTS:,} points")
    _apply(scene, obj, points, types, parts, fresh)
    return len(found)
