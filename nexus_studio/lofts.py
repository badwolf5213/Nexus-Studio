# SPDX-License-Identifier: GPL-2.0-or-later
"""Loft for lines, like the Loft compound object of 3ds Max: a surface through several shapes on a path.

The line is the path. Each shape is a copy of another line and has a place on the path, in percent.
Shapes are matched corner to corner when they have equally many corners, and otherwise by the way
around, turned so that the surface twists as little as possible. Only ``angle`` twists it on purpose.
"""

from __future__ import annotations

from functools import lru_cache
import json
import math

import numpy as np

from .line_models import (
    DEFAULTS, MAX_CORNERS, MAX_FACES, MOST, Outline, _caps, _finished, _line, _lines_or_error, _outlines, _regions,
    _texture_lengths, surface_maker, with_maker,
)
from .sweeps import CUSTOM, _UP, _path, _picked, _section, _skin, _stand, drawn_problem

MAX_SHAPES = 32
MAX_STEPS = 100
MAX_ANGLE = 3600.0
GAP = 0.1  # percent of the path that shapes stay apart
_SWITCHES = ("linear", "smooth_section", "smooth_path", "banking", "flip", "cap_start", "cap_end", "mirror")


def settings_problem(values) -> str | None:
    def number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

    shapes = values["shapes"]
    if not isinstance(shapes, (list, tuple)) or not shapes:
        return "Loft needs a shape. Click Add Shape, then click the line you want to use"
    if len(shapes) > MAX_SHAPES:
        return f"Loft can use {MAX_SHAPES} shapes"
    for item in shapes:
        if not isinstance(item, dict) or set(item) != {"place", "shape", "scale", "angle"}:
            return "A Loft shape is incomplete"
        wrong = drawn_problem(item["shape"])
        if wrong:
            return wrong
        if not number(item["place"]) or not 0.0 <= item["place"] <= 100.0:
            return "The place of a shape must be from 0 to 100 percent of the path"
        if not number(item["scale"]) or not 1e-6 <= item["scale"] <= MOST:
            return "The size of a shape must be larger than zero"
        if not number(item["angle"]) or abs(item["angle"]) > MAX_ANGLE:
            return f"The angle of a shape must be from -{MAX_ANGLE:.0f} to {MAX_ANGLE:.0f}"
    if any(after["place"] - before["place"] < GAP - 1e-9 for before, after in zip(shapes, shapes[1:])):
        return "Two shapes cannot be at the same place on the path"
    if type(values["steps"]) is not int or not 0 <= values["steps"] <= MAX_STEPS:
        return f"Path Steps must be from 0 to {MAX_STEPS}"
    if any(type(values[key]) is not bool for key in _SWITCHES):
        return "Loft options must be on or off"
    way = values["direction"]
    if not isinstance(way, (list, tuple)) or len(way) != 3 or not all(map(number, way)) or math.hypot(*way) < 1e-9:
        return "Loft needs a direction"
    return None


# -- matching the shapes -----------------------------------------------------


class _Around:
    """One line of a shape: its corners, and how far around each of them is, from 0 to 1."""

    def __init__(self, line: Outline):
        self.points, self.sharp, self.closed = line.points[:, :2], line.sharp.copy(), line.closed
        reach = np.array(_texture_lengths(line))
        self.at = (reach / reach[-1])[:len(line)]
        if not line.closed:
            self.sharp[[0, -1]] = False

    def corners(self):
        return self.at[self.sharp]

    def spots(self, places):
        return np.stack([np.interp(places, self.at, self.points[:, axis], period=1.0 if self.closed else None)
                         for axis in (0, 1)], axis=1)

    def moved(self, at) -> _Around:
        """The same line with other places for its corners."""
        made = object.__new__(_Around)
        made.closed = self.closed
        order = np.argsort(at, kind="stable")
        made.at, made.points, made.sharp = np.asarray(at)[order], self.points[order], self.sharp[order]
        return made


def _form(line: _Around, places):
    """Places around the line without its position and size, to compare forms."""
    spots = line.spots(places)
    spots = spots - spots.mean(axis=0)
    return spots / max(1e-12, math.sqrt(float((spots ** 2).sum(axis=1).mean())))


