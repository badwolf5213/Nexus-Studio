# SPDX-License-Identifier: GPL-2.0-or-later
"""Break and Trim for lines, like those of 3ds Max.

Break cuts a line at its selected points. Trim removes the clicked piece up to where the line
crosses itself or another line. A place on a line is the number of the stretch, counted from the
start of that line, plus how far along the stretch it lies.
"""

from __future__ import annotations

import math
from typing import Any, Mapping

import numpy as np

from .line_corners import bend_type
from .splines import (
    MAX_PARTS, MAX_POINTS, _bend, _is_straight, _part_ends, controls, handles, part_with, parts_of,
)

_SAMPLES = 24  # pieces of a curved stretch, to find roughly where it crosses another
_CLOSE = 1e-5  # places closer than this are the same


def _even(ends: np.ndarray) -> np.ndarray:
    """Straight stretches with handles that make their places run evenly."""
    ends, straight = ends.copy(), _is_straight(ends)
    along = ends[straight, 3] - ends[straight, 0]
    ends[straight, 1], ends[straight, 2] = ends[straight, 0] + along / 3.0, ends[straight, 0] + along * 2.0 / 3.0
    return ends


def _between(ends: np.ndarray, low: float, high: float) -> np.ndarray:
    """The part of one stretch from ``low`` to ``high``."""
    for amount, keep_end in ((low, True), (high if low <= 0.0 else (high - low) / (1.0 - low), False)):
        if amount <= 0.0 and keep_end or amount >= 1.0 and not keep_end:
            continue
        a, b, c, d = ends
        ab, bc, cd = a + (b - a) * amount, b + (c - b) * amount, c + (d - c) * amount
        abc, bcd = ab + (bc - ab) * amount, bc + (cd - bc) * amount
        middle = abc + (bcd - abc) * amount
        ends = np.array([middle, bcd, cd, d] if keep_end else [a, ab, abc, middle])
    return ends


def _piece(points: np.ndarray, spline: Mapping[str, Any], part, low: float, high: float):
    """(points, types) of an open line that runs along another one between two places."""
    start, stop, closed = part
    count, types = stop - start, spline["types"][start:stop]
    ready, ends = handles(points[start:stop], types, closed), _part_ends(points, spline, part)
    straight, even = _is_straight(ends), _even(ends)
    made, made_types = [], []
    first, last = math.floor(low + _CLOSE), math.ceil(high - _CLOSE)
    for stretch in range(first, last):
        index = stretch % count
        cut = _between(even[index], max(0.0, low - stretch) if low - stretch > _CLOSE else 0.0,
                       high - stretch if stretch + 1 - high > _CLOSE else 1.0)
        a, b, c, d = (cut[0], cut[0], cut[3], cut[3]) if straight[index] else cut
        if not made:
            made.append([a, a, b])
        else:
            made[-1][2] = b
        made.append([d, c, d])
    for number, item in enumerate(made):
        place = first + number  # a point of the old line, unless it is an end that was cut
        old = place % count
        whole = low - _CLOSE <= place - 1 and place + 1 <= high + _CLOSE
        an_end = not closed and types[old] != "smooth" and (  # with the stretch next to it still whole
            number == place == 0 and low <= _CLOSE and high >= 1 - _CLOSE
            or number == len(made) - 1 and place == count - 1 and high >= place - _CLOSE and low <= place - 1 + _CLOSE)
        if whole and 0 < number < len(made) - 1 or an_end:
            made[number], kind = points[start + old].tolist(), types[old]
            if kind == "smooth":  # it finds its own handles again
                made[number] = [ready[old, 0]] * 3
        else:
            kind = bend_type(np.array(item))
        made_types.append(kind)
    return np.array(made, dtype=float), made_types


def _replaced(points, spline, part, pieces):
    """Return (points, types, parts) with one line replaced by open pieces."""
    found, types, parts = [], [], []
    for start, stop, closed in parts_of(spline):
        if start == part[0]:
            for piece, piece_types in pieces:
                found.append(piece)
                types += piece_types
                parts.append([len(piece_types), False])
        else:
            found.append(points[start:stop])
            types += spline["types"][start:stop]
            parts.append([stop - start, closed])
    return np.concatenate(found), types, parts


def _store(scene, obj, made, chosen):
    from .scene import SceneError
    from .splines import _apply
    points, types, parts = made
    if len(parts) > MAX_PARTS or len(types) > MAX_POINTS:
        raise SceneError(f"One object can hold at most {MAX_PARTS} lines and {MAX_POINTS:,} points")
    _apply(scene, obj, points, types, parts, chosen)


# -- Break ------------------------------------------------------------------


def can_break(spline: Mapping[str, Any], numbers) -> list[int]:
    """Those of the points where a line can be cut: not the ends of an open line."""
    return [number for number in sorted(set(numbers)) for start, stop, closed in [part_with(spline, number)]
            if closed or start < number < stop - 1]


