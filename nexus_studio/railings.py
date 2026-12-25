# SPDX-License-Identifier: GPL-2.0-or-later
"""Railings along a line or a staircase: a top rail, lower rails, posts, and pickets or panels between them.

Railing is a modifier on a line, like Wall. stairs.py uses the same parts for the sides of a staircase.
"""

from __future__ import annotations

import math

import numpy as np

from .pieces import GLASS, Piece, joined

RAIL, POST, FILL = "rail", "post", "fill"
FILLS = ("none", "pickets", "panel", "glass")
DEFAULTS = {"height": 1.0, "rail_width": 0.06, "rail_depth": 0.05, "round": False, "lower_rails": 1, "post": 0.06,
            "spacing": 1.5, "fill": "pickets", "picket": 0.025, "gap": 0.12, "materials": [None, None, None],
            "direction": [0.0, 0.0, 1.0]}
_SIZES = {"height": ("height", 0.05, 100.0), "rail_width": ("rail width", 0.002, 10.0),
          "rail_depth": ("rail thickness", 0.002, 10.0), "post": ("post width", 0.002, 10.0),
          "spacing": ("post spacing", 0.05, 1000.0), "picket": ("picket width", 0.002, 10.0),
          "gap": ("picket spacing", 0.01, 1000.0)}
_SAME = 1e-5
_BEND = math.cos(math.radians(20.0))  # a sharper corner than this gets a post
_FOOT = 0.1  # how far the lowest rail is above the ground
_MOST = 3000  # posts and pickets


def settings_problem(values) -> str | None:
    def number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

    for key, (label, low, high) in _SIZES.items():
        if not number(values[key]) or not low <= values[key] <= high:
            return f"The {label} must be from {low:g} to {high:g} meters"
    if type(values["lower_rails"]) is not int or not 0 <= values["lower_rails"] <= 20:
        return "A railing can have from 0 to 20 lower rails"
    if values["fill"] not in FILLS or type(values["round"]) is not bool:
        return "Choose what is between the posts"
    names, way = values["materials"], values["direction"]
    if not isinstance(names, (list, tuple)) or len(names) != 3 or any(
            name is not None and (not isinstance(name, str) or not name) for name in names):
        return "A railing needs one material or none for its rails, posts and filling"
    if not isinstance(way, (list, tuple)) or len(way) != 3 or not all(map(number, way)) or math.hypot(*way) < 1e-9:
        return "A railing needs a direction"
    return None


def moved(settings, shift) -> dict:
    """The settings after the pivot moved, for a pivot that is only turned, moved or evenly scaled."""
    way = np.asarray(shift, dtype=float)[:3, :3] @ np.array(settings["direction"], dtype=float)
    size = float(np.linalg.norm(way)) / math.hypot(*settings["direction"])
    way /= np.linalg.norm(way)
    result = {**settings, "direction": np.where(np.abs(way) < 1e-15, 0.0, way).tolist()}
    if abs(size - 1.0) > 1e-12:
        result.update({key: settings[key] * size for key in _SIZES})
    return result


class Track:
    """A path seen from above with a height at every corner, measured in meters along the ground."""

    def __init__(self, spots, heights, closed: bool = False):
        from .walls import Run
        keep, self.numbers = [], []  # which corner every given spot became
        for index, spot in enumerate(spots):
            if keep and math.dist(spot, spots[keep[-1]]) <= _SAME:
                keep[-1] = index  # straight up: the later height counts
            else:
                keep.append(index)
            self.numbers.append(len(keep) - 1)
        if closed and len(keep) > 1 and math.dist(spots[keep[-1]], spots[keep[0]]) <= _SAME:
            keep.pop()
        points = np.array([spots[index] for index in keep], dtype=float).reshape(-1, 2)
        self.run = Run(points, [True] * len(points), closed, (0.0, 0.0))
        self.usable = self.run.usable
        self.closed = self.run.closed
        self.heights = np.array([heights[index] for index in keep], dtype=float)
        if self.usable:
            self.length = self.run.length
            self.levels = np.append(self.heights, self.heights[0]) if self.closed else self.heights

    def shifted(self, offset: float) -> Track:
        """The same path further to the left."""
        run = self.run
        return Track([tuple(point + joint * offset) for point, joint in zip(run.points, run.joints)], self.heights.tolist(),
                     self.closed)

    def at(self, along: float):
        """(spot, direction, height); past the ends the path goes straight on."""
        run = self.run
        number = run.segment(along)
        start, end = run.starts[number], run.starts[number + 1]
        share = (along - start) / (end - start)
        return (run.points[number] + run.ways[number] * (along - start), run.ways[number],
                float(self.levels[number] * (1.0 - share) + self.levels[number + 1] * share))

    def stations(self, low: float | None = None, high: float | None = None):
        """(spot, direction to the left, height) at the ends and every corner between them."""
        run = self.run
        if low is None:
            return [(run.points[index], run.joints[index], float(self.heights[index])) for index in range(len(run.points))]

        def end(along):
            spot, way, level = self.at(along)
            return spot, np.array((-way[1], way[0])), level

        inside = [index for index in range(len(run.points)) if low + _SAME < run.starts[index] < high - _SAME]
        return [end(low), *((run.points[index], run.joints[index], float(self.heights[index])) for index in inside), end(high)]