def _aligned(line: _Around, before: _Around, known: dict) -> _Around:
    """Turn a line around to where it twists least against the one before it."""
    corners = line.corners()
    anchors = known.get(len(corners))
    exact, other = [], []
    if not line.closed:
        for at, sharp in ((line.at, corners), (1.0 - line.at, (1.0 - corners)[::-1])):
            if anchors is not None and len(anchors):
                at = np.interp(at, [0.0, *sharp, 1.0], [0.0, *anchors, 1.0])
            exact.append(line.moved(at))
    elif anchors is not None and len(corners) > 1:
        goal = np.append((anchors - anchors[0]) % 1.0, 1.0)
        for start in corners:
            own = np.append(np.sort((corners - start) % 1.0), 1.0)
            at = (np.interp((line.at - start) % 1.0, own, goal) + anchors[0]) % 1.0
            exact.append(line.moved(at))
    else:
        exact = [line.moved((line.at - at + before.at[0]) % 1.0) for at in line.at]
        other = [line.moved((line.at + turn) % 1.0) for turn in np.arange(128) / 128.0]
    places = np.arange(128) / (128.0 if line.closed else 127.0)
    goal = _form(before, places)
    costs = [round(float(((_form(item, places) - goal) ** 2).sum(axis=1).mean()), 9) for item in exact + other]
    first = int(np.argmin(costs[:len(exact)]))
    best = int(np.argmin(costs))
    return exact[first] if costs[first] <= costs[best] + 0.002 else (exact + other)[best]


def _columns(lines: list[_Around]):
    """Places around that serve every shape: all hard corners, and the points of curves between them."""
    found = []  # (place, hard)

    def near(place):
        gaps = [abs(place - item[0]) for item in found]
        return min((min(gap, 1.0 - gap) if lines[0].closed else gap for gap in gaps), default=1.0)

    if not lines[0].closed:
        found += [(0.0, False), (1.0, False)]
    for line in lines:
        found += [(float(place), True) for place in line.corners() if near(place) > 1e-5]
    for line in lines:
        at = line.at
        gaps = np.diff(np.append(at, at[0] + 1.0)) if line.closed else np.append(np.diff(at), 1.0)
        room = np.minimum(gaps, np.roll(gaps, 1))
        found += [(float(place), False) for place, gap, hard in zip(at, room, line.sharp)
                  if not hard and near(place) > 0.3 * gap]
    found.sort()
    return np.array([item[0] for item in found]), np.array([item[1] for item in found])


def _matched(shapes: list[list[Outline]]) -> list[list[Outline]]:
    """The lines of every shape in the order of the first one, for shapes with holes."""
    from .scene import SceneError
    result = []
    for number, lines in enumerate(shapes):
        whole = np.concatenate([line.points for line in lines])
        low, size = whole.min(axis=0), max(float(np.ptp(whole, axis=0).max()), 1e-12)

        def role(line):
            ring = line.points
            area = float((ring[:, 0] * np.roll(ring[:, 1], -1) - ring[:, 1] * np.roll(ring[:, 0], -1)).sum())
            return line.closed, line.closed and area < 0.0

        rated = [(role(line), (line.points.mean(axis=0) - low) / size, line) for line in lines]
        if not number:
            first, order = rated, rated
        else:
            if sorted(item[0] for item in rated) != sorted(item[0] for item in first):
                raise SceneError("The shapes do not fit together. All of them have to be closed or all open, "
                                 "with equally many holes")
            left, order = list(rated), []
            for wanted, middle, _line_ in first:
                best = min((item for item in left if item[0] == wanted), key=lambda item: float(np.linalg.norm(item[1] - middle)))
                left = [item for item in left if item is not best]
                order.append(best)
        result.append([item[2] for item in order])
    return result