def break_points(scene, object_id: str, numbers) -> int:
    """Cut a line at these points. Both ends stay in place, and one of each is selected. Returns the cuts."""
    from .scene import SceneError
    from .splines import _line, _numbers
    obj = _line(scene, object_id)
    cuts = can_break(obj.spline, _numbers(obj, numbers))
    if not cuts:
        raise SceneError("The line already ends here. Select a point in the middle of it")
    points, spline = controls(obj.mesh.vertices), obj.spline
    found, types, parts, chosen = [], [], [], []
    for part in parts_of(spline):
        start, stop, closed = part
        here = [number - start for number in cuts if start <= number < stop]
        if not here:
            pieces = [(points[start:stop], spline["types"][start:stop])]
        else:
            places = [*here, here[0] + stop - start] if closed else [0, *here, stop - start - 1]
            pieces = [_piece(points, spline, part, low, high) for low, high in zip(places, places[1:])]
        for index, (piece, piece_types) in enumerate(pieces):
            if here and (closed or index):
                chosen.append(len(types))  # the start of a piece, so that dragging it opens the gap
            found.append(piece)
            types += piece_types
            parts.append([len(piece_types), closed and not here])
    _store(scene, obj, (np.concatenate(found), types, parts), chosen)
    return len(cuts)


# -- Trim -------------------------------------------------------------------


def _facing(points: np.ndarray) -> np.ndarray:
    """The direction a line is flat in; that is where crossings are looked for."""
    size = max(1e-12, float(np.ptp(points, axis=0).max()))
    upright = np.array((0.0, 0.0, 1.0))
    if np.ptp(points[:, 2]) <= 1e-6 * size:
        return upright
    _u, sizes, ways = np.linalg.svd(points - points.mean(axis=0), full_matrices=False)
    if len(sizes) > 2 and sizes[1] > 1e-6 * sizes[0]:
        return ways[2]
    normal = upright - ways[0] * ways[0][2]  # a straight line that climbs
    return normal / np.linalg.norm(normal) if np.linalg.norm(normal) > 1e-3 else np.array((0.0, 1.0, 0.0))


def _cross(a, b):
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def _slope(ends, t):
    a, b, c, d = ends
    return 3 * (1 - t) ** 2 * (b - a) + 6 * (1 - t) * t * (c - b) + 3 * t * t * (d - c)


def _meetings(one: np.ndarray, other: np.ndarray, straight) -> list[tuple[float, float]]:
    """Where two flat stretches cross: how far along each of them."""
    counts = [1 if flat else _SAMPLES for flat in straight]
    runs = [_bend(ends, np.linspace(0.0, 1.0, count + 1)[:, None]) for ends, count in zip((one, other), counts)]
    p, q = runs[0][:-1, None], runs[1][None, :-1]
    r, s = np.diff(runs[0], axis=0)[:, None], np.diff(runs[1], axis=0)[None]
    turn = _cross(r, s)
    usable = np.abs(turn) > 1e-9 * np.linalg.norm(r, axis=-1) * np.linalg.norm(s, axis=-1)
    safe = np.where(usable, turn, 1.0)
    t, u = _cross(q - p, s) / safe, _cross(q - p, r) / safe
    slack = 1e-6 if all(straight) else 0.02  # curves are only straightened here, so look a little further
    size = max(float(np.ptp(np.concatenate((one, other)), axis=0).max()), 1e-12)
    found = []
    for i, j in zip(*np.nonzero(usable & (t >= -slack) & (t <= 1 + slack) & (u >= -slack) & (u <= 1 + slack))):
        x, y = (i + t[i, j]) / counts[0], (j + u[i, j]) / counts[1]
        for _step in range(12):
            gap = _bend(other, y) - _bend(one, x)
            if np.abs(gap).max() <= 1e-12 * size:
                break
            way, across = _slope(one, x), _slope(other, y)
            turned = _cross(way, across)
            if abs(turned) < 1e-15 * size * size:
                break
            x, y = x + _cross(gap, across) / turned, y + _cross(gap, way) / turned
            if not (-0.5 < x < 1.5 and -0.5 < y < 1.5):
                break
        if (-1e-6 <= x <= 1 + 1e-6 and -1e-6 <= y <= 1 + 1e-6
                and np.linalg.norm(_bend(one, x) - _bend(other, y)) <= 1e-7 * size):
            found.append((min(1.0, max(0.0, x)), min(1.0, max(0.0, y))))
    return found