def beam(stations, ring, part, closed: bool = False, soft: bool = False) -> Piece:
    """Run a section along a path. ``ring`` gives (to the left, height) counterclockwise as seen from the far end."""
    rings = []
    for spot, left, level in stations:
        rings.append(np.array([(*(spot + left * away), level + rise) for away, rise in
                               (ring(level) if callable(ring) else ring)]))
    index = 1
    while not closed and index < len(rings) - 1:  # corners in a straight stretch are not needed
        before, here, after = rings[index - 1:index + 2]
        whole, part_way = after - before, here - before
        size = float((whole * whole).sum())
        share = float((whole * part_way).sum()) / size if size else 0.0
        if np.abs(part_way - share * whole).max() <= 1e-7 * max(1.0, math.sqrt(size)):
            del rings[index]
        else:
            index += 1
    piece, count = Piece(), len(rings[0])
    steps = list(zip(rings, rings[1:] + rings[:1])) if closed else list(zip(rings, rings[1:]))
    for one, two in steps:
        for a in range(count):
            b = (a + 1) % count
            piece.add([one[a], one[b], two[b], two[a]], part, group=1 if soft else 0)
    if not closed:
        piece.add(list(rings[-1]), part)
        piece.add(list(rings[0][::-1]), part)
    return piece


def _box(half: float, low: float, high: float):
    return [(-half, low), (half, low), (half, high), (-half, high)]