@lru_cache(maxsize=32)
def _fitted(shapes: str, mirror: bool):
    """Return (lines with hard corners marked, spots[shape, corner, xy], meters along each line)."""
    from .scene import SceneError
    drawn = [_regions(_section({**DEFAULTS["sweep"], "section": CUSTOM, "shape": shape,
                                "scale": scale}), _UP)[0] for shape, scale in json.loads(shapes)]
    lines, spots, reaches = [], [], []
    for same in zip(*_matched(drawn)):
        around, known = [], {}
        for line in map(_Around, same):
            if around:
                line = _aligned(line, around[-1], known)
            around.append(line)
            known.setdefault(len(line.corners()), line.corners())
        places, hard = _columns(around)
        found = np.stack([line.spots(places) for line in around])
        closed = around[0].closed
        if mirror:  # last, so that a mirrored model has the same form
            found = found * (-1.0, 1.0)
            if closed:  # still counterclockwise
                found, hard = found[:, ::-1], hard[::-1]
        lines.append(Outline(np.column_stack((found[0], np.zeros(len(places)))), hard, closed))
        spots.append(found)
        steps = np.linalg.norm(np.roll(found, -1, axis=1) - found, axis=2).mean(axis=0)
        reaches.append(np.concatenate(([0.0], np.cumsum(steps if closed else steps[:-1]))).tolist())
    spots = np.concatenate(spots, axis=1)
    if spots.shape[1] > MAX_CORNERS:
        raise SceneError(f"The shapes have more than {MAX_CORNERS:,} corners together. Lower the Steps of those lines")
    return lines, spots, reaches


def _fit(settings):
    return _fitted(json.dumps([(item["shape"], item["scale"]) for item in settings["shapes"]]), settings["mirror"])


# -- along the path ----------------------------------------------------------


def _between(places, values, at, closed: bool, linear: bool):
    """Values between the shapes. Smooth, but never beyond the values of the neighbors."""
    places, values, at = np.asarray(places, dtype=float), np.asarray(values, dtype=float), np.asarray(at, dtype=float)
    if len(places) == 1:
        return np.repeat(values, len(at), axis=0)
    if closed:  # goes on around the start
        places = np.concatenate((places[-2:] - 1.0, places, places[:2] + 1.0))
        values = np.concatenate((values[-2:], values, values[:2]))
    at = np.clip(at, places[0], places[-1])
    wide = (slice(None),) + (None,) * (values.ndim - 1)
    widths = np.diff(places)
    slopes = np.diff(values, axis=0) / widths[wide]
    part = np.clip(np.searchsorted(places, at, side="right") - 1, 0, len(widths) - 1)
    width = widths[part][wide]
    t = (at - places[part])[wide] / width
    if linear:
        return values[part] + slopes[part] * t * width
    tangents = np.empty_like(values)
    before, after = slopes[:-1], slopes[1:]
    one, two = (2.0 * widths[1:] + widths[:-1])[wide], (widths[1:] + 2.0 * widths[:-1])[wide]
    same = before * after > 0.0
    safe = np.where(same, before, 1.0), np.where(same, after, 1.0)
    tangents[1:-1] = np.where(same, (one + two) / (one / safe[0] + two / safe[1]), 0.0)
    if len(widths) == 1:
        tangents[:] = slopes[0]
    else:
        tangents[0], tangents[-1] = 1.5 * slopes[0] - 0.5 * tangents[1], 1.5 * slopes[-1] - 0.5 * tangents[-2]
    return ((1 + 2 * t) * (1 - t) ** 2 * values[part] + t * (1 - t) ** 2 * width * tangents[part]
            + t * t * (3 - 2 * t) * values[part + 1] + t * t * (t - 1) * width * tangents[part + 1])


def _track(path: Outline):
    """How far along the path every corner is, from 0 to 1, with the end of a closed path too."""
    reach = np.array(_texture_lengths(path))
    return reach / reach[-1], np.concatenate((path.points, path.points[:1])) if path.closed else path.points


def _cut(path: Outline, places, hard) -> tuple[Outline, np.ndarray]:
    """The path with extra corners at these places."""
    at, points = _track(path)
    every = np.concatenate((at[:len(path)], places))
    order = np.argsort(every, kind="stable")
    spots = np.concatenate((path.points, np.stack([np.interp(places, at, points[:, axis]) for axis in range(3)], axis=1)
                            if len(places) else np.empty((0, 3))))
    return Outline(spots[order], np.concatenate((path.sharp, hard)).astype(bool)[order], path.closed), every[order]