def crossings(scene, object_id: str, part) -> list[float]:
    """The places where one line of an object meets itself or any other line in sight, in order."""
    from .line_models import is_flat
    from .viewport_render import _world_matrices, hidden_object_ids
    obj, matrices, hidden = scene.objects[object_id], _world_matrices(scene), hidden_object_ids(scene)
    points = controls(obj.mesh.vertices)
    start, stop, closed = part
    mine = _part_ends(points, obj.spline, part)
    normal = _facing(mine.reshape(-1, 3))
    side = np.cross(normal, (1.0, 0.0, 0.0) if abs(normal[0]) < 0.9 else (0.0, 1.0, 0.0))
    side /= np.linalg.norm(side)
    flat = np.column_stack((side, np.cross(normal, side)))
    inverse = np.linalg.inv(np.array(matrices[object_id]))

    def seen(ends):
        return _even(ends) @ flat, _is_straight(ends)

    own, own_straight = seen(mine)
    found: list[float] = []

    def compare(others, straight, itself=False):
        low, high = own.min(axis=1), own.max(axis=1)
        edge = 1e-6 * max(float(np.ptp(own.reshape(-1, 2), axis=0).max()), 1e-12)
        other_low, other_high = others.min(axis=1), others.max(axis=1)
        near = ((low[:, None] <= other_high[None] + edge) & (other_low[None] <= high[:, None] + edge)).all(axis=2)
        for i, j in zip(*np.nonzero(near)):
            if itself and j <= i:
                continue
            for x, y in _meetings(own[i], others[j], (own_straight[i], straight[j])):
                if itself and (j == i + 1 and x > 1 - _CLOSE and y < _CLOSE
                               or closed and i == 0 and j == len(own) - 1 and x < _CLOSE and y > 1 - _CLOSE):
                    continue  # two stretches always share the point between them
                found.extend((i + x, j + y) if itself else (i + x,))

    compare(own, own_straight, True)
    for other in scene.objects.values():
        if other.spline is None or other.id != object_id and (other.id in hidden or not is_flat(other)):
            continue
        theirs = controls(other.mesh.vertices)
        for item in parts_of(other.spline):
            if other.id == object_id and item[0] == start:
                continue
            ends = _part_ends(theirs, other.spline, item)
            if other.id != object_id:
                matrix = inverse @ np.array(matrices[other.id])
                ends = _placed(ends, matrix)
            compare(*seen(ends))
    length, result = stop - start if closed else stop - start - 1, []
    for place in sorted(place % length if closed else place for place in found):
        if not closed and not _CLOSE < place < length - _CLOSE:
            continue  # nothing sticks out here
        if not result or place - result[-1] > _CLOSE:
            result.append(place)
    if closed and len(result) > 1 and result[0] + length - result[-1] <= _CLOSE:
        result.pop()
    return result


def _placed(ends: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    straight = _is_straight(ends)
    ends = ends @ matrix[:3, :3].T + matrix[:3, 3]
    ends[straight, 1], ends[straight, 2] = ends[straight, 0], ends[straight, 3]
    return ends


def trimmed_range(part, places: list[float], place: float) -> tuple[float, float]:
    """From where to where the piece at ``place`` runs. On a closed line it can run past the first point."""
    from .scene import SceneError
    start, stop, closed = part
    if closed:
        if len(places) < 2:
            raise SceneError("Trim needs two places where this closed line crosses another line")
        length = stop - start
        after = next((item for item in places if item > place), places[0] + length)
        before = next((item for item in reversed(places) if item <= place), places[-1] - length)
        return (before, after) if before >= 0.0 else (before + length, after + length)
    if not places:
        raise SceneError("This line does not cross another line, so there is nothing to trim")
    return (next((item for item in reversed(places) if item <= place), 0.0),
            next((item for item in places if item > place), float(stop - start - 1)))


def piece_line(vertices, spline: Mapping[str, Any], part, low: float, high: float) -> np.ndarray:
    """The piece between two places as it is drawn."""
    ends = _even(_part_ends(controls(vertices), spline, part))
    spots = [low, *(place for stretch in range(math.floor(low), math.ceil(high))
                    for place in stretch + np.arange(0, 12) / 12.0 if low < place < high), high]
    found = []
    for spot in spots:
        stretch = min(math.floor(spot), math.ceil(high) - 1)
        found.append(_bend(ends[stretch % len(ends)], spot - stretch))
    return np.array(found)


def trim(scene, object_id: str, segment: int, amount: float) -> None:
    """Remove the piece of a line at this spot, up to the nearest crossings on both sides."""
    from .scene import SceneError, _number
    from .splines import _line, next_point
    obj = _line(scene, object_id)
    amount = _number(amount, "Place on the line")
    if (type(segment) is not int or not 0 <= segment < len(obj.spline["types"]) or not 0.0 <= amount <= 1.0
            or next_point(obj.spline, segment) is None):
        raise SceneError("Click on a line")
    part = part_with(obj.spline, segment)
    low, high = trimmed_range(part, crossings(scene, object_id, part), segment - part[0] + amount)
    points, last = controls(obj.mesh.vertices), part[1] - part[0] - 1
    left = ([(high, low + last + 1)] if part[2] else
            [(a, b) for a, b in ((0.0, low), (high, float(last))) if b - a > _CLOSE])
    if part[2] and left[0][0] >= last + 1:
        left = [(left[0][0] - last - 1, left[0][1] - last - 1)]
    pieces = [_piece(points, obj.spline, part, *item) for item in left]
    _store(scene, obj, _replaced(points, obj.spline, part, pieces), [])