def _bar(spot, way, wide: float, low: float, high: float, part) -> Piece:
    """An upright post or picket."""
    piece, left = Piece(), np.array((-way[1], way[0]))
    ring = [spot + wide / 2.0 * (x * way + y * left) for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    bottom, top = [(*point, low) for point in ring], [(*point, high) for point in ring]
    for one in range(4):
        two = (one + 1) % 4
        piece.add([bottom[one], bottom[two], top[two], top[one]], part)
    piece.add(top, part)
    piece.add(bottom[::-1], part)
    return piece


def _too_many(count: float):
    if count > _MOST:
        raise ValueError(f"That railing would get more than {_MOST:,} posts and pickets. Use a wider spacing")


def railing(track: Track, s, posts=None, pickets=None) -> list[Piece]:
    """All parts along a path. ``posts`` and ``pickets`` are (meters along, height of the ground there) when given."""
    if not track.usable:
        return []
    run, height, half = track.run, s["height"], s["post"] / 2.0
    under = height - s["rail_depth"]
    if posts is None:
        _too_many(track.length / s["spacing"])
        marks = [float(run.starts[index]) for index in range(len(run.points))
                 if run.turns[index] < _BEND or not track.closed and index in (0, len(run.points) - 1)]
        marks = marks or [0.0]
        ends = [*marks, marks[0] + track.length] if track.closed else marks
        posts = []
        for low, high in zip(ends, ends[1:]):
            parts = max(1, math.ceil((high - low) / s["spacing"] - 1e-6))
            posts += [low + (high - low) * index / parts for index in range(parts)]
        posts = [along % track.length for along in posts] if track.closed else [*posts, ends[-1]]
        posts = [(along, track.at(along)[2]) for along in posts]
    made = []
    whole = track.stations() if track.closed else track.stations(posts[0][0] - half, posts[-1][0] + half)
    middle = height - s["rail_depth"] / 2.0
    ring = ([(s["rail_width"] / 2.0 * math.cos(turn), middle + s["rail_depth"] / 2.0 * math.sin(turn))
             for turn in (math.tau * index / 8 for index in range(8))] if s["round"]
            else _box(s["rail_width"] / 2.0, under, height))
    made.append(beam(whole, ring, RAIL, track.closed, s["round"]))
    foot = min(_FOOT, 0.3 * height)
    thin = 0.6 * s["rail_depth"]
    for number in range(s["lower_rails"]):
        low = foot + (under - foot) * number / s["lower_rails"]
        made.append(beam(whole, _box(0.3 * s["rail_width"], low, low + thin), RAIL, track.closed))
    for along, ground in posts:
        spot, way, level = track.at(along)
        made.append(_bar(spot, way, s["post"], ground, max(level + middle, ground + 0.001), POST))
    if s["fill"] == "none":
        return made
    pairs = list(zip([along for along, _ground in posts], [along for along, _ground in posts][1:]))
    if track.closed:
        pairs.append((posts[-1][0], posts[0][0] + track.length))
    bottom = foot if s["lower_rails"] else min(0.05, 0.1 * height)
    if s["fill"] in ("panel", "glass"):
        part = GLASS if s["fill"] == "glass" else FILL
        for low, high in pairs:
            if high - low <= s["post"] + 0.01:
                continue
            for a, b in ([(low + half, track.length), (0.0, high - half - track.length)] if high > track.length + half
                         else [(low + half, high - half)]):  # past the start of a closed line
                if b - a > 0.001:
                    made.append(beam(track.stations(a, b), _box(min(0.01, s["post"]) / 2.0, bottom, under + 0.002), part))
        return made
    if pickets is None:
        _too_many(track.length / s["gap"])
        pickets = []
        for low, high in pairs:
            room = high - low
            count = max(0, math.ceil(room / s["gap"] - 1e-6) - 1)
            for index in range(1, count + 1):
                along = low + room * index / (count + 1)
                along = along % track.length if track.closed else along
                pickets.append((along, track.at(along)[2] + bottom))
    for along, ground in pickets:
        spot, way, level = track.at(along)
        if all(abs(along - post) > half + s["picket"] / 2.0 for post, _ground in posts):
            made.append(_bar(spot, way, s["picket"], ground, level + middle, FILL))
    return made


def railed(vertices, spline, settings):
    """The railing along a line, in the space of the line."""
    from .line_models import UV_MAP, _flattened, _outlines
    from .scene import MeshData, SceneError
    up = np.array(settings["direction"], dtype=float)
    up /= np.linalg.norm(up)
    side, found = _flattened(np.eye(3), up), []
    for line in _outlines(vertices, spline):
        found += railing(Track([tuple(spot) for spot in line.points @ side], (line.points @ up).tolist(), line.closed), settings)
    if not found:
        raise SceneError("This line is too short for a railing, or goes straight up")
    points, faces, uvs, parts, groups = joined(found)
    points = (np.array(points) @ np.stack((*side.T, up))).tolist()
    names = dict(zip((RAIL, POST, FILL), settings["materials"]))
    names[GLASS] = names[FILL]
    return MeshData(list(map(tuple, points)), faces, {UV_MAP: uvs}, UV_MAP,
                    [names[part] for part in parts] if any(settings["materials"]) else [], groups)


def railing_line(scene, object_id: str, **settings) -> None:
    """Put a railing along a line, or change its settings."""
    from .doors_windows import glass_material
    from .line_models import _line, surface_maker, with_maker
    from .scene import SceneError
    from .viewport_render import _world_matrices
    obj = _line(scene, object_id, "railing")
    old = surface_maker(obj, "railing")
    values = {**DEFAULTS, **(old["parameters"] if old else {}), **settings}
    names = list(values["materials"])
    if any(name is not None and name not in scene.materials for name in names):
        raise SceneError("That material does not exist")
    if settings.get("fill") == "glass" and names[2] is None:
        names[2] = glass_material(scene)
    elif settings.get("fill") not in (None, "glass") and names[2] in scene.materials and "materials" not in settings and (
            scene.materials[names[2]].name == "Glass"):
        names[2] = None  # it came with the glass
    settings["materials"] = names
    if old is None:
        up = np.linalg.solve(np.array(_world_matrices(scene)[object_id])[:3, :3], (0.0, 0.0, 1.0))
        up /= np.linalg.norm(up)
        settings["direction"] = np.where(np.abs(up) < 1e-12, 0.0, up).tolist()
    scene.set_object_modifiers(object_id, with_maker(obj.modifiers, "railing", **settings))