def _levels(path: Outline, settings, reach: float):
    """The path with a level at every shape and some between them. Levels keep out of tight corners."""
    from .scene import SceneError
    at, _points = _track(path)
    length = float(np.array(_texture_lengths(path))[-1])
    shapes = [item["place"] / 100.0 for item in settings["shapes"]]
    if path.closed and shapes[-1] - shapes[0] > 1.0 - GAP / 100.0 + 1e-9:
        raise SceneError("On a closed path, 0 and 100 percent are the same place. Move one of the two shapes")
    along = np.roll(path.points, -1, axis=0) - path.points
    along /= np.maximum(np.linalg.norm(along, axis=1), 1e-12)[:, None]
    turn = np.clip((np.roll(along, 1, axis=0) * along).sum(axis=1), -0.99, 1.0)
    if not path.closed:
        turn[[0, -1]] = 1.0
    room = reach * np.sqrt((1.0 - turn) / (1.0 + turn)) / length  # how far the cut of a bend reaches
    corners = np.append(at[:len(path)], 1.0) if path.closed else at
    room = np.append(room, room[0]) if path.closed else room
    kept, hard = [], []

    def add(place, gap, sharp):
        place %= 1.0 if path.closed else 2.0
        if (np.abs(corners - place) > np.maximum(1.02 * room, gap)).all() and all(abs(place - item) > gap for item in kept):
            kept.append(place)
            hard.append(sharp)

    if len(shapes) > 1:
        for place in shapes:
            add(place, 1e-4, settings["linear"])
        for start, end in zip(shapes, shapes[1:] + ([shapes[0] + 1.0] if path.closed else [])):
            step = (end - start) / (settings["steps"] + 1)
            for number in range(1, settings["steps"] + 1):
                add(start + number * step, 0.25 * step, False)
    return _cut(path, np.array(kept), np.array(hard, dtype=bool))


def _rings(path: Outline, settings, spots):
    """Return (path with levels, corners in space, flat corners, direction of every stretch)."""
    shapes = settings["shapes"]
    path, at = _levels(path, settings, float(np.linalg.norm(spots, axis=2).max()))
    places = [item["place"] / 100.0 for item in shapes]
    flat = _between(places, spots, at, path.closed, settings["linear"])
    turns = np.radians(_between(places, [item["angle"] for item in shapes], at, path.closed, settings["linear"]))[:, None]
    flat = np.stack((flat[..., 0] * np.cos(turns) - flat[..., 1] * np.sin(turns),
                     flat[..., 0] * np.sin(turns) + flat[..., 1] * np.cos(turns)), axis=2)
    up = np.array(settings["direction"], dtype=float)
    side, ups, bend, stretch, along = _path(path, up / np.linalg.norm(up), settings["banking"])
    return path, path.points[:, None] + _stand(flat, side, ups, bend, stretch), flat, along


def _end(lines, flat):
    """The polygons that close one end, or ``None`` when its outline crosses itself."""
    points = np.column_stack((flat, np.zeros(len(flat))))
    found, start = [], 0
    for line in lines:
        found.append(Outline(points[start:start + len(line)], line.sharp, line.closed))
        start += len(line)
    turned, groups = _regions(found, _UP)
    if groups is None or any(one is not two for one, two in zip(found, turned)):
        return None
    return _caps(turned, groups, _UP) if groups else []


def lofted(vertices, spline, settings):
    """Stretch a surface over the shapes along every path."""
    from .scene import SceneError
    paths = _lines_or_error(vertices, spline)
    lines, spots, reaches = _fit(settings)
    count, points, sides, caps, base = spots.shape[1], [], [], [], 0
    if (sum(map(len, paths)) + len(paths) * (settings["steps"] + 1) * len(settings["shapes"])) * count > MAX_FACES:
        raise SceneError(f"That would make more than {MAX_FACES:,} polygons. Lower Path Steps or the Steps of the lines")
    for path in paths:
        path, rings, flat, _along = _rings(path, settings, spots)
        points.append(rings.reshape(-1, 3))
        _skin(path, lines, reaches, base, count, settings, sides)
        if not path.closed:
            for wanted, level, backward in (("cap_start", 0, not settings["flip"]),
                                            ("cap_end", len(path) - 1, settings["flip"])):
                own = (flat[level] - flat[level].min(axis=0)).tolist()
                for corners in (_end(lines, flat[level]) or ()) if settings[wanted] else ():
                    corners = corners[::-1] if backward else corners
                    caps.append((tuple(base + level * count + index for index in corners),
                                 [tuple(own[index]) for index in corners], 0))
        base += len(path) * count
    return _finished(np.concatenate(points), sides, caps)


# -- what the window shows ---------------------------------------------------


def _working(obj):
    maker = surface_maker(obj, "loft")
    return maker["parameters"] if maker is not None and maker["enabled"] else None


def _every(obj):
    settings = _working(obj)
    if settings is None:
        return None, [], []
    try:
        lines, spots, _reaches = _fit(settings)
        return settings, lines, [_rings(path, settings, spots) for path in _outlines(obj.mesh.vertices, obj.spline)]
    except ValueError:
        return None, [], []


def section_crosses(obj) -> bool:
    """Whether a shape at an end runs through itself, so that end stays open."""
    settings, lines, found = _every(obj)
    return any(settings[wanted] and _end(lines, flat[level]) is None for path, _rings_, flat, _along in found
               if not path.closed for wanted, level in (("cap_start", 0), ("cap_end", -1)))


def too_wide(obj) -> bool:
    """Whether a shape is wider than a bend has room for, so the model folds over itself there."""
    _settings, _lines, found = _every(obj)
    return any(bool((((np.roll(rings, -1, axis=0) - rings)[:len(along)] * along[:, None]).sum(axis=2) < -1e-9).any())
               for _path_, rings, _flat, along in found)


def loft_track(obj, count: int = 200) -> list[tuple[float, tuple]]:
    """Places along the first path, as (percent, spot), to follow the mouse."""
    at, points = _track(_outlines(obj.mesh.vertices, obj.spline)[0])
    places = np.union1d(at, np.linspace(0.0, 1.0, count + 1))
    spots = np.stack([np.interp(places, at, points[:, axis]) for axis in range(3)], axis=1)
    return list(zip((100.0 * places).tolist(), map(tuple, spots.tolist())))


def loft_places(obj, chosen: int) -> dict:
    """What the handles need: the middle of every shape, and [(what, place, change per unit)] of one."""
    settings = _working(obj)
    path = _outlines(obj.mesh.vertices, obj.spline)[0]
    at, _points = _track(path)
    wanted = [item["place"] / 100.0 % (1.0 if path.closed else 2.0) for item in settings["shapes"]]
    path, at = _cut(path, np.array([place for place in wanted if np.abs(at - place).min() > 1e-6]), np.zeros(sum(
        np.abs(at - place).min() > 1e-6 for place in wanted), dtype=bool))
    levels = [int(np.argmin(np.minimum(np.abs(at - place), 1.0 - np.abs(at - place) if path.closed else 2.0)))
              for place in wanted]
    up = np.array(settings["direction"], dtype=float)
    side, ups, _bend, _stretch, _along = _path(path, up / np.linalg.norm(up), settings["banking"])
    middles = [tuple(path.points[level].tolist()) for level in levels]
    chosen = min(max(chosen, 0), len(levels) - 1)
    shape, level = settings["shapes"][chosen], levels[chosen]
    flat = np.concatenate([line.points for line in _section({
        **DEFAULTS["sweep"], "section": CUSTOM, "shape": shape["shape"], "scale": shape["scale"],
        "mirror_x": settings["mirror"], "angle": 0.0})])
    x, y = flat[int(np.argmax(np.round(np.linalg.norm(flat, axis=1), 9)))][:2]
    turn = math.radians(shape["angle"])
    x, y = x * math.cos(turn) - y * math.sin(turn), x * math.sin(turn) + y * math.cos(turn)

    def there(a, b):
        return a * side[level] + b * ups[level]

    middle = path.points[level]
    return {"middles": middles, "handles": [
        ("loft_size", tuple((middle + there(x, y)).tolist()), tuple((there(x, y) / shape["scale"]).tolist())),
        ("loft_angle", tuple((middle + there(-1.8 * y, 1.8 * x)).tolist()),
         tuple((there(-1.8 * x, -1.8 * y) * math.radians(1.0)).tolist()))]}


# -- changing the scene ------------------------------------------------------


def _free_place(places: list[float], closed: bool) -> float:
    """The start of the path, then its end, then the middle of the largest gap."""
    if not places:
        return 0.0
    if len(places) == 1:
        return (places[0] + 50.0) % 100.0 if closed else 100.0 if places[0] < 50.0 else 0.0
    pairs = list(zip(places, places[1:] + ([places[0] + 100.0] if closed else [])))
    start, end = max(pairs, key=lambda pair: round(pair[1] - pair[0], 6))
    return (start + end) / 2.0 % 100.0


def room(shapes, index: int, closed: bool) -> tuple[float, float]:
    """How far a shape can slide without passing its neighbors."""
    low = shapes[index - 1]["place"] + GAP if index else max(0.0, shapes[-1]["place"] - 100.0 + GAP) if closed and len(shapes) > 1 else 0.0
    high = (shapes[index + 1]["place"] - GAP if index + 1 < len(shapes) else
            min(100.0, shapes[0]["place"] + 100.0 - GAP) if closed and len(shapes) > 1 else 100.0)
    return low, high


def changed(shapes, index: int, **values) -> list[dict]:
    """The shapes with other values for one of them, in the order of the path."""
    result = [{**item, **(values if number == index else {})} for number, item in enumerate(shapes)]
    return sorted(result, key=lambda item: item["place"])


def _first_direction(scene, obj) -> list[float]:
    """Up for the shapes: up in the scene, or for a path that starts upright, as they look from above."""
    from .viewport_render import _world_matrices
    turn = np.array(_world_matrices(scene)[obj.id], dtype=float)[:3, :3]
    points = _lines_or_error(obj.mesh.vertices, obj.spline)[0].points
    start = turn @ (points[1] - points[0])
    up = (0.0, 1.0, 0.0) if abs(start[2]) > 0.95 * np.linalg.norm(start) else (0.0, 0.0, 1.0)
    try:
        way = np.linalg.solve(turn, np.array(up))
    except np.linalg.LinAlgError:
        return [0.0, 0.0, 1.0]
    way /= np.linalg.norm(way)
    return np.where(np.abs(way) < 1e-12, 0.0, way).tolist()


def loft_line(scene, object_id: str, section_id: str | None = None, index: int | None = None,
              place: float | None = None, scale: float | None = None, angle: float | None = None,
              remove: bool = False, **settings) -> None:
    """Add a shape to a path, change or remove the one at ``index``, or change the settings of Loft."""
    from .scene import SceneError
    obj = _line(scene, object_id, "loft")
    unknown = set(settings) - (set(DEFAULTS["loft"]) - {"shapes", "mirror"})
    if unknown:
        raise SceneError(f"Unknown Loft setting: {', '.join(sorted(unknown))}")
    old = surface_maker(obj, "loft")
    shapes = list(old["parameters"]["shapes"]) if old else []
    values = {key: value for key, value in settings.items() if value is not None}
    if old is None and "direction" not in values:
        values["direction"] = _first_direction(scene, obj)
    own = {key: value for key, value in (("place", place), ("scale", scale), ("angle", angle)) if value is not None}
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) for value in own.values()):
        raise SceneError("Place, size and angle must be numbers")
    if section_id is not None:
        if index is not None or remove:
            raise SceneError("Add a shape or change one, not both")
        closed = _lines_or_error(obj.mesh.vertices, obj.spline)[0].closed
        made = {"place": _free_place([item["place"] for item in shapes], closed), "scale": 1.0, "angle": 0.0,
                "shape": _picked(scene, obj, section_id), **own}
        shapes = changed([*shapes, made], -1)
    elif own or remove or index is not None:
        if type(index) is not int or not 0 <= index < len(shapes):
            raise SceneError("Loft has no such shape")
        if remove:
            if len(shapes) == 1:
                raise SceneError("Loft needs at least one shape. To take Loft away, use Remove in the Modifier Stack")
            del shapes[index]
        else:
            shapes = changed(shapes, index, **own)
    scene.set_object_modifiers(object_id, with_maker(obj.modifiers, "loft", **values, shapes=shapes))


def moved(old, matrix) -> dict:
    """The settings after the pivot moved. ``matrix`` turns, moves, mirrors or scales evenly."""
    turn = np.asarray(matrix, dtype=float)[:3, :3]
    way = turn @ np.array(old["direction"], dtype=float)
    way /= np.linalg.norm(way)
    volume = float(np.linalg.det(turn))
    size = abs(volume) ** (1.0 / 3.0)
    size = 1.0 if abs(size - 1.0) <= 1e-12 else size
    turned = -1.0 if volume < 0.0 else 1.0
    return {**old, "direction": np.where(np.abs(way) < 1e-15, 0.0, way).tolist(),
            "mirror": old["mirror"] != (volume < 0.0),
            "shapes": [{**item, "scale": item["scale"] * size, "angle": item["angle"] * turned} for item in old["shapes"]]}
